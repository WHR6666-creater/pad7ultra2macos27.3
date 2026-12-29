"""Detached text-only controls for the entry evidence checker."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import entry_source as entry


class Inputs(unittest.TestCase):
    def setUp(self):
        self.data = b"synthetic record\n"
        self.name = "sample.txt"
        self.oid = hashlib.sha1(b"blob %d\0" % len(self.data) + self.data,
                                usedforsecurity=False).hexdigest()
        slug, rev = entry.REVISIONS["parent"]
        self.record = {"slug": slug, "resolved_sha": rev, "modified": False,
                       "firmware_identity": None, "complete_build": False,
                       "files": {self.name: entry.digest(self.data)},
                       "blob_ids": {self.name: self.oid}}

    def check(self):
        return entry.locked(self.data, self.record, "parent", self.name, self.oid)

    def test_independent_lock_accepts_unrelated_growth(self):
        self.record["files"]["later-added.txt"] = "other"
        self.assertEqual(self.check(), self.data.decode())

    def test_wrong_revision_rejected(self):
        self.record["resolved_sha"] = "0" * 40
        with self.assertRaisesRegex(ValueError, "input.revision"):
            self.check()

    def test_hash_drift_rejected(self):
        self.record["files"][self.name] = "0" * 64
        with self.assertRaisesRegex(ValueError, "input.digest"):
            self.check()

    def test_blob_replacement_rejected_even_with_updated_lock(self):
        self.data = b"modified\n"
        self.record["files"][self.name] = entry.digest(self.data)
        self.record["blob_ids"][self.name] = hashlib.sha1(
            b"blob %d\0" % len(self.data) + self.data, usedforsecurity=False).hexdigest()
        with self.assertRaisesRegex(ValueError, "input.digest"):
            self.check()

    def test_comparison_cannot_claim_real_firmware(self):
        self.record["firmware_identity"] = "unreviewed"
        with self.assertRaisesRegex(ValueError, "input.comparison"):
            self.check()

    def test_legacy_key_supported_but_local_edit_rejected(self):
        self.record.pop("modified")
        self.record["git_blob_ids"] = self.record.pop("blob_ids")
        self.record.update(remote_resolved=True, local_modifications=False)
        self.assertEqual(self.check(), "synthetic record\n")
        self.record["local_modifications"] = True
        with self.assertRaisesRegex(ValueError, "input.lock"):
            self.check()

    def test_fixed_filenames(self):
        for role, source, path, oid in entry.FILES.values():
            self.assertIn(role, entry.REVISIONS)
            self.assertIn(source, ("refresh", "uefi", "rehearsal"))
            self.assertNotIn("..", path.split("/"))
            self.assertFalse(Path(path).is_absolute())
            self.assertRegex(oid, "^[0-9a-f]{40}$")
            self.assertNotRegex(path.lower(), r"credential|certificate|secureboot|key[s.]|\.py$|\.sh$")


class Declarations(unittest.TestCase):
    def test_order_excludes_comments_preserves_original_line_numbers(self):
        text = '/* early();\nlate(); */\nfirst(); // late();\n"//data";\nlate();'
        clean = entry.code(text)
        self.assertEqual(entry.trace(clean, "first();", '"//data"', "late();"), [3, 4, 5])
        for steps in (("late();", "first();"), ("early();",), ("",)):
            with self.assertRaisesRegex(ValueError, "path.order"):
                entry.trace(clean, *steps)

    def test_duplicate_module_type_rejected(self):
        with self.assertRaisesRegex(ValueError, "declaration.ambiguous"):
            entry.declaration("MODULE_TYPE = SEC\nMODULE_TYPE = DXE_DRIVER", "MODULE_TYPE")

    def test_binding_skips_comments_and_unrelated_names(self):
        text = "# PlatformPeiLib|other\nSomePlatformPeiLib|other\nPlatformPeiLib|path/example.inf\n"
        self.assertEqual(entry.binding(text, "PlatformPeiLib"), ["path/example.inf"])
        self.assertEqual(entry.binding(text, "PlatformSecLib"), [])

    def test_true_depex_is_not_a_dispatch_order(self):
        doc = "MODULE_TYPE = DXE_DRIVER\nENTRY_POINT = Start\n[Sources]\ntest.c\n[Depex]\nTRUE\n"
        self.assertEqual(entry.driver(doc, "Start", "test.c"), [3, 4, 5, 6])
        with self.assertRaises(ValueError):
            entry.driver(doc.replace("TRUE", "FALSE"), "Start", "test.c")
        with self.assertRaises(ValueError):
            entry.driver(doc.replace("DXE_DRIVER", "SEC"), "Start", "test.c")

    def test_literal_constants_only(self):
        self.assertEqual(entry.integer("#define TEST 0x7ULL // note", "TEST"), 7)
        with self.assertRaisesRegex(ValueError, "declaration.integer"):
            entry.integer("#define TEST (1 + 2)", "TEST")

    def test_static_word_declarations(self):
        self.assertEqual(entry.const64("movz x2, #0x10\nmovk x2, #0x2, lsl #16\n", "x2"), 131088)
        for bad in ("movk x2, #0x1", "movz x2, #0x10000",
                    "movz x2, #0x1\nmovk x2, #0x2", "movz x2, #0x1, lsl #17"):
            with self.subTest(case=bad), self.assertRaises(ValueError):
                entry.const64(bad, "x2")
        with self.assertRaisesRegex(ValueError, "shim.register"):
            entry.const64("movz x0, #0x12", "x0")

    def test_guid_initializer_in_source_order(self):
        value = "G = {0x11223344,0x55,0x6677,{0x8,0x99,0xAA,0xb,0xcc,0xDD,0xEE,0xff}};"
        self.assertEqual(entry.guid(value, "G"), "11223344-0055-6677-0899-aa0bccddeeff")
        for change in (value.replace("0xff", "0x1ff"), value.replace("0x8,", ""), "// " + value):
            with self.assertRaises(ValueError):
                entry.guid(change, "G")

    def test_struct_fields_bound_to_their_own_type(self):
        text = ("typedef struct { Word Header; } Other;\n"
                "typedef struct {\n Word Header;\n Id Name;\n} Target;\n")
        self.assertEqual(entry.type_fields(text, "Target", ("Word Header", "Id Name")), [3, 4])
        with self.assertRaisesRegex(ValueError, "type.members"):
            entry.type_fields(text.replace("Word Header;\n", ""), "Target", ("Word Header", "Id Name"))
        with self.assertRaisesRegex(ValueError, "type.definition"):
            entry.type_fields(text + text, "Target", ("Word Header", "Id Name"))

    def test_entry_claim_in_comment_is_not_a_source_record(self):
        with self.assertRaisesRegex(ValueError, "ram.direct_paths"):
            entry.consumer("// GetFirstGuidHob (mEntryArgHobGuid);\n")

    def test_new_table_fallback_requires_fresh_review(self):
        with self.assertRaisesRegex(ValueError, "ram.direct_paths"):
            entry.consumer("GetFirstGuidHob (h); PublishInitrd (); PublishInitrd (); gFdtTableGuid;")


class Modes(unittest.TestCase):
    def test_offline_zero_reference_access(self):
        with patch.object(entry, "read_bytes", side_effect=AssertionError("unexpected input")):
            report = entry.audit()
        self.assertFalse(report["target_ready"] or report["entry_hob_observed"] or report["source_checked"])
        self.assertFalse(report["device_accessed"] or report["same_fdt_proven"])
        self.assertIsNone(report["same_firmware_identity"])
        self.assertIsNone(report["block_protocol_published"])

    def test_failure_overwrites_stale_success(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(entry, "OUT", Path(folder)), \
             patch.object(entry, "read_inputs", side_effect=FileNotFoundError("not a report")), \
             contextlib.redirect_stdout(io.StringIO()):
            path = Path(folder) / "sources.json"
            path.write_text('{"status":"prior"}', encoding="utf8")
            self.assertEqual(entry.main(["--sources"]), 2)
            data = json.loads(path.read_bytes())
            self.assertEqual(data["status"], "invalid")
            self.assertFalse(data["source_checked"] or data["target_ready"])
            self.assertNotIn("not a report", str(data))

    def test_cli_target_never_approved(self):
        with patch.object(entry, "publish"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(entry.main([]), 0)
            self.assertEqual(entry.main(["--require-target"]), 2)


if __name__ == "__main__":
    unittest.main()
