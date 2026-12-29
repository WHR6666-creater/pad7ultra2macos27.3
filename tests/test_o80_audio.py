"""O80 offline audio checks. Only synthetic impulses, no real samples or APIs."""
from copy import deepcopy
import struct
import unittest

from tools import o80_audio as pcm


class O80PCM(unittest.TestCase):
    def setUp(self):
        self.plan = pcm.load()
        self.raw = pcm.impulses(self.plan)

    def replay(self, plan=None, raw=None):
        return pcm.replay(self.plan if plan is None else plan, self.raw if raw is None else raw)

    def deny(self, plan=None, raw=None):
        result = self.replay(plan, raw)
        self.assertEqual(result["status"], "blocked")
        self.assertIsNone(result["stats"])
        self.assertIsNone(result["hardware_route"])
        self.assertFalse(result["audio_device_opened"])

    def test_frontend_geometry_not_amplifier_count(self):
        report = self.replay()
        self.assertEqual(report["status"], "host-only")
        self.assertEqual(report["frame_bytes"], 4)
        self.assertEqual(report["period_bytes"], 3840)
        self.assertEqual(report["ring_bytes"], 15360)
        self.assertEqual(report["period_ns"], 20_000_000)
        self.assertEqual(report["ring_ns"], 80_000_000)
        self.assertEqual(report["synthetic_bytes"], 23040)
        self.assertEqual(report["modeled_ns"], 120_000_000)
        self.assertIsNone(report["actual_latency_ns"])
        self.assertIsNone(report["hardware_route"])
        self.assertFalse(report["capture_verified"])
        self.assertFalse(report["device_verified"])

    def test_lr_pulses_are_distinct_and_signed(self):
        self.assertEqual(struct.unpack_from("<hh", self.raw, 4*19), (24001, 0))
        self.assertEqual(struct.unpack_from("<hh", self.raw, 4*643), (0, -16003))
        stats = self.replay()["stats"]
        self.assertEqual(stats["first_frame"], [19, 643])
        self.assertEqual(stats["peak"], [18000, 12002])
        self.assertEqual(stats["nonzero"], [3, 3])
        self.assertEqual(stats["signed_sum"], [42000, -28004])
        self.assertEqual(stats["weighted_sum"], [58440000, -56438416])

    def test_restore_last_requested_level_even_while_muted(self):
        stats = self.replay()["stats"]
        self.assertEqual(stats["period_q15"], [24576, 0, 24576, 0, 8192, 0])
        self.assertEqual(stats["muted_periods"], 2)
        self.assertEqual(stats["frames"], 5760)
        self.assertEqual(stats["final_q15"], 0)

    def test_zero_stream_has_no_trigger(self):
        stats = self.replay(raw=bytes(len(self.raw)))["stats"]
        self.assertEqual(stats["first_frame"], [None, None])
        self.assertEqual(stats["nonzero"], [0, 0])
        self.assertEqual(stats["absolute_sum"], [0, 0])

    def test_muted_periods_do_not_leak_samples(self):
        masked = bytearray(self.raw)
        for i in (1, 3, 5):
            masked[i*3840:(i+1)*3840] = bytes(3840)
        self.assertEqual(self.replay(raw=bytes(masked))["stats"], self.replay()["stats"])

    def test_s16_limits_and_zero_crossing(self):
        plan = deepcopy(self.plan)
        plan["timeline"][1][3] = 32768
        plan["impulses"] = [dict(frame=0, channel="FL", sample=-32768),
                            dict(frame=959, channel="FR", sample=32767)]
        stats = self.replay(plan, pcm.impulses(plan))["stats"]
        self.assertEqual(stats["peak"], [32768, 32767])
        self.assertEqual(stats["first_frame"], [0, 959])
        self.assertEqual(stats["signed_sum"], [-73728, 73725])

    def test_identity_and_format_are_explicit(self):
        for key, value in (("kind", "capture"), ("device", "violin"), ("board", "O81"),
                           ("build", "26C5035r"), ("periods", 65), ("periods", False)):
            self.deny({**self.plan, key: value})
        for key, value in (("rate", 44100), ("rate", 48000.0), ("format", "S16BE"),
                           ("channels", 8), ("position", "FR,FL"), ("period_frames", 480),
                           ("ring_periods", 2)):
            self.deny(dict(self.plan, geometry={**self.plan["geometry"], key: value}))

    def test_frame_and_period_extent(self):
        for raw in (self.raw[:-1], self.raw[:-4], self.raw[:-3840], self.raw+b"\0"*4, b""):
            self.deny(raw=raw)

    def test_all_incomplete_prefixes_return_no_summary(self):
        timeline = self.plan["timeline"]
        for n in range(len(timeline)):
            with self.subTest(n=n):
                self.deny(dict(self.plan, timeline=timeline[:n]))

    def test_missing_control_or_out_of_order(self):
        timeline = self.plan["timeline"]
        for i in (0, 1, 2, 3, 4, 5, 6, 15, 16):
            self.deny(dict(self.plan, timeline=timeline[:i]+timeline[i+1:]))
        self.deny(dict(self.plan, timeline=timeline+[timeline[-1]]))

    def test_clock_frames_and_gain_bounds(self):
        for row, col, value in ((1, 3, -1), (1, 3, 32769), (1, 3, 0.5), (3, 3, 2),
                                (4, 1, 959), (5, 2, 20_000_001), (6, 0, "mute"),
                                (7, 0, "unknown"), (9, 1, 3840)):
            plan = deepcopy(self.plan)
            plan["timeline"][row][col] = value
            self.deny(plan)

    def test_impulse_generation_bounds(self):
        for row in (dict(channel="C", frame=1, sample=1), dict(channel="FL", frame=960, sample=1),
                    dict(channel="FR", frame=959, sample=32768), self.plan["impulses"][0]):
            plan = deepcopy(self.plan)
            plan["impulses"].append(row)
            with self.assertRaises(ValueError):
                pcm.impulses(plan)


if __name__ == "__main__":
    unittest.main()
