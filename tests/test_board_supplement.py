"""Supplemental evidence must retain the reviewed device, version and source identities."""

import unittest
import copy
from tools import board


class ExtraEvidence(unittest.TestCase):
    def setUp(self):
        self.draft = board.load(board.BOARD / "board.draft.json")

    def test_each_record_remains_host_only(self):
        self.assertTrue(board.validate(self.draft))
        row = self.draft["supplemental"]
        self.assertEqual(len(row), 9)
        self.assertEqual(len({(x["repository"], x["file"]) for x in row}), 9)
        self.assertTrue(all(not x["device_verified"] and x["blocked"] for x in row))

    def test_no_branch_drift(self):
        for key, value in (
            ("symbol", "changed"),
            ("commit", "0" * 40),
            ("sha256", "a" * 64),
            ("blocked", ""),
            ("device_verified", True),
            ("line", 999),
        ):
            case = copy.deepcopy(self.draft)
            case["supplemental"][0][key] = value
            with self.assertRaises(ValueError):
                board.validate(case)

    def test_missing_or_extra(self):
        rows = self.draft["supplemental"]
        for x in [[], rows[:-1], rows + rows, rows[::-1]]:
            with self.assertRaises(ValueError):
                board.validate(dict(self.draft, supplemental=x))

    def test_scope(self):
        text = board.render(self.draft)
        for s in ("O80", "26C62", "Perf v2.6b", "补充核对", "类型 4", "类型 9", "设备构建 blocked"):
            self.assertIn(s, text)
