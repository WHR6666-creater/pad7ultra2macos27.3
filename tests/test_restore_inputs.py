"""No system images. These tiny DER/plist fixtures have no Apple payloads."""
import copy
import hashlib
import tempfile
from pathlib import Path
import struct
import unittest

from tools.bringup import restore as r


def field(tag, value):
    n = len(value)
    return bytes([tag, n] if n < 128 else [tag, 129, n]) + value


def example(kind=b"trst", body=b"host-only", extra=b""):
    return field(48, field(22, b"IM4P") + field(22, kind) + field(22, b"1") + field(4, body) + extra)


def records():
    version = dict(ProductVersion="27.3", ProductBuildVersion="26C62")
    parts = {name: {"Info": {"Path": f"Firmware/fixture-{i}"}} for i, name in enumerate(r.MEMBERS)}
    parts["KernelCache"]["Info"]["Path"] = "kernelcache.release.mac17j"
    info = dict(DeviceClass="k114cap", RestoreBehavior="Erase", Variant=r.VARIANT)
    identity = dict(Info=info, Manifest=parts, ApChipID="0x6050", ApBoardID="0x04")
    update = copy.deepcopy(identity)
    update["Info"]["RestoreBehavior"] = "Update"
    return version, dict(version, SupportedProductTypes=["Mac17,11"], BuildIdentities=[identity, update])


def thin(version=b"27.3.0", xnu=b"13432.61.2", sub=0xC0000002, kind=12):
    prefix = struct.pack("<8I", 0xFEEDFACF, 0x100000C, sub, kind, 1, 8, 0, 0)
    return prefix + bytes(8) + b"Darwin Kernel Version " + version + b": demo xnu-" + xnu + b"~1\0"


class Restore(unittest.TestCase):
    def test_select_one_identity_even_with_update(self):
        self.assertEqual(set(r.unique_identity(*records())), set(r.MEMBERS))

    def test_ambiguous_identity(self):
        system, manifest = records()
        manifest["BuildIdentities"].append(manifest["BuildIdentities"][0])
        with self.assertRaises(ValueError):
            r.unique_identity(system, manifest)

    def test_wrong_region_of_manifest(self):
        for key, value in (("ApChipID", "0x6051"), ("ApBoardID", "0x03"),
                           ("ApBoardID", "04"), ("ApChipID", 24656)):
            system, manifest = records()
            manifest["BuildIdentities"][0][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                r.unique_identity(system, manifest)

    def test_lookalike_identity(self):
        for key, value in (("DeviceClass", "other"), ("Variant", "Upgrade"),
                           ("RestoreBehavior", "Update")):
            system, manifest = records()
            manifest["BuildIdentities"][0]["Info"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                r.unique_identity(system, manifest)

    def test_system_and_manifest_independently_pinned(self):
        for version, build in (("27.3", "26C5035r"), ("27.3.1", "26C91"), ("27.3", "")):
            for i in (0, 1):
                docs = records()
                docs[i].update(ProductVersion=version, ProductBuildVersion=build)
                with self.subTest(build=build, doc=i), self.assertRaises(ValueError):
                    r.unique_identity(*docs)

    def test_manifest_product(self):
        system, manifest = records()
        for product in ([], ["Mac17,1"], "Mac17,11"):
            manifest["SupportedProductTypes"] = product
            with self.assertRaises(ValueError):
                r.unique_identity(system, manifest)

    def test_missing_component(self):
        for name in r.MEMBERS:
            system, manifest = records()
            del manifest["BuildIdentities"][0]["Manifest"][name]
            with self.assertRaises(ValueError):
                r.unique_identity(system, manifest)

    def test_member_path(self):
        for name in ("kernelcache.release.mac17j", "../k", "/absolute", "one//two", "c:/two", "a\\b"):
            system, manifest = records()
            manifest["BuildIdentities"][0]["Manifest"]["DeviceTree"]["Info"]["Path"] = name
            with self.subTest(name=name), self.assertRaises(ValueError):
                r.unique_identity(system, manifest)

    def test_member_sha384(self):
        raw = example()
        entry = {"Digest": hashlib.sha384(raw).digest()}
        self.assertEqual(r.check_member(raw, entry, "trst"), b"host-only")
        for change in (b"", b"\0" * 48, entry["Digest"].hex(), memoryview(entry["Digest"])):
            with self.assertRaises(ValueError):
                r.check_member(raw, {"Digest": change}, "trst")

    def test_single_byte_corruption(self):
        raw = example()
        ref = {"Digest": hashlib.sha384(raw).digest()}
        for i in range(len(raw)):
            with self.assertRaises(ValueError):
                r.check_member(raw[:i] + bytes([raw[i] ^ 1]) + raw[i+1:], ref, "trst")

    def test_nonminimal_lengths(self):
        for raw in (b"\4\x80", b"\4\x81\1x", b"\4\x82\0\1x", b"\4\xff", b"\x1f\0",
                    b"\4\x85\1\1\1\1\1", b"\4\2X"):
            with self.assertRaises(ValueError):
                r.field(raw, 0, len(raw))

    def test_long_form(self):
        self.assertEqual(len(r.container(example(body=bytes(128)), "trst")), 128)

    def test_all_truncations(self):
        whole = example()
        for n in range(len(whole)):
            with self.assertRaises(ValueError):
                r.container(whole[:n], "trst")
        with self.assertRaises(ValueError):
            r.container(whole + b"\0", "trst")

    def test_wrong_type_and_structure(self):
        for blob in (example(b"trca"), example(body=b""), example().replace(b"IM4P", b"IMG4"),
                     example(extra=field(48, b"")), example(extra=b"\x30\0" * 3)):
            with self.assertRaises(ValueError):
                r.container(blob, "trst")

    def test_unknown_compression(self):
        suffix = field(48, b"") + field(160, b"")
        for body in (b"bvx2fake", b"unknown"):
            with self.assertRaises(ValueError):
                r.container(example(b"krnl", body, suffix), "krnl")

    def test_version_pair(self):
        self.assertEqual(r.kernel_version(thin())["xnu"], "13432.61.2")
        for data in (thin(b"25.5.0"), thin(xnu=b"12377.121.6"), thin(kind=2), thin(sub=0),
                     thin() + thin(b"25.5.0"), thin()[:31]):
            with self.assertRaises(ValueError):
                r.kernel_version(data)

    def test_local_file_bound(self):
        with tempfile.TemporaryDirectory() as root:
            p = Path(root).resolve() / "local"
            p.write_bytes(b"demo")
            pin = (4, r.digest(b"demo"))
            self.assertEqual(r.read_file(p, pin), b"demo")
            for data in (b"dem", b"demo!", b"demo"[::-1]):
                p.write_bytes(data)
                with self.assertRaises(ValueError):
                    r.read_file(p, pin)

    def test_unknown_members_do_not_grant_execution(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):
                r.verify(root, Path(root) / "absent")
