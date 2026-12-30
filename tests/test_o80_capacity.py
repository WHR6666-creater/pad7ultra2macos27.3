"""Synthetic-only tests for the dual-SKU physical layout and FDT/EFI adapter."""
import copy
import random
import struct
import unittest

from tools import jinghu_fdt as fdt
from tools.bringup import capacity as cap
from tools.bringup import evidence, qualification


G, M = cap.G, cap.M


class Inventory(unittest.TestCase):
    def setUp(self):
        self.p = cap.example_source(16, 12)
        self.banks = self.p["banks"]

    def test_six_splits(self):
        for ram, main in cap.SPLITS:
            with self.subTest(ram=ram, main=main):
                p = cap.example_source(ram, main)
                self.assertEqual(cap.inventory(ram, p["storage"], p["banks"]),
                                 ((main+4)*G-8192, ram*G, main*G))

    def test_sku_pairs_only(self):
        for sku in [(16, 512), (12, 1024), (8, 1024), (16., 1024), (16, 1024.), (True, 512)]:
            with self.subTest(sku=sku), self.assertRaises(ValueError):
                cap.supported(*sku)

    def test_not_an_address_envelope(self):
        self.assertEqual(cap.inventory(16, 1024, self.banks)[1], 16*G)
        self.assertEqual(self.banks[-1][-1], 33*G)

    def test_unknown_shape_or_nonconservation(self):
        low, main, high = self.banks
        for banks in [(low, main), (low, main, (32*G, 34*G)), ((0, 4*G), main, high),
                      (low, (4*G, 16*G-4096), (32*G, 33*G+4096)),
                      (low, (3*G, 15*G), high), (low, main, (31*G, 32*G)),
                      (low, main, (32*G, 1<<64)), (high, main, low)]:
            with self.subTest(banks=banks), self.assertRaises(ValueError):
                cap.inventory(16, 1024, banks)

    def test_never_grow_from_high(self):
        a, b = [cap.example_source(i, 8) for i in (12, 16)]
        self.assertEqual(a["ceiling"], b["ceiling"])
        self.assertEqual(b["banks"][2][1]-a["banks"][2][1], 4*G)

    def test_earliest_fixed_and_guard(self):
        fixed = [(15*G, 16*G), (9*G+5000, 10*G), (32*G, 33*G)]
        for rows in (fixed, list(reversed(fixed))):
            self.assertEqual(cap.inventory(16, 1024, self.banks, rows)[0], 9*G+4096)
        self.assertEqual(cap.inventory(16, 1024, self.banks, [(16*G-4096, 16*G)])[0], 16*G-8192)

    def test_bad_fixed_extents(self):
        start = self.p["main"]
        for rows in [[(3*G, 4*G)], [(start-1, start+1)], [(start+256*M, 10*G)],
                     [(0, 1)]*33, [(G, G)], [(False, G)]]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                cap.inventory(16, 1024, self.banks, rows)

    def test_randomized_conservation(self):
        gen = random.Random(16080)
        for _ in range(512):
            extra = gen.randrange(4*G//16384+1)*16384
            banks = ((0, 3*G), (4*G, 12*G+extra), (32*G, 37*G-extra))
            fixed = [(t*G+17, t*G+8192) for t in gen.sample(range(5, 11), gen.randrange(6))]
            seen = cap.inventory(16, 1024, banks, fixed)
            stop = min([12*G+extra-8192]+[a//4096*4096 for a, _ in fixed])
            self.assertEqual(seen, (stop, 16*G, 8*G+extra))


class DetachedInput(unittest.TestCase):
    def setUp(self):
        self.p = cap.example_source(16, 12)
        self.src = cap.example(self.p, "case")
        self.obs = cap.model_record(self.src)

    def test_legacy_stays_strict(self):
        with self.assertRaises(fdt.SnapshotError):
            fdt.to_snapshot(*self.src)
        self.assertEqual(fdt.to_snapshot(*self.src, expected_gib=16)["installed_bytes"], 16*G)

    def test_high_even_if_conventional(self):
        for ram, main in cap.SPLITS:
            data = cap.example(cap.example_source(ram, main), "high")
            report = cap.review(data, cap.model_record(data))
            self.assertEqual(report["withheld_high_bytes"], (ram-3-main)*G)
            for page in ("4096", "16384"):
                r = report["pages"][page]
                self.assertEqual(r["bank2"], 0)
                self.assertEqual(r["upper_before_layout"], r["bank0"] + r["bank1"])
            self.assertIsNone(report["xnu_managed_bytes"])
            self.assertIsNone(report["free_after_boot_bytes"])
            self.assertFalse(report["bootable"] or report["device_verified"])

    def test_missing_tainted_or_reused_capture(self):
        for key, value in {"fallback": True, "cached": True, "pools_resolved": False,
                           "owners_confirmed": 1, "mode": "fresh-observation", "capture_id": "other",
                           "mu_revision": "0"*40, "metadata_sha256": "e"*64}.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                cap.review(self.src, dict(self.obs, **{key: value}))
        for field in self.obs:
            other = dict(self.obs)
            del other[field]
            with self.assertRaises(ValueError):
                cap.review(self.src, other)

    def test_each_changed_handoff_byte(self):
        for i in range(32):
            data = bytearray.fromhex(self.obs["handoff_hex"])
            data[i] ^= 1
            with self.assertRaises(ValueError):
                cap.review(self.src, dict(self.obs, handoff_hex=data.hex()))

    def test_revisions_bound_to_observation(self):
        from tools.bringup import route, sources
        for sha in (sources.pins()["mu"]["commit"], route.NEW_MENU):
            self.src[2]["dynamic_revision"] = sha
            proof = cap.model_record(self.src)
            with self.assertRaises(ValueError):
                cap.review(self.src, proof)
            self.assertFalse(cap.review(self.src, dict(proof, mu_revision=sha))["device_verified"])
        self.src[2]["dynamic_revision"] = "a"*40
        with self.assertRaises(ValueError):
            cap.review(self.src, dict(cap.model_record(self.src), mu_revision="a"*40))

    def test_fallback_12g(self):
        self.obs["handoff_hex"] = cap.HEADER.pack(b"ODYNRAM1", 12*G-8192, 12*G, 8*G).hex()
        with self.assertRaises(ValueError):
            cap.review(self.src, self.obs)

    def test_mixed_hardware(self):
        for key, val in [("ram_sku_gb", 12), ("storage_sku_gb", 512), ("board", "O81A"),
                         ("installed_bytes", 12*G), ("build", "26C5035r")]:
            dtb, efi, meta = self.src
            data = (dtb, efi, dict(meta, **{key: val}))
            with self.subTest(key=key), self.assertRaises(ValueError):
                cap.review(data, cap.model_record(data))

    def test_no_observation_fabrication(self):
        self.src[2]["kind"] = "capture"
        with self.assertRaises(ValueError):
            cap.model_record(self.src)

    def test_fixed_low_and_dma(self):
        a = self.p["ceiling"][0][0]
        data = cap.example(self.p, "holes", fixed=[(a, a+M)], options=dict(dma=True, runtime=True))
        r = cap.review(data, cap.model_record(data))["pages"]["16384"]
        base = cap.review(self.src, self.obs)["pages"]["16384"]
        self.assertEqual(base["bank0"]-r["bank0"], M)
        self.assertEqual(base["bank1"]-r["bank1"], 3*M)

    def test_reservation_truncates_descriptor(self):
        data = cap.example(self.p, "clip", fixed=[(12*G, 12*G+M)])
        result = cap.review(data, cap.model_record(data))
        self.assertEqual(result["pages"]["16384"]["bank1"], 12*G-self.p["main"])

    def test_unknown_allocation(self):
        unresolved = {"pool": dict(bytes=M, allowed=(5*G, 7*G), alignment=4096)}
        data = cap.example(self.p, "pool", unresolved=unresolved)
        with self.assertRaises(ValueError):
            cap.review(data, cap.model_record(data))

    def test_virtual_and_duplicate_efi(self):
        dtb, efi, meta = self.src
        for blob in (efi[:16]+struct.pack("<Q", 4096)+efi[24:], efi+efi[:48]):
            copy_meta = copy.deepcopy(meta)
            copy_meta["efi"]["sha256"] = cap.sha256(blob).hexdigest()
            data = (dtb, blob, copy_meta)
            with self.assertRaises(ValueError):
                cap.review(data, cap.model_record(data))

    def test_mixed_live_owner(self):
        self.src[2]["live"] = [dict(owner="unknown", start=8*G, size=M)]
        with self.assertRaises(ValueError):
            cap.review(self.src, self.obs)
        with self.assertRaises(ValueError):
            cap.review(self.src, cap.model_record(self.src))

    def test_uefi_cannot_expand(self):
        p = cap.verify_input(self.src, self.obs)
        baseline = cap.candidates(p, 16384)
        p["snap"]["windows"].append(dict(start=0, end=64*G, owner="conventional", attributes=8))
        self.assertEqual(cap.candidates(p, 16384), baseline)

    def test_wrong_abi_page(self):
        with self.assertRaises(ValueError):
            cap.candidates(cap.verify_input(self.src, self.obs), 8192)


class PublishedProfiles(unittest.TestCase):
    def test_report_consistent(self):
        matrix = evidence.read("matrix")
        qualification.profiles(matrix["native"], matrix["geometry"])

    def test_report_forgery(self):
        matrix = evidence.read("matrix")
        for name in ("high_granted_bytes", "ram_gib", "storage_gb", "main_gib", "after_head", "trials"):
            native = copy.deepcopy(matrix["native"])
            native["profiles"]["cases"][-1][name] += 1
            with self.subTest(key=name), self.assertRaises(ValueError):
                qualification.profiles(native, matrix["geometry"])

    def test_reject_measured_claim(self):
        matrix = evidence.read("matrix")
        matrix["native"]["profiles"]["measured_free_bytes"] = 42
        with self.assertRaises(ValueError):
            qualification.profiles(matrix["native"], matrix["geometry"])
