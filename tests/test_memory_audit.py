"""Independent boundary and provenance audit. No helper from the interval engine."""
from __future__ import annotations

import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.jinghu_memory import audit

ROOT = Path(__file__).resolve().parents[1]
TOP = (1 << 64) - 1


def snapshot(start=0, stop=16 * 4096):
    return {
        "schema_version": 1, "device": "jinghu", "board": "O80", "build": "26C62",
        "firmware": "test-o80-a", "kind": "synthetic", "page_size": 4096, "installed_bytes": 12 << 30,
        "source": "test-independent", "capture_id": "simulation-a",
        "ram": [{"source": "dram-a", "bank": "Bank0", "start": start, "end": stop}],
        "windows": [{"source": "fw-a", "owner": "conventional", "start": start, "end": stop}],
        "exclude": [],
    }


class IndependentMemoryAudit(unittest.TestCase):
    def reject(self, doc):
        try:
            result = audit(doc)
        except ValueError:
            return
        self.assertEqual(result["status"], "blocked")
        self.assertNotIn("pages", result)
        self.assertFalse(result["device_verified"])
        self.assertIsNone(result["runtime_free_bytes"])
        self.assertIsNone(result["xnu_owned_bytes"])

    def test_placeholder_and_missing_provenance(self):
        for unknown in (" unknown ", "?", "NONE", "n/a", "未知", "   ", None):
            for key in ("firmware", "source"):
                with self.subTest(key=key, value=unknown):
                    self.reject(snapshot() | {key: unknown})
            for group in ("ram", "windows"):
                with self.subTest(group=group, value=unknown):
                    doc = snapshot()
                    doc[group][0]["source"] = unknown
                    self.reject(doc)

    def test_capture_must_be_identifiable(self):
        doc = snapshot() | {"kind": "capture"}
        doc.pop("capture_id")
        self.reject(doc)
        for value in ("", "unknown", None, []):
            self.reject(doc | {"capture_id": value})

    def test_mixed_records_must_block_even_when_outside_ram(self):
        for key, value in (
            ("capture_id", "simulation-b"), ("device", "violin"), ("board", "O81A"),
            ("firmware", "test-o80-b"), ("page_size", 16384), ("page_size", 4096.0),
            ("installed_bytes", 16 << 30), ("kind", "capture"), ("build", "26C91"),
        ):
            for group in ("ram", "windows", "exclude"):
                with self.subTest(field=key, group=group):
                    doc = snapshot()
                    attrs = {"ram": {"bank": "Bank0"}, "windows": {"owner": "conventional"},
                             "exclude": {"reason": "cross-check"}}
                    doc[group].append({"source": "late", "start": 1 << 49, "size": 8192,
                                       **attrs[group], key: value})
                    self.reject(doc)

    def test_provenance_retained_even_for_disjoint_cuts(self):
        doc = snapshot()
        doc["exclude"].extend([
            {"source": "handoff-a", "start": 8192, "size": 4096, "reason": "console"},
            {"source": "handoff-b", "start": 8192, "size": 4096, "reason": "dma"},
            {"source": "handoff-c", "start": 1 << 40, "size": 4096, "reason": "device"},
        ])
        result = audit(doc)
        self.assertEqual(result["capture_id"], doc["capture_id"])
        reasons = {(r["source"], r["reason"]) for r in result["records"] if r["group"] == "exclude"}
        self.assertEqual(reasons, {(r["source"], r["reason"]) for r in doc["exclude"]})
        self.assertEqual(result["pages"]["4096"]["handoff_candidate_bytes"], 65536 - 4096)

    def test_conflicting_ram_permissions_one_byte_overlap(self):
        doc = snapshot()
        doc["ram"].append({"bank": "Bank0", "source": "dram-b", "start": 65535, "size": 2, "owner": "unknown"})
        self.reject(doc)

    def test_adjacent_different_ownership_is_legal(self):
        doc = snapshot()
        doc["windows"].append({"source": "tee-a", "start": 65536, "size": 16, "owner": "tee"})
        result = audit(doc)
        self.assertEqual(result["status"], "evaluated")
        self.assertEqual(result["pages"]["4096"]["handoff_candidate_bytes"], 65536)
        doc["windows"][1]["start"] = 65535
        self.reject(doc)

    def test_bank2_permission_alone_never_authorizes(self):
        doc = snapshot(0x800000000, 0x840000000)
        doc["ram"][0]["bank"] = "Bank2"
        self.reject(doc)

    def test_raw_efi_attributes_conservative_at_both_entry_points(self):
        # Direct normalized snapshots should not silently accept an explicitly
        # provided EFI attribute mask rejected by the binary EFI importer.
        for attributes in (0, 1, 0x20008, 0x40008, 0x1008, 1 << 63, "0x8000000000000008", TOP):
            with self.subTest(attributes=attributes):
                doc = snapshot()
                doc["windows"][0]["attributes"] = attributes
                self.reject(doc)
        for attributes in (8, 0xF, "0x10008"):
            doc = snapshot()
            doc["windows"][0]["attributes"] = attributes
            self.assertEqual(audit(doc)["pages"]["16384"]["handoff_candidate_bytes"], 65536)

    def test_upper_boundary_no_wrap_or_partial_last_page(self):
        doc = snapshot(hex((1 << 64) - 65536), str(TOP))
        result = audit(doc)
        for page in (4096, 16384):
            detail = result["pages"][str(page)]
            self.assertEqual(detail["handoff_candidate_bytes"], 65536 - page)
            self.assertEqual(detail["alignment_loss_bytes"], page - 1)
            self.assertEqual(int(detail["banks"]["Bank0"]["ranges"][-1]["end"], 16), (1 << 64) - page)
        for row in ({"start": "0xffffffffffffffff", "size": "0x1"},
                    {"start": "0xffffffffffff0000", "size": "65536"},
                    {"start": 0, "end": str(1 << 64)}, {"start": 0, "end": "０４０９６"}):
            self.reject(snapshot() | {"exclude": [row | {"source": "tail", "reason": "invalid tail"}]})

    def test_one_byte_hole_across_bank_boundary(self):
        doc = snapshot(stop=8 * 16384)
        doc["ram"][0]["end"] = 4 * 16384
        doc["ram"].append({"source": "dram-b", "bank": "Bank1", "start": 4 * 16384, "end": 8 * 16384})
        doc["exclude"] = [{"source": "dma", "reason": "edge", "start": 4 * 16384 - 1, "size": 2}]
        result = audit(doc)
        for page in (4096, 16384):
            page_data = result["pages"][str(page)]
            self.assertEqual(page_data["handoff_candidate_bytes"], 8 * 16384 - 2 * page)
            for bank in ("Bank0", "Bank1"):
                self.assertEqual(page_data["banks"][bank]["bytes"], 4 * 16384 - page)

    def test_absolute_high_address_random_page_oracle(self):
        # Both permit ranges are intentionally fragmented and duplicated. A page
        # qualifies only if no byte is missing, regardless of 64-bit offset.
        rng = random.Random(0x0802026)
        for page in (4096, 16384):
            for _ in range(40):
                base = (1 << 64) - 12 * page
                size = 11 * page
                cuts = [rng.randrange(1, size) for _ in range(6)]
                ranges = [(n - 1, n + 1) for n in cuts]
                low = rng.randrange(1, size // 3)
                high = rng.randrange(size * 2 // 3, size)
                gap = rng.randrange(low, high - 1)
                permit = [(low, gap), (gap + 1, high), (low, gap)]
                expected = {base + n for n in range(0, size, page)
                            if low <= n and n + page <= high and gap not in range(n, n + page)
                            and not any(a < n + page and b > n for a, b in ranges)}
                doc = snapshot(base, base + size)
                doc["windows"] = [{"start": hex(base + a), "size": b - a, "owner": "conventional",
                                   "source": "efi-a"} for a, b in permit]
                doc["exclude"] = [{"start": base + a, "end": base + b, "source": "dma", "reason": "active"}
                                  for a, b in ranges]
                detail = audit(doc)["pages"][str(page)]["banks"]["Bank0"]
                actual = {n for row in detail["ranges"]
                          for n in range(int(row["start"], 16), int(row["end"], 16), page)}
                self.assertEqual(actual, expected)
                self.assertEqual(detail["bytes"], page * len(expected))

    def test_cli_bad_encoding_duplicate_input_and_giant_integer(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "reports") as temp:
            out = Path(temp)
            path = out / "specimen.json"
            good = json.dumps(snapshot()).encode()
            cli = [sys.executable, str(ROOT / "tools/jinghu_memory.py"), "--input", str(path), "--out", temp]
            for data in (good, good.replace(b'"board": "O80"', b'"board":"O81A","board":"O80"'),
                         b"\xff\xfe", b"[" * 5000, good.replace(b'"start": 0', b'"start": ' + b"8" * 5000)):
                path.write_bytes(data)
                ret = subprocess.run(cli, capture_output=True)
                report = json.loads((out / "summary.json").read_bytes())
                if data == good:
                    self.assertEqual(ret.returncode, 0)
                    self.assertIn("pages", report)
                else:
                    self.assertEqual(ret.returncode, 2, ret.stderr)
                    self.assertEqual(report["status"], "blocked")
                    self.assertNotIn("pages", report)
                    self.assertNotIn(b"evaluated", (out / "summary.md").read_bytes())


if __name__ == "__main__":
    unittest.main()
