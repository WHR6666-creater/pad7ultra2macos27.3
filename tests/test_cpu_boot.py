"""Detached CPU/FDT tests for the O80 host adapter. No physical memory or firmware access."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from fixtures.fdt.make_fixture import u32, u64
from tools import cpu_boot as cpu


class CpuBoot(unittest.TestCase):
    def setUp(self):
        self.ref = cpu.facts()
        self.nodes = cpu.synthetic_nodes(self.ref)
        self.blob = cpu.synthetic_blob(self.nodes)
        self.meta = cpu.parse_json(cpu.read_bytes(cpu.DATA / "synthetic.json"))
        self.gic = next(path for path in self.nodes if "interrupt-controller@" in path)

    def verify_mutated_dt(self):
        blob = cpu.synthetic_blob(self.nodes)
        meta = dict(self.meta, dtb_sha256=cpu.digest(blob))
        return cpu.verify(meta, blob)

    def test_synthetic_identity_and_non_linear_frames(self):
        data = cpu.verify(self.meta, self.blob)
        self.assertEqual(data["status"], "consistent")
        self.assertIsNone(data["observed_o80_hz"])
        self.assertFalse(data["device_verified"])
        self.assertFalse(data["bootable"])
        self.assertEqual(data["native_target"], "blocked")
        self.assertEqual(data["fdt"]["cluster_sizes"], [2, 2, 4, 2])
        self.assertEqual(data["fdt"]["timer_intid"], [29, 30, 27, 26])
        self.assertIsNone(data["fdt"]["declared_counter_hz"])
        order = data["trace"]["gicr_slot_by_cpu"]
        self.assertNotEqual(order, list(range(10)))
        self.assertEqual([data["trace"]["cpu_by_gicr_slot"][slot] for slot in order], list(range(10)))

    def test_source_and_synthetic_domains_are_separate(self):
        for key, value in [("kind", "capture"), ("device", "violin"), ("board", "O81A"),
                           ("build", "26C5035r"), ("ram_gib", 16), ("storage_gb", 1024),
                           ("firmware", "different"), ("unexpected_identifier", "hidden"), ("schema_version", True)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                cpu.verify(dict(self.meta, **{key: value}), self.blob)
        fake = dict(self.meta, kind="capture", capture_id="detached-1", firmware="test",
                    expected_firmware="test", compatible="XiaoMi,Franklin1-o80-pad")
        with self.assertRaises(ValueError):
            cpu.verify(fake, self.blob)

    def test_dtb_binding(self):
        with self.assertRaisesRegex(ValueError, "dtb_binding"):
            cpu.verify(self.meta, self.blob[:-1])
        with self.assertRaises(ValueError):
            cpu.verify(dict(self.meta, dtb_sha256=cpu.digest(self.blob[:-1])), self.blob[:-1])

    def test_no_offline_cpu(self):
        self.nodes["/cpus/cpu@900"]["status"] = b"disabled\0"
        with self.assertRaisesRegex(ValueError, "disabled_node"):
            self.verify_mutated_dt()

    def test_affinity_address(self):
        self.nodes["/cpus/cpu@800"]["reg"] = u64(0x900)
        with self.assertRaisesRegex(ValueError, "cpu_address"):
            self.verify_mutated_dt()

    def test_cluster_phandle_not_position(self):
        self.nodes["/cpus/cpu-map/cluster2/core0"]["cpu"] = u32(22)
        with self.assertRaisesRegex(ValueError, "cluster_assignment"):
            self.verify_mutated_dt()

    def test_duplicate_cpu_handle(self):
        self.nodes["/cpus/cpu@100"]["phandle"] = u32(87)
        with self.assertRaisesRegex(ValueError, "phandle_collision"):
            self.verify_mutated_dt()

    def test_cpu_map_requires_all_ten(self):
        del self.nodes["/cpus/cpu-map/cluster3/core1"]
        with self.assertRaisesRegex(ValueError, "topology_missing"):
            self.verify_mutated_dt()

    def test_psci_wrong_method(self):
        self.nodes["/cpus/psci"]["method"] = b"hvc\0"
        with self.assertRaisesRegex(ValueError, "psci"):
            self.verify_mutated_dt()

    def test_gic_stride_and_aliases(self):
        gic = self.nodes[self.gic]
        gic["redistributor-stride"] = u64(131072)
        with self.assertRaisesRegex(ValueError, "gic_map_drift"):
            self.verify_mutated_dt()
        gic["redistributor-stride"] = u64(self.ref["gic"]["stride"])
        gic["reg"] = gic["reg"][:16] * 2
        with self.assertRaisesRegex(ValueError, "gic_map_drift"):
            self.verify_mutated_dt()

    def test_timer_parent(self):
        self.nodes["/timer"]["interrupt-parent"] = u32(20)
        with self.assertRaisesRegex(ValueError, "timer_parent"):
            self.verify_mutated_dt()

    def test_timer_masks_and_raw_intid(self):
        for flags in [8, 0x3ff08, 4, 0, 0xff08]:
            self.nodes["/timer"]["interrupts"] = b"".join(u32(1, p, flags) for p in self.ref["ppi"])
            if flags in (8, 0x3ff08):
                self.assertEqual(self.verify_mutated_dt()["fdt"]["timer_flags"], flags)
            else:
                with self.assertRaisesRegex(ValueError, "timer_ppi"):
                    self.verify_mutated_dt()
        self.nodes["/timer"]["interrupts"] = b"".join(u32(1, p, 8) for p in [29, 30, 27, 26])
        with self.assertRaisesRegex(ValueError, "timer_ppi"):
            self.verify_mutated_dt()

    def test_counter_is_not_mach_frequency(self):
        self.nodes["/cpus"]["timebase-frequency"] = u32(cpu.RAW)
        self.assertEqual(self.verify_mutated_dt()["fdt"]["declared_counter_hz"], cpu.RAW)
        self.nodes["/timer"]["clock-frequency"] = u32(cpu.MACH)
        with self.assertRaisesRegex(ValueError, "dt_frequency_conflict"):
            self.verify_mutated_dt()

    def test_unscaled_clock_model(self):
        self.meta.update(scaled=False, mach_hz=cpu.RAW)
        self.assertEqual(cpu.verify(self.meta, self.blob)["trace"]["timebase_ratio"], [1, 1])
        self.meta.update(scaled=True)
        with self.assertRaisesRegex(ValueError, "mach_clock"):
            cpu.verify(self.meta, self.blob)

    def test_split_or_wrong_clock_rejected(self):
        for row in self.meta["samples"]:
            row["cntfrq"] = cpu.MACH
            with self.assertRaisesRegex(ValueError, "counter"):
                cpu.verify(self.meta, self.blob)

    def test_cpu_gic_timer_failure_points(self):
        source = self.meta["samples"][0]
        for field, bad in (("failure", 1), ("online", False), ("secondary_step", 6), ("tick1", source["tick0"]),
                           ("timer_seen", False), ("ipi_ack", False), ("timer_irq", 11),
                           ("gicr_slot", self.meta["samples"][1]["gicr_slot"]),
                           ("gicr_affinity", 0), ("gicr_last", not source["gicr_last"]),
                           ("cpu_index", 8), ("cluster", 2), ("mpidr", True), ("timer_seen", 1),
                           ("tick1", 2**64), ("tick0", -1), ("unknown", "private")):
            m = deepcopy(self.meta)
            m["samples"][0][field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError):
                cpu.verify(m, self.blob)

    def test_gicr_affinity_packing(self):
        self.assertEqual(cpu.packed_affinity(0x1200345678), 0x12345678)
        self.assertEqual(cpu.packed_affinity(0xff00ffffff), 0xffffffff)
        for bad in [True, 1 << 24, 1 << 40, -1, 2**64]:
            with self.assertRaises(ValueError):
                cpu.packed_affinity(bad)

    def test_conversion_rounding_and_range(self):
        rng = random.Random(262062)
        for counter in [0, 1, 8, 2**64 - 1] + [rng.getrandbits(64) for _ in range(500)]:
            ticks = cpu.counter_to_mach(counter, True)
            self.assertLessEqual(8 * ticks, 5 * counter)
            self.assertLess(5 * counter, 8 * (ticks + 1))
            self.assertEqual(cpu.counter_to_mach(counter, False), counter)
        for ticks in [0, 1, 5, 1342177279, 1342177280, 2**31 - 1] + [rng.getrandbits(31) for _ in range(500)]:
            first, rearm = cpu.delay_to_counter(ticks, True)
            if rearm:
                self.assertEqual(first, 2**31 - 1)
                self.assertLess(first * 5, ticks * 8)
            else:
                self.assertGreaterEqual(first * 5, ticks * 8)
                self.assertLess((first - 1) * 5, ticks * 8)
        with self.assertRaises(ValueError):
            cpu.delay_to_counter(2**31, True)
        with self.assertRaises(ValueError):
            cpu.counter_to_mach(2**64, True)

    def test_pairing_and_report_redaction(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cpu, "OUT", Path(tmp)), \
                redirect_stdout(io.StringIO()):
            folder = Path(tmp)
            trace, dtb = folder / "trace.json", folder / "sample.dtb"
            trace.write_text(cpu.encode(self.meta), encoding="utf8")
            dtb.write_bytes(self.blob)
            self.assertEqual(cpu.main(["--trace", str(trace), "--dtb", str(dtb)]), 0)
            result = (folder / "detached.json").read_text(encoding="utf8")
            self.assertNotIn(str(folder), result)
            self.assertNotIn(self.meta["capture_id"], result)
            self.assertNotIn("tick0", result)
            self.assertEqual(cpu.main(["--trace", str(trace)]), 2)
            self.assertEqual(cpu.parse_json((folder / "detached.json").read_bytes())["status"], "invalid")
            self.assertEqual(cpu.main(["--require-device"]), 2)
            self.assertEqual(cpu.main([]), 0)


if __name__ == "__main__":
    unittest.main()
