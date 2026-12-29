import tempfile
from pathlib import Path
import unittest
from tools import check_public as check


class PublicCheckout(unittest.TestCase):
    def test_catalog_is_self_contained(self):
        from tools import catalog

        self.assertEqual(catalog.CAT, check.ROOT / "fixtures/repositories.json")
        self.assertEqual(catalog.catalog()[0]["unique"], 170)

    def test_export_path(self):
        self.assertEqual(
            check.exact_file(check.ROOT, "tools/check_public.py"),
            check.ROOT / "tools/check_public.py",
        )
        for bad in (
            "",
            "/etc/os-release",
            "../repos.json",
            "reports/../README.md",
            "reports//bad",
            "reports/./bad",
            "C:/Users/test",
            "tools\\test",
            "reports/private/suite.log",
            "refs/base",
            ".git/config",
            "tools/other:stream",
            "tests/invalid\x00",
            "tools/../build/foo",
        ):
            with self.subTest(name=bad), self.assertRaises(ValueError):
                check.exact_file(check.ROOT, bad)

    def test_no_partial_or_hardware_receipt(self):
        import json

        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            (root / "reports").mkdir()
            for field, value in (
                ("status", "incomplete"),
                ("bootable", True),
                ("device_verified", True),
                ("device_accessed", True),
                ("bootable", 0),
            ):
                doc = dict(
                    status="host-verified",
                    bootable=False,
                    device_verified=False,
                    device_accessed=False,
                )
                doc[field] = value
                (root / "reports/delivery.json").write_text(json.dumps(doc), "utf8")
                with self.assertRaisesRegex(ValueError, "offline snapshot"):
                    check.inspect(root)

    def test_modified_bytes(self):
        import json

        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            (root / "reports").mkdir()
            (root / "README.md").write_bytes(b"changed")
            doc = dict(
                status="host-verified",
                bootable=False,
                device_verified=False,
                device_accessed=False,
                source_sha256={"README.md": "0" * 64},
                evidence_sha256={},
            )
            (root / "reports/delivery.json").write_text(json.dumps(doc), "utf8")
            with self.assertRaisesRegex(ValueError, "different bytes"):
                check.inspect(root)
