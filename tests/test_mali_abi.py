import json
import unittest

from tools.mali_abi import DEMO, dry_run


class MaliLayoutTests(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads(DEMO.read_text(encoding="utf-8"))

    def rejected(self, index, reason, **changes):
        obj = json.loads(DEMO.read_text(encoding="utf-8"))
        obj["messages"][index].update(changes)
        with self.assertRaisesRegex(ValueError, reason):
            dry_run(obj)

    def test_metadata_only(self):
        result = dry_run(self.fixture)
        self.assertEqual(result["hardware_transactions"], 0)
        self.assertEqual(result["messages"], 9)
        self.assertFalse(result["device_verified"])
        self.assertIsNone(result["metal_available"])

    def test_wrong_abi_or_reply(self):
        self.rejected(0, "abi_or_queues", abi=1)
        self.rejected(0, "message_size", output=176)
        self.rejected(0, "abi_or_queues", max_subqueues=1)
        self.rejected(0, "metadata_types", selector=True)

    def test_unimplemented_extensions(self):
        for selector in (25, 26, 99):
            self.rejected(3, "unsupported_selector", selector=selector)

    def test_empty_and_malformed_aliases(self):
        self.rejected(3, "scanout_begin", alias_count=0, input=16)
        self.rejected(3, "scanout_begin", alias_count=1 << 32)
        self.rejected(3, "scanout_begin", reserved=1)
        self.rejected(3, "message_size", alias_count=1)

    def test_dual_queue_and_failed_completion(self):
        self.rejected(1, "dual_queue", subqueues=1)
        self.rejected(4, "submit", subqueue=1)
        self.rejected(5, "submit", flags=2)
        self.rejected(6, "scanout_end", command=8)
        self.rejected(6, "scanout_end", gpu_status=5)

    def test_order_and_incomplete(self):
        self.rejected(7, "order", selector=15)
        self.fixture["messages"].pop()
        with self.assertRaisesRegex(ValueError, "incomplete_transaction"):
            dry_run(self.fixture)

    def test_device_claims_and_other_builds(self):
        for field, value in [("kind", "capture"), ("board", "O81A"), ("build", "26C91")]:
            with self.assertRaisesRegex(ValueError, "identity"):
                dry_run({**self.fixture, field: value})


if __name__ == "__main__":
    unittest.main()
