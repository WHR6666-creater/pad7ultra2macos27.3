"""Legal synthetic FDTs and metadata-only refusals. No refs or compiler required."""
from copy import deepcopy
import unittest
from tools import mu_dynamic as s


class DynamicMemory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = s.policy()
        cls.results = s.report(cls.p)["cases"]

    def sample(self, case=None, **kwargs):
        data = s.fixture(self.p, case or {"name": "binding"}, **kwargs)
        return data, s.observation(self.p, *data)

    def blocked(self, data, obs, reason):
        out = s.evaluate(self.p, data, obs)
        self.assertEqual(out["status"], "blocked")
        self.assertIn(reason, out["reasons"])
        self.assertFalse(out["device_verified"])
        self.assertNotIn("pages", out)
        for key in ("handoff_candidate_bytes", "xnu_owned_bytes", "runtime_free_bytes"):
            self.assertIsNone(out[key])

    def page(self, name="guard-only", page=4096):
        return self.results[name]["pages"][str(page)]

    def test_baseline(self):
        r = self.results["guard-only"]
        self.assertEqual(r["mu_end"], "0x2ffffe000")
        self.assertEqual(r["raw_bank1_bytes"], 8*s.G)
        self.assertEqual(r["total_ram_bytes"], 12*s.G)
        self.assertEqual(self.page()["largest_main_run_bytes"], 8388599808)
        self.assertEqual(self.page()["handoff_candidate_bytes"], 9994428416)
        self.assertEqual(self.page(page=16384)["handoff_candidate_bytes"], 9994420224)
        self.assertEqual(self.page()["deficit_bytes"], {"10": 742989824, "11": 1816731648})

    def test_no_promotion(self):
        self.assertEqual(len(self.results), len(s.cases()))
        for name, out in self.results.items():
            with self.subTest(name=name):
                self.assertEqual(out["status"], "synthetic-only")
                self.assertIsNone(out["xnu_owned_bytes"])
                self.assertIsNone(out["runtime_free_bytes"])
                self.assertFalse(out["device_verified"])
                self.assertEqual(out["authorized_increment_bytes"], 0)
                for page in s.m.PAGES:
                    r = self.page(name, page)
                    self.assertEqual(r["banks"]["Bank2"], {"bytes": 0, "ranges": []})
                    self.assertLessEqual(r["handoff_candidate_bytes"], r["hole_only_counterfactual_bytes"])
                    self.assertLessEqual(r["hole_only_counterfactual_bytes"], self.page(page=page)["handoff_candidate_bytes"])
                    self.assertLessEqual(r["eligible_before_kernel_overhead"], r["handoff_candidate_bytes"])
                    for bank in r["banks"].values():
                        for row in bank["ranges"]:
                            a, b = s.m.interval(row)
                            self.assertEqual(a % page, 0)
                            self.assertEqual(b % page, 0)
                            self.assertFalse(s.m.subtract([(a, b)], self.p["ceiling"]))

    def test_bank0_already_four_islands(self):
        low = self.page()["banks"]["Bank0"]
        self.assertEqual(len(low["ranges"]), 4)
        self.assertEqual(low["bytes"], 1605828608)
        for page in s.m.PAGES:
            self.assertEqual(self.page("bank0-memreserve", page)["banks"]["Bank0"]["bytes"],
                             low["bytes"]-page)

    def test_inventory_counts_bank2_once_and_rejects_13g(self):
        banks = self.p["banks"]
        facts = s.inventory(banks)
        self.assertEqual(facts["declared_bytes"], 12*s.G)
        self.assertEqual(facts["low_two_bytes"], 11*s.G)
        self.assertEqual(facts["bank2_included_bytes"], s.G)
        self.assertEqual(facts["bank2_authorized_bytes"], 0)
        gaps = [s.m.interval(r) for r in facts["outside_declared_banks"]]
        self.assertEqual(gaps, [(3*s.G, 4*s.G), (12*s.G, 32*s.G)])
        self.assertEqual(facts["physical_envelope_bytes"], 33*s.G)
        self.assertEqual(s.m.total(gaps)+facts["declared_bytes"], 33*s.G)
        # Normalized values only. A 12 GiB low subtotal plus the high bank is
        # an extra GiB even if the low ranges are otherwise perfectly disjoint.
        expanded = (banks[0], (banks[1][0], banks[1][1]+s.G), banks[2])
        self.assertEqual(s.m.total(expanded), 13*s.G)
        with self.assertRaisesRegex(ValueError, "E_INSTALLED_CONSERVATION"):
            s.inventory(expanded)
        data, _ = self.sample()
        snap = s.fdt.to_snapshot(*data)
        snap["ram"][1]["end"] += s.G
        verdict = s.m.audit(snap)
        self.assertEqual(verdict["status"], "blocked")
        self.assertIn("E_EXCEEDS_INSTALLED", verdict["reasons"])
        self.assertNotIn("pages", verdict)

    def test_high_and_tail_do_not_extend(self):
        for name in ("last-page", "bank2-high"):
            self.assertEqual(self.page(name), self.page())

    def test_earliest_first_not_hole_only(self):
        one = self.page("early-hole")
        two = self.page("earliest-of-two")
        self.assertEqual(one["handoff_candidate_bytes"], 9457565696)
        self.assertEqual(one["loss_from_contiguous_cut_bytes"], 520085504)
        self.assertEqual(one["handoff_candidate_bytes"], two["handoff_candidate_bytes"])
        self.assertEqual(one["hole_only_counterfactual_bytes"]-two["hole_only_counterfactual_bytes"], 2*s.M)
        self.assertEqual(self.page("early-hole", 16384)["loss_from_contiguous_cut_bytes"], 520077312)

    def test_rounded_end(self):
        self.assertEqual(self.page("rounded")["main_end_after_alignment"], "0x2fbfff000")
        self.assertEqual(self.page("rounded", 16384)["main_end_after_alignment"], "0x2fbffc000")

    def test_other_exclusions_independent_of_mu_bound(self):
        for name, size in (("reserve-map-only", 16*s.M), ("runtime-efi", s.M), ("final-dma", 2*s.M)):
            self.assertEqual(self.results[name]["mu_end"], self.results["guard-only"]["mu_end"])
            for page in s.m.PAGES:
                delta = self.page(page=page)["handoff_candidate_bytes"] - self.page(name, page)["handoff_candidate_bytes"]
                self.assertEqual(delta, size)
                self.assertEqual(self.page(name, page)["loss_from_contiguous_cut_bytes"], 0)

    def test_legal_static_geometry_fails_12g_gate(self):
        banks = list(self.p["banks"])
        banks[1] = (banks[1][0], banks[1][0]+4*s.G)
        data, obs = self.sample(banks=tuple(banks))
        self.assertEqual(s.HANDOFF.unpack(obs["wire"]), (b"ODYNRAM1", 0x1ffffe000, 8*s.G, 4*s.G))
        self.blocked(data, obs, "E_12G_GEOMETRY")

    def test_no_cached_or_default_values(self):
        data, obs = self.sample()
        for mode in ("cached", "default", None):
            self.blocked(data, dict(obs, mode=mode), "E_UNBOUND_HANDOFF")
        self.blocked(data, {}, "E_UNBOUND_HANDOFF")

    def test_same_event_required(self):
        data, obs = self.sample()
        for key in ("capture_id", "dtb_sha256", "efi_sha256", "firmware", "revision"):
            self.blocked(data, {**obs, key: "other"}, "E_UNBOUND_HANDOFF")
        data[2]["efi"]["capture_id"] = "earlier"
        self.blocked(data, obs, "mixed_sources")

    def test_all_wire_fields_must_agree(self):
        data, obs = self.sample()
        for i in range(4):
            wire = bytearray(obs["wire"])
            wire[8*i+1] ^= 1
            self.blocked(data, dict(obs, wire=bytes(wire)), "E_HANDOFF_VALUES")

    def test_unknown_allocation_or_owner(self):
        data, obs = self.sample({"name": "dma", "dma": True})
        data[2]["dynamic"] = {}
        self.blocked(data, obs, "dynamic_reservation")
        data, obs = self.sample()
        data[2]["live"].append(dict(start=self.p["main"], size=s.M, owner="unknown"))
        self.blocked(data, obs, "E_UNRESOLVED_OWNER")

    def test_no_implicit_upgrade_or_mixed_lock(self):
        data, obs = self.sample()
        for key, value in (("dynamic_revision", s.OLD), ("mu_commit", s.OLD),
                           ("expected_firmware", "other"), ("kind", "capture")):
            changed = deepcopy(data)
            changed[2][key] = value
            self.blocked(changed, obs, "E_DYNAMIC_SOURCE")

    def test_bank_labels_cannot_authorize_high_memory(self):
        data, obs = self.sample()
        data[2]["bank_by_reg"]["/memory@0"][-1] = "Bank1"
        self.blocked(data, obs, "E_BANK_BINDING")

    def test_sample_cut_only_128_mib_of_window_outside(self):
        # 3.5 GiB fixture starts 64 MiB above the Mu main base.
        start = self.p["main"] + 64*s.M
        end = int(self.results["public-window-cut"]["mu_end"], 16)
        self.assertEqual(start+3584*s.M-end, 128*s.M)
        self.assertEqual(self.page("public-window-cut")["largest_main_run_bytes"], 3520*s.M)


if __name__ == "__main__":
    unittest.main()
