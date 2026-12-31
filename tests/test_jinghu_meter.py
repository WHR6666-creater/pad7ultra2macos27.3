# SPDX-License-Identifier: MIT
"""The portable regression verifies the local evidence, not AppKit or hardware."""
from __future__ import annotations

import io
import json
import plistlib
from pathlib import Path
import stat
import struct
import unittest
from unittest import mock
import zipfile

from tools.menubar import package_app as pkg
from tools.menubar import verify_meter as meter


def proof():
    return json.loads(meter.PROOF.read_bytes())


def headers():
    # Header envelope only. No executable instructions or signing implementation.
    size = 1024
    image = bytearray(size)
    text = struct.pack("<II16sQQQQIIII", 0x19, 72, b"__TEXT", 0, 0, 0, 768, 5, 5, 0, 0)
    lib = b"/usr/lib/libSystem.B.dylib".ljust(32, b"\x00")
    commands = b"".join((
        text,
        struct.pack("<6I", 0x32, 24, 1, 12 << 16, 12 << 16, 0),
        struct.pack("<IIQQ", 0x80000028, 24, 512, 0),
        struct.pack("<6I", 0xC, 24 + len(lib), 24, 0, 0, 0) + lib,
        struct.pack("<4I", 0x1D, 16, 976, 48),
    ))
    image[:32] = struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, 2, 5, len(commands), 0x200000, 0)
    image[32:32+len(commands)] = commands
    return bytes(image)


def notices():
    return {"LICENSE.txt": b"MIT License", "Go-LICENSE.txt": b"Go Authors",
            "purego-LICENSE.txt": b"Apache License", "NOTICE.txt": pkg.NOTICE.encode("utf8")}


class JinghuMeterTests(unittest.TestCase):
    def test_offline_record_is_tied_to_sources(self):
        meter.audit_sources()
        meter.check(proof())
        self.assertEqual(meter.source_lock()["commit"], meter.REVISION)
        self.assertIn("bridge.go", proof()["inputs"])
        self.assertIn("main_darwin.go", proof()["inputs"])
        self.assertIn("testdata/bridge.c", proof()["inputs"])

    def test_never_upgrade_host_evidence(self):
        for key in ("device_tested", "appkit_run", "notarized"):
            changed = proof()
            changed["package"][key] = True
            with self.assertRaises(ValueError):
                meter.check(changed)
        for change in ("source", "target", "case"):
            record = proof()
            if change == "source":
                record["inputs"]["battery.go"] = "0" * 64
            if change == "target":
                record["package"]["executable"]["platform"] = "iOS"
            if change == "case":
                record["tests_passed"].remove("TestBridgeFixture")
            with self.assertRaises(ValueError):
                meter.check(record)

    def test_arm64_macos_required(self):
        data = headers()
        self.assertEqual(pkg.inspect_executable(data)["entry"], 512)
        for offset, number in ((0, 0), (4, 0x01000007), (8, 2), (12, 6), (16, 1000),
                               (20, 32), (36, 7), (92, 7), (112, 2), (136, 1)):
            corrupt = bytearray(data)
            struct.pack_into("<I", corrupt, offset, number)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                pkg.inspect_executable(bytes(corrupt))
        for length in (0, 16, 32, 224, 1000):
            with self.assertRaises(ValueError):
                pkg.inspect_executable(data[:length])

    def test_accessory_only_plist(self):
        body = plistlib.loads(pkg.plist_data())
        self.assertIs(body["LSUIElement"], True)
        self.assertEqual(body["CFBundlePackageType"], "APPL")
        self.assertEqual(body["CFBundleExecutable"], pkg.PRODUCT)
        self.assertEqual(body["CFBundleShortVersionString"], pkg.VERSION)
        self.assertFalse(any(k.startswith(("SMPrivileged", "NSAppTransport")) for k in body))

    def test_zip_reproducibility_and_executable_permissions(self):
        raw = pkg.archive(headers(), notices())
        self.assertEqual(raw, pkg.archive(headers(), notices()))
        info = pkg.inspect_archive(raw)
        self.assertEqual(info["sha256"], pkg.digest(raw))
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual(z.getinfo(pkg.BINARY).external_attr >> 16, stat.S_IFREG | 0o755)
            self.assertTrue(all(p.startswith(pkg.CONTENTS) for p in z.namelist()))

    def test_reject_extra_files_permissions_and_license_loss(self):
        raw = pkg.archive(headers(), notices())
        for change in ("extra", "permission", "symlink", "plist"):
            buf = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(raw)) as src, zipfile.ZipFile(buf, "w") as dst:
                for item in src.infolist():
                    content = src.read(item)
                    if item.filename == pkg.BINARY and change in {"permission", "symlink"}:
                        mode = stat.S_IFREG | 0o644 if change == "permission" else stat.S_IFLNK | 0o755
                        item.external_attr = mode << 16
                    if item.filename == pkg.PLIST and change == "plist":
                        content = b"wrong metadata"
                    dst.writestr(item, content)
                if change == "extra":
                    dst.writestr("extra", b"not bundled")
            with self.assertRaises(ValueError):
                pkg.inspect_archive(buf.getvalue())
        incomplete = notices()
        incomplete.pop("purego-LICENSE.txt")
        with self.assertRaises(ValueError):
            pkg.archive(headers(), incomplete)

    def test_absent_references_do_not_count_as_a_match(self):
        with mock.patch.object(meter, "ROOT", Path(__file__)):
            with self.assertRaises((OSError, ValueError)):
                meter.check_sources()

    def test_native_menu_keys_match_model(self):
        import re
        view = (meter.HERE / "view.go").read_text("utf8")
        menu = (meter.HERE / "main_darwin.go").read_text("utf8")
        lines = set(re.findall(r'^\s*"([a-z]+)":', view, flags=re.MULTILINE))
        keys = set(re.findall(r'a\.(?:line|item|sub)\(\w+, "([a-z]+)"', menu))
        self.assertEqual(lines, keys)
        self.assertIn("energy", lines)
        self.assertIn("thermal", lines)
        self.assertIn("time", lines)
