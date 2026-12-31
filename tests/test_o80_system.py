"""Portable negative checks for the dual-boot, display and early-kernel evidence."""
import unittest
from copy import deepcopy
import struct
import zlib
import random

from tools.bringup import board_sources, dual, evidence, experience, firstboot, provider, sources


class Storage(unittest.TestCase):
    def setUp(self):
        self.values = dual.scenarios()["synthetic_cases"]["independent-at-floor"]["given"]

    def account(self, **edits):
        return dual.accounting(**dict(self.values, **edits))

    def test_decimal_GB(self):
        self.assertEqual(dual.FLOOR, 256000000000)
        self.assertEqual(dual.FLOOR, 62500000*4096)
        self.assertNotEqual(dual.FLOOR, 256 << 30)
        self.assertEqual(dual.scenarios()["arithmetic_upper_bound_bytes"], 744000000000)

    def test_no_real_size_or_boot_claim(self):
        a = evidence.read("dual")
        self.assertTrue(evidence.equal(a, dual.scenarios()))
        for key in ("installed_storage_bytes", "real_remaining_bytes", "real_macos_bytes"):
            self.assertIsNone(a[key])
        self.assertFalse(a["device_accessed"] or a["persistent_default_written"] or a["bootable"])
        self.assertEqual((a["default_os"], a["selection"]), ("HyperOS", "manual-once"))

    def test_retain_user_data(self):
        row = self.account(fs_free=self.values["fs_size"], separate=0)
        self.assertEqual(row["result"], "no-independent-volume")
        self.assertIsNone(row["candidate_capacity"])
        self.assertEqual(row["userdata_reallocated_bytes"], 0)

    def test_protection_boundary(self):
        for delta in (-4097, -1, 0, 1, 4097):
            item = self.account(fs_free=dual.FLOOR + self.values["ota"] + delta)
            self.assertEqual(item["shortfall"], max(0, -delta))
            self.assertEqual(item["candidate_capacity"] is None, delta < 0)
            self.assertIs(item["install_authorized"], False)

    def test_ota_and_stock_state(self):
        for k in dual.PROOFS:
            proof = dict(self.values["checks"])
            proof[k] = False
            a = self.account(checks=proof)
            self.assertNotEqual(a["result"], "capacity-only")
            self.assertIsNone(a["candidate_capacity"])

    def test_missing_proof(self):
        for v in ({}, {"all": True}, dict(self.values["checks"], ota_idle=1)):
            with self.assertRaises(ValueError):
                self.account(checks=v)

    def test_separate_required(self):
        self.assertEqual(self.account(required=self.values["separate"]+1)["result"],
                         "independent-volume-too-small")
        self.assertFalse(self.account(required=self.values["separate"])["bootable"])

    def test_disallow_malformed_bytes(self):
        for k in ("drive", "userdata", "fs_size", "fs_free", "ota", "separate", "required"):
            for q in (True, -1, 1 << 64, "256 GB", 2.5):
                with self.assertRaises(ValueError):
                    self.account(**{k: q})

    def test_impossible_capacity(self):
        for edit in (dict(drive=0), dict(fs_free=self.values["userdata"]+1),
                     dict(ota=0), dict(drive=self.values["userdata"] + self.values["separate"]),
                     dict(userdata=1), dict(separate=self.values["drive"]), dict(required=0)):
            with self.assertRaises(ValueError):
                self.account(**edit)

    def test_gpt_fragments_are_not_a_disk_image(self):
        a, b, cap, points = experience.test_gpt(random.Random(17))
        self.assertLess(len(a)+len(b), 1 << 18)
        self.assertEqual(len(a), len(b)+4096)
        self.assertEqual(a[8192:], b[:-4096])
        last, sector = struct.unpack_from(">QI", cap)
        self.assertEqual(sector, 4096)
        self.assertLess(max(points), last)
        for head, current, other in ((a[4096:8192], 1, last), (b[-4096:], last, 1)):
            self.assertEqual(head[:8], b"EFI PART")
            self.assertEqual(struct.unpack_from("<QQ", head, 24), (current, other))
            saved, = struct.unpack_from("<I", head, 16)
            head[16:20] = bytes(4)
            self.assertEqual(zlib.crc32(head[:92]), saved)
            self.assertEqual(zlib.crc32(a[8192:]), struct.unpack_from("<I", head, 88)[0])


class EarlyExecution(unittest.TestCase):
    def setUp(self):
        self.row = evidence.read("firstboot")

    def test_guest_receipt(self):
        evidence.verify_firstboot(self.row)
        self.assertIn("_ConfigureIOKit", self.row["stages"])
        self.assertIn("_StartIOKitMatching", self.row["not_seen"])
        self.assertFalse(self.row["virtual_efi"]["hyperos_executed"])

    def test_no_elevation(self):
        for key in ("device_accessed", "device_verified", "bootable", "macos_desktop",
                    "system_components_loaded", "startup_hook_called", "guest_firmware_executed",
                    "xnu_executed_in_qemu", "synthetic"):
            with self.assertRaises(ValueError):
                evidence.verify_firstboot(dict(self.row, **{key: not self.row[key]}))

    def test_missing_checkpoint(self):
        for i in range(len(self.row["stages"])):
            r = deepcopy(self.row)
            r["stages"].pop(i)
            with self.assertRaises(ValueError):
                evidence.verify_firstboot(r)

    def test_no_hidden_failure(self):
        for change in ({"first_fault_in": ""}, {"status": "ok"}, {"short_buffers_rejected": 6},
                       {"kernel_sha256": sources.HOST_IMAGE[1]}, {"not_seen": []}):
            with self.assertRaises(ValueError):
                evidence.verify_firstboot(dict(self.row, **change))

    def test_console_rejections_preserved(self):
        for k in ("other-board", "prefix-only", "short-row", "no-video", "wrong-geometry"):
            r = deepcopy(self.row)
            r["video_results"][k] = 4
            with self.assertRaises(ValueError):
                evidence.verify_firstboot(r)

    def test_real_system_never_claimed(self):
        for k in ("macos_executed", "hyperos_executed", "persistent_writes"):
            r = deepcopy(self.row)
            r["virtual_efi"][k] = True
            with self.assertRaises(ValueError):
                evidence.verify_firstboot(r)

    def test_menu_never_persists_mac(self):
        for name in ("cancel", "enter-only", "timeout"):
            r = deepcopy(self.row)
            r["virtual_efi"]["menu"][name] = "macOS"
            with self.assertRaises(ValueError):
                evidence.verify_firstboot(r)

    def test_unrecognized_trace(self):
        for raw in (b"", b"ready", b"__start arm_init", b"PC=0000 X00=0000000000000004"):
            with self.assertRaises(ValueError):
                firstboot.classify(raw, {})

    def test_trace_order_and_return(self):
        pts = {1000+i*4: name for i, name in enumerate(dict.fromkeys(firstboot.STAGES))}
        addresses = {name: k for k, name in pts.items()}
        log = "".join(f"[a/{addresses[n]:x}/]" for n in firstboot.STAGES)
        pc = addresses["probe_return"]
        raw = (log+f'PC={pc:016x} X00=0000000000000004 with ELR 0x{addresses["_read_random"]:x}').encode()
        self.assertEqual(firstboot.classify(raw, pts), 4)
        for broken in (raw + raw, raw.replace(b"with ELR", b"wrong"), raw.replace(b"X00", b"X01"),
                       raw[7:]):
            with self.assertRaises(ValueError):
                firstboot.classify(broken, pts)

    def test_boot_receipt_pins_helpers(self):
        r = deepcopy(self.row)
        r["virtual_efi"]["source_files"]["O80Dual.c"] = "0"*64
        with self.assertRaises(ValueError):
            evidence.verify_firstboot(r)


class Interop(unittest.TestCase):
    def test_group_totals(self):
        evidence.verify_provider(evidence.read("provider"))

    def test_reference_data_does_not_prove_execution(self):
        r = evidence.read("provider")
        for key in ("runtime_registration_seen", "component_executed", "provider_loaded",
                    "prelinked", "full_abi_confirmed", "bootable"):
            with self.assertRaises(ValueError):
                evidence.verify_provider(dict(r, **{key: True}))

    def test_registration_reference_is_exact(self):
        labels = {8: [provider.REGISTRATIONS[0]], 16: [provider.REGISTRATIONS[1]]}
        exp = {n: i+1 for i, n in enumerate(provider.REGISTRATIONS)}
        owner = {8: "com.apple.kernel", 16: "com.apple.kernel", 21: provider.PROVIDER,
                 22: provider.PROVIDER, 23: provider.PROVIDER}.__getitem__
        ref = {21: (8,), 22: (16,)}
        self.assertEqual(provider.registration_edges(labels, exp, owner, ref),
                         dict.fromkeys(exp, 1))
        for table in ({21: (8,)}, {21: (9,), 22: (16,)}, ref | {23: (16,)}):
            with self.assertRaises(ValueError):
                provider.registration_edges(labels, exp, owner, table)
        with self.assertRaises(ValueError):
            provider.registration_edges(labels, {}, owner, ref)

    def test_media_evidence(self):
        evidence.verify_matrix(evidence.read("matrix"))

    def test_synthetic_counts_are_not_measurements(self):
        for part, key, value in (("frame_control", "observed_watts", 1),
                                 ("ambient", "curve_measured", True),
                                 ("speakers", "dolby_atmos_available", True),
                                 ("speakers", "physical_amp_enabled", True),
                                 ("speakers", "audio_device_opened", True),
                                 ("storage", "physical_io", True),
                                 ("storage", "hyperos_free_floor_bytes", 256 << 30)):
            r = evidence.read("matrix")
            r["native"]["experience"][part][key] = value
            with self.assertRaises(ValueError):
                evidence.verify_matrix(r)

    def test_panel_workload_conservation(self):
        fc = evidence.read("matrix")["native"]["experience"]["frame_control"]
        ticks = fc["tenths_by_hz"]
        self.assertEqual(sum(ticks.values()), fc["seconds"] * 10)
        self.assertEqual(sum(int(k)*v for k, v in ticks.items()), fc["scheduled_scans"] * 10)
        self.assertLess(fc["scheduled_scans"], fc["baseline_scans"])

    def test_source_lock(self):
        lock = board_sources.metadata()
        self.assertEqual(sum(len(g["files"]) for g in lock["use"]), 17)
        self.assertFalse(lock["pins_replaced"])

    def test_startup_observer_evidence(self):
        self.assertEqual(evidence.read("kernel")["startup"]["phase"], "EARLY_BOOT")
        self.assertTrue(set(provider.REGISTRATIONS).issubset(evidence.read("firstboot")["not_seen"]))


if __name__ == "__main__":
    unittest.main()
