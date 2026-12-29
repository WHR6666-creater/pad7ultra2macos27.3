"""Validate same-round XNU managed ranges and runtime page-count accounting."""
import unittest
from tools import handoff_record as h
from tools import handoff_record_demo as demo
from tools import handoff_record_inputs as layer


mu, rec = h.mu, h.records


class XnuAccount(unittest.TestCase):
    def setUp(self):
        self.raw, self.blobs, self.expected = demo.bundle()
        self.manifest = rec.parse_json(self.raw)

    def evaluate(self):
        return h.evaluate(self.raw, self.blobs, self.expected, kind="synthetic")

    def reject(self, reason):
        report = self.evaluate()
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["reasons"], [reason])
        self.assertNotIn("comparison", report)
        self.assertIsNone(report["xnu_owned_bytes"])
        self.assertIsNone(report["runtime_free_bytes"])
        self.assertIsNone(report["handoff_candidate_bytes"])

    def update(self, name, doc):
        self.blobs[name] = demo.serialize(doc)
        self.manifest["files"][name] = rec.digest(self.blobs[name])
        self.raw = demo.serialize(self.manifest)
        self.expected = rec.digest(self.raw)

    def test_exact_counters_for_both_page_sizes(self):
        for page in (4096, 16384):
            out = h.evaluate(*demo.bundle(page=page), kind="synthetic")
            self.assertEqual(out["status"], "synthetic-only")
            self.assertIsNone(out["xnu_owned_bytes"])
            self.assertIsNone(out["runtime_free_bytes"])
            r = out["comparison"]
            a = r["accounting"]
            self.assertEqual(a["managed_pages"], (mu.G+64*mu.M)//page)
            self.assertEqual(a["free_pages"], 128*mu.M//page)
            self.assertEqual(a["nonfree_pages"] + a["free_pages"], a["managed_pages"])
            self.assertEqual(a["managed_by_bank"], {"Bank0": 64*mu.M, "Bank1": mu.G, "Bank2": 0})
            self.assertEqual(a["candidate_minus_managed_bytes"]+a["managed_bytes"], r["candidate_bytes"])
            self.assertEqual(a["managed_deficit_bytes"], {"10": 9*mu.G-64*mu.M,
                                                         "11": 10*mu.G-64*mu.M})
            self.assertEqual(a["free_deficit_bytes"], {"10": 10*mu.G-128*mu.M,
                                                       "11": 11*mu.G-128*mu.M})

    def test_explicit_partial_cannot_be_inferred_from_missing_files(self):
        for key in ("free.json", "xnu.json"):
            blob = self.blobs.pop(key)
            self.reject("E_REQUIRED_FILES")
            self.blobs[key] = blob
        report = h.evaluate(self.raw, self.blobs, self.expected, kind="synthetic", handoff_only=True)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["reasons"], ["E_REQUIRED_FILES"])

    def test_trace_digest_keeps_xnu_in_same_event(self):
        trace = rec.parse_json(self.blobs["trace.json"])
        trace["final_efi"]["monotonic_ns"] += 1
        self.update("trace.json", trace)
        self.reject("E_XNU_BINDING")

    def test_final_map_success_mandatory_for_xnu(self):
        trace = rec.parse_json(self.blobs["trace.json"])
        trace["final_efi"]["exit_boot_services"] = "not-recorded"
        self.update("trace.json", trace)
        self.reject("E_EFI_BINDING")

    def test_same_identity_page_and_monotonic_order(self):
        for name, label, invalid_time in (("xnu.json", "XNU", 3000), ("free.json", "FREE", 4000)):
            original = self.blobs[name]
            for field, val, problem in (("page_bytes", 4096, "_PAGE"),
                                        ("monotonic_ns", invalid_time, "_ORDER"),
                                        ("source", "android", "_SOURCE")):
                doc = rec.parse_json(original)
                doc[field] = val
                self.update(name, doc)
                self.reject("E_"+label+problem)
            for field in ("capture_id", "boot_id", "build", "firmware", "mu_image_sha256"):
                doc = rec.parse_json(original)
                doc["identity"][field] = "another"
                self.update(name, doc)
                self.reject("E_"+label+"_IDENTITY")
            self.update(name, rec.parse_json(original))

    def test_missing_handoff_or_wrong_xnu_units(self):
        raw = self.blobs["xnu.json"]
        for key, val, reason in (("complete", False, "E_XNU_BINDING"),
                                 ("managed_pages", False, "E_XNU_PAGES"),
                                 ("managed_bytes", 12*mu.G, "E_XNU_TOTAL"),
                                 ("managed_bytes", mu.G//4096, "E_XNU_TOTAL"),
                                 ("ranges", [], "E_XNU_RANGES")):
            doc = rec.parse_json(raw)
            doc[key] = val
            self.update("xnu.json", doc)
            self.reject(reason)

    def test_reject_excluded_bank_and_overlapping_intervals(self):
        raw = self.blobs["xnu.json"]
        for code, update in (("E_XNU_BANK", dict(bank="Bank2")),
                             ("E_XNU_OUTSIDE_CANDIDATE", dict(bank="Bank1")),
                             ("E_XNU_PAGE_EDGE", dict(start=4096)),
                             ("E_XNU_ADDRESS", dict(start=-1))):
            doc = rec.parse_json(raw)
            doc["ranges"][0].update(update)
            self.update("xnu.json", doc)
            self.reject(code)
        doc = rec.parse_json(raw)
        doc["ranges"].insert(1, doc["ranges"][0])
        self.update("xnu.json", doc)
        self.reject("E_XNU_ORDER_OR_OVERLAP")

    def test_address_holes_held_pools_and_loader_pages(self):
        raw = self.blobs["xnu.json"]
        p = mu.policy()
        for start in (p["main"], p["main"] + 4*mu.G, p["heap"], 3*mu.G,
                      p["banks"][1][1]-16384, p["banks"][2][0]):
            with self.subTest(start=hex(start)):
                doc = rec.parse_json(raw)
                doc["ranges"][1].update(start=start, end=start+mu.G)
                self.update("xnu.json", doc)
                self.reject("E_XNU_OUTSIDE_CANDIDATE")

    def test_split_adjacent_ranges_are_not_double_counted(self):
        doc = rec.parse_json(self.blobs["xnu.json"])
        last = doc["ranges"].pop()
        mid = last["start"]+128*mu.M
        doc["ranges"] += [dict(last, end=mid), dict(last, start=mid)]
        self.update("xnu.json", doc)
        self.reject("E_FREE_BINDING")
        free = rec.parse_json(self.blobs["free.json"])
        free["xnu_sha256"] = self.manifest["files"]["xnu.json"]
        self.update("free.json", free)
        self.assertEqual(self.evaluate()["comparison"]["accounting"]["managed_bytes"], mu.G+64*mu.M)

    def test_free_page_extremes_are_exact_counters(self):
        doc = rec.parse_json(self.blobs["free.json"])
        for n in (0, doc["managed_pages"]):
            doc.update(free_pages=n, free_bytes=n*doc["page_bytes"])
            self.update("free.json", doc)
            self.assertEqual(self.evaluate()["comparison"]["accounting"]["free_pages"], n)
        n += 1
        doc.update(free_pages=n, free_bytes=n*doc["page_bytes"])
        self.update("free.json", doc)
        self.reject("E_FREE_TOTAL")

    def test_free_counter_not_available_or_compressed_memory(self):
        raw = self.blobs["free.json"]
        for key, val, reason in (("free_pages", True, "E_FREE_PAGES"),
                                 ("free_pages", -1, "E_FREE_PAGES"),
                                 ("free_pages", 0.5, "E_FREE_PAGES"),
                                 ("free_bytes", 1, "E_FREE_TOTAL"),
                                 ("managed_pages", 12*mu.G//16384, "E_FREE_BASE"),
                                 ("compressed_bytes", 1, "E_FREE_FIELDS"),
                                 ("available_bytes", 1, "E_FREE_FIELDS")):
            doc = rec.parse_json(raw)
            doc[key] = val
            self.update("free.json", doc)
            self.reject(reason)

    def test_same_bytes_from_another_round_rejected(self):
        other = demo.bundle(early=True)
        for key in ("xnu.json", "free.json"):
            paired = dict(self.blobs)
            paired[key] = other[1][key]
            result = h.evaluate(self.raw, paired, self.expected, kind="synthetic")
            self.assertEqual(result["reasons"], ["E_FILE_DIGEST"])
        self.assertNotEqual(layer.chain(self.manifest["identity"], self.manifest["files"]),
                            layer.chain(rec.parse_json(other[0])["identity"], rec.parse_json(other[0])["files"]))


if __name__ == "__main__":
    unittest.main()
