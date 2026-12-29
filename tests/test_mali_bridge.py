"""G925 metadata tests, portable without source caches, compiler, Apple SDK or hardware."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import mali_bridge as m


class MaliBridge(unittest.TestCase):
    def setUp(self):
        self.doc = m.load()
        self.rows = self.doc["events"]

    def replay(self):
        return m.replay(self.doc)

    def reject(self, reason):
        self.assertEqual(self.replay()["reason"], reason)

    def test_render_and_presentation_are_distinct(self):
        result = self.replay()
        self.assertEqual(result["reason"], "ok")
        self.assertEqual(result["metrics"], dict(steps=27, submits=2, completed_queues=2, successful_ends=1,
            failed_ends=0, presentation_requests=1, present_calls=1, synthetic_acks=1, discarded=0,
            timeouts=1, closed=1))
        self.assertEqual(result["hardware_transactions"], 0)
        self.assertIsNone(result["gpu_acceleration"])
        self.assertIsNone(result["actual_presented_frames"])
        self.assertIsNone(result["display_hz"])

    def test_all_incomplete_prefixes_fail(self):
        events = m.parse_trace(self.doc)
        for i in range(len(events)):
            with self.subTest(prefix=i):
                self.assertEqual(m.simulate(events[:i])["reason"], "incomplete")

    def test_no_display_credit_after_submit_or_end(self):
        events = m.parse_trace(self.doc)
        for index, queues, ends, calls, acks in [(12, 0, 0, 0, 0), (15, 1, 0, 0, 0),
                                                 (19, 2, 1, 0, 0), (20, 2, 1, 1, 0), (21, 2, 1, 1, 1)]:
            r = m.simulate(events[:index])["metrics"]
            self.assertEqual((r["completed_queues"], r["successful_ends"], r["present_calls"],
                              r["synthetic_acks"]), (queues, ends, calls, acks))

    def test_identity_and_input_types(self):
        for key, value in (("kind", "captured"), ("board", "O81A"), ("build", "26C5035r"),
                           ("mode", "perf"), ("payload", "unknown")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                m.replay({**self.doc, key: value})
        for value in (True, -1, 2**64, "7", 7.0):
            self.rows[9]["command"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.replay()

    def test_unexpected_wire_data_is_refused(self):
        self.rows[0]["payload"] = []
        with self.assertRaises(ValueError):
            self.replay()

    def test_wrong_version_or_short_reply(self):
        self.rows[0]["abi"] = 3
        self.reject("unsupported")
        self.rows[0].update(abi=2, output_bytes=183)
        self.reject("layout")

    def test_offscreen_omits_both_scanout_events(self):
        self.assertIsNone(m.scanout_plan(writes_scanout=False, command=12, aliases=[]))
        for flag, ids in ((True, []), (False, [1]), (True, [1, 1]), (True, [0]), (True, [True])):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                m.scanout_plan(writes_scanout=flag, command=12, aliases=ids)
        self.assertEqual(m.scanout_plan(writes_scanout=True, command=12, aliases=[3])["count"], 1)

    def test_raw_empty_23_never_passes(self):
        self.rows[10].update(aliases=[], count=0, input_bytes=16)
        self.reject("aliases")

    def test_header_count_and_length(self):
        self.rows[10]["count"] = 1
        self.reject("aliases")
        self.rows[10].update(count=2, input_bytes=24)
        self.reject("layout")
        self.rows[10].update(input_bytes=32, reserved=1)
        self.reject("layout")

    def test_unknown_or_unprepared_buffer(self):
        self.rows[10]["aliases"] = [1, 3]
        self.reject("resource")
        self.rows[10]["aliases"] = [1, 2]
        self.rows[5]["length"] = 1
        self.reject("coherency")

    def test_bounds_and_partial_sync(self):
        self.rows[5]["offset"] = 2**64 - 1
        self.reject("range")
        self.rows[5].update(offset=0, length=2**64 - 1)
        self.reject("range")
        self.rows[5].update(offset=0, length=0)
        self.rows[16].update(offset=1, length=0)
        self.reject("coherency")

    def test_host_import_length(self):
        for value in (0, 4095, 4097, (256 << 20) + 4096):
            self.rows[3]["length"] = value
            self.reject("range")

    def test_queue_order_and_fences(self):
        self.rows[11]["queue"] = 1
        self.reject("order")
        self.rows[11]["queue"] = 0
        self.rows[12]["fence"] = 0
        self.reject("fence")
        self.rows[12]["fence"] = 1
        self.rows[15]["fence"] = 0
        self.reject("fence")

    def test_submit_failure_retires_without_presentation(self):
        self.rows[15]["status"] = 3
        del self.rows[16:18]
        self.rows[16]["status"] = 5
        self.reject("order")
        self.rows[17:19] = [{"op": "drop", "command": 7}]
        r = self.replay()
        self.assertEqual(r["reason"], "ok")
        self.assertEqual(r["metrics"]["failed_ends"], 1)
        self.assertEqual(r["metrics"]["discarded"], 1)
        self.assertEqual(r["metrics"]["present_calls"], 0)
        self.assertEqual(r["metrics"]["synthetic_acks"], 0)

    def test_unresolved_timeout_is_not_completion(self):
        del self.rows[15]
        self.reject("order")

    def test_no_early_free_or_reuse(self):
        self.rows.insert(12, {"op": "unmap", "resource": 1})
        self.reject("order")
        del self.rows[12]
        self.rows.insert(21, {"op": "free", "resource": 1})
        self.reject("resource")
        self.rows[21] = {"op": "request", "command": 7}
        self.reject("command")

    def test_wrong_end_command_or_failure_label(self):
        self.rows[18]["command"] = 8
        self.reject("command")
        self.rows[18].update(command=7, status=5)
        self.reject("order")

    def test_no_implicit_25_or_26_to_22(self):
        for name, selector in (("written", 25), ("dirty", 26)):
            row = {"op": name, "selector": selector, "count": 1, "aliases": [1]}
            self.rows.insert(9, row)
            self.reject("unsupported")
            row["selector"] = 22
            self.reject("unsupported")
            del self.rows[9]
            self.rows[5]["selector"] = selector
            self.reject("unsupported")
            self.rows[5]["selector"] = 22

    def test_variant_and_roles(self):
        for selector in (25, 26):
            with self.assertRaisesRegex(ValueError, "unsupported"):
                m.alias_plan(1, selector, ["offscreen"])
            with self.assertRaisesRegex(ValueError, "coherency"):
                m.alias_plan(2, selector, ["scanout"])
        with self.assertRaisesRegex(ValueError, "coherency"):
            m.alias_plan(2, 25, ["read_only"])
        self.assertEqual(m.alias_plan(2, 26, ["read_only", "offscreen"])[0]["metadata_bytes"], 24)
        self.assertEqual(m.alias_plan(1, 23, ["scanout"])[0]["metadata_bytes"], 24)

    def test_batch_boundaries(self):
        self.assertEqual([p["count"] for p in m.alias_plan(2, 25, ["offscreen"] * 65)], [32, 32, 1])
        self.assertEqual([p["count"] for p in m.alias_plan(2, 26, ["read_only"] * 65)], [64, 1])
        self.assertEqual(m.alias_plan(2, 26, []), [])
        self.assertEqual(m.alias_contract(2, 25, 33, 272, 33, 0, 0), "aliases")
        self.assertEqual(m.alias_contract(2, 26, 64, 519, 0, 64, 0), "layout")
        self.assertEqual(m.alias_contract(2, 26, 64, 520, 2**32 - 1, 65, 0), "resource")

    def test_sources_are_optional_and_stale_success_is_replaced(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(m, "REPORT", Path(temp)), \
                patch.object(m, "read_reviewed", side_effect=ValueError("pin_runtime")), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(m.main([]), 0)
            self.assertEqual(m.main(["--require-device"]), 2)
            target = Path(temp) / "source.json"
            target.write_text('{"status":"host-verified"}', encoding="utf8")
            self.assertEqual(m.main(["--sources"]), 2)
            self.assertEqual(m.parse_json(target.read_bytes())["status"], "blocked")


if __name__ == "__main__":
    unittest.main()
