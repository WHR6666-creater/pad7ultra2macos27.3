"""Small, synthetic byte fixtures only. None is a real kernel or executed."""
import struct
import tempfile
import unittest
from pathlib import Path
import tomllib

from tools.xnu_host import compare, elf_host, evidence, macho, pins

BOARD = Path(__file__).resolve().parents[1] / "boards/jinghu/host-26C62"


def scratch():
    out = evidence.ROOT / "build"
    out.mkdir(exist_ok=True)
    return tempfile.TemporaryDirectory(dir=out)


def fixture():
    data = bytearray(1536)
    loc = {}

    def put(pos, fmt, *values):
        struct.pack_into("<" + fmt, data, pos, *values)

    def segment(pos, name, sec, off, length, prot):
        loc[sec] = pos
        put(pos, "II16s4Q4I", 0x19, 152, name.encode(), 0x1000 + off, length, off, length, prot, prot, 1, 0)
        put(pos + 72, "16s16s2Q8I", sec.encode(), name.encode(), 0x1000 + off, length,
            off, 2, 0, 0, 0, 0, 0, 0)
        return pos + 152

    pos = segment(32, "__TEXT", "__thread_starts", 920, 8, 1)
    pos = segment(pos, "__TEXT_EXEC", "__text", 944, 32, 5)
    put(944, "2I", 1, 2)
    loc["version"] = pos
    put(pos, "6I", 0x32, 24, 2, 27 << 16, 27 << 16, 0)
    pos += 24
    loc["thread"] = pos
    put(pos, "4I", 5, 288, 6, 68)
    put(pos + 272, "Q", 0x1000 + 944)
    pos += 288
    loc["symtab"] = pos
    strings = b"\0__start\0_jh_plan\0"
    put(pos, "6I", 2, 24, 1024, 2, 1152, len(strings))
    put(1024, "IBBHQ", 1, 15, 2, 0, 0x1000 + 944)
    put(1040, "IBBHQ", 9, 15, 2, 0, 0x1000 + 948)
    data[1152:1152 + len(strings)] = strings
    put(0, "8I", 0xFEEDFACF, 0x100000C, 0x80000002, 2, 5, pos + 24 - 32, 1, 0)
    return data, loc


class TestKernelAudit(unittest.TestCase):
    def setUp(self):
        self.data, self.pos = fixture()

    def reject(self, edits):
        for offset, fmt, value in edits:
            with self.subTest(location=offset, value=value):
                data = self.data.copy()
                struct.pack_into("<" + fmt, data, offset, value)
                with self.assertRaises(ValueError):
                    macho.audit_kernel(bytes(data), ["jh_plan"])

    def test_positive_read_only(self):
        before = bytes(self.data)
        report = macho.audit_kernel(self.data, ["jh_plan"])
        self.assertEqual(before, self.data)
        self.assertEqual(report["entry"], hex(0x1000 + 944))
        self.assertEqual((report["api_symbols"], report["undefined"]), (1, 0))

    def test_wrong_slice_and_type(self):
        self.reject([(0, "I", 0), (4, "I", 12), (8, "I", 0), (8, "I", 0x10002),
                     (12, "I", 1), (24, "I", 0)])

    def test_command_boundaries(self):
        self.reject([(16, "I", 0), (16, "I", 1 << 31), (20, "I", len(self.data)),
                     (36, "I", 0), (36, "I", 151), (36, "I", 144), (96, "I", 2)])
        for length in (0, 28, 32, 104, 350, 600, 948, 1159):
            with self.subTest(size=length), self.assertRaises(ValueError):
                macho.audit_kernel(self.data[:length])

    def test_abi_mismatch(self):
        v = self.pos["version"]
        self.reject([(v, "I", 0), (v + 8, "I", 1), (v + 12, "I", 17 << 16), (v + 20, "I", 1)])

    def test_object_and_final_are_distinct(self):
        with self.assertRaises(ValueError):
            macho.audit_object(self.data)
        obj = struct.pack("<14I", 0xFEEDFACF, 0x100000C, 2, 1, 1, 24, 0, 0,
                          0x32, 24, 2, 27 << 16, 0, 0)
        self.assertEqual(macho.audit_object(obj), 0)
        with self.assertRaises(ValueError):
            macho.audit_kernel(obj)

    def test_entry_pc_and_definition(self):
        t = self.pos["thread"]
        self.reject([(t, "I", 0), (t + 8, "I", 1), (t + 12, "I", 56),
                     (t + 272, "Q", 0), (t + 272, "Q", 0x1000 + 948),
                     (t + 272, "Q", 0x1000 + 945), (t + 272, "Q", 0x1000 + 976),
                     (944, "I", 0), (1032, "Q", 0), (1029, "B", 1)])

    def test_section_mappings(self):
        s = self.pos["__text"]
        self.reject([(s + 24, "Q", (1 << 64) - 3), (s + 32, "Q", 1),
                     (s + 40, "Q", len(self.data)), (s + 60, "I", 1),
                     (s + 60, "I", 7), (s + 88, "B", 0), (s + 112, "Q", 33),
                     (s + 120, "I", 943), (s + 124, "I", 64), (s + 136, "I", 1),
                     (self.pos["__thread_starts"] + 112, "Q", 0)])

    def test_symbol_and_string_bounds(self):
        t = self.pos["symtab"]
        self.reject([(t, "I", 0), (t + 8, "I", 4096), (t + 12, "I", 0),
                     (t + 16, "I", 1024), (t + 20, "I", 5000),
                     (1024, "I", 42), (1028, "B", 1), (1044, "B", 14),
                     (1045, "B", 1), (1048, "Q", 1), (1169, "B", 1)])

    def test_absent_or_repeated_board_api(self):
        for names in (["jh_plan", "jh_extra"], ["jh_plan", "jh_plan"]):
            with self.assertRaises(ValueError):
                macho.audit_kernel(self.data, names)


class TestO80LinkBoard(unittest.TestCase):
    def test_staging_guard(self):
        doc = tomllib.loads((BOARD / "board.toml").read_text("utf8"))
        self.assertIs(doc["board"]["example"], True)
        self.assertEqual(doc["board"]["os_profile"], "macos-27.3-26C62")
        self.assertEqual(doc["arch"]["page_size"], 16384)
        self.assertNotIn("payload", doc)
        self.assertEqual(doc["kernel"]["patch_series"], ["device:patches/xnu/series"])
        self.assertEqual(set(doc["package"]["defconfig"]), {"macos-27.3-26C62"})

    def test_kernel_inputs(self):
        lines = (BOARD / "patches/xnu/series").read_text("utf8").splitlines()
        patches = [s for s in lines if s and not s.startswith("#")]
        self.assertEqual(len(patches), len(set(patches)))
        self.assertTrue(all(s.startswith(("soc:", "arch:", "os:")) for s in patches))
        self.assertTrue(any(s.endswith("/window-outside-memory-adoption.patch") for s in patches))
        self.assertTrue(any(s.endswith("/window-memory-excluded-ranges.patch") for s in patches))
        self.assertEqual(sum(s.startswith("soc:") for s in patches), 1)
        for tag in ("skip-launch-constraints", "sandbox-grant", "disable-ios-cs", "native-pac-keys"):
            self.assertFalse(any(tag in s for s in patches))
        api = (BOARD / "exports.txt").read_text("utf8").splitlines()
        self.assertEqual(len(api), 46)
        self.assertEqual(api, sorted(set(api)))
        self.assertIn("jh_dynamic_validate", api)


class TestHostEvidence(unittest.TestCase):
    def setUp(self):
        self.record = dict(example=True, real_memory_bytes=None, prelinked=False,
                           bootable=False, target_executed=False, device_accessed=False,
                           device_verified=False, userspace_abi_verified=False,
                           os_profile="macos-27.3-26C62", board="jinghu",
                           triple="arm64e-apple-ios27.0", target_define="XNU_TARGET_OS_OSX",
                           xnu_source="12377.121.6", darwin="25.5.0", page_shift=14)

    def test_host_only(self):
        evidence.scope(self.record)
        for key in ("example", "prelinked", "bootable", "target_executed", "device_accessed",
                    "device_verified", "userspace_abi_verified"):
            for val in (not self.record[key], int(self.record[key]), None):
                with self.subTest(key=key, value=val), self.assertRaises(ValueError):
                    evidence.scope({**self.record, key: val})

    def test_reject_profile_substitution(self):
        for key, val in (("os_profile", "macos-27.3-26C5035r"), ("os_profile", "macos-27.3.1-26C91"),
                         ("xnu_source", "13432.61.2"), ("board", "violin"), ("darwin", "26.3.0"),
                         ("page_shift", 12), ("real_memory_bytes", 10 << 30),
                         ("triple", "arm64-apple-ios17.0"), ("target_define", "XNU_TARGET_OS_IOS")):
            with self.subTest(key=key, value=val), self.assertRaises(ValueError):
                evidence.scope({**self.record, key: val})

    def test_input_lock(self):
        source = pins.load_pins()
        self.assertEqual(source["xnu"][1], "ac9718fb1af618d5ce8678d0dc6e8a58f252216f")
        self.assertEqual(source["ref"][1], "8ba3bf8f31b0f699b73127fec9ac8d41fba67596")
        self.assertEqual(source["xring"][1], "42939304126d8d211d0a5f234c2f0ec7cd6487be")
        self.assertEqual(len(source), 18)
        self.assertFalse(any("corecrypto" in repo.lower() for repo, _ in source.values()))
        identities = evidence.identities(pins.LOCK.parent, BOARD)
        self.assertEqual(identities["boards/jinghu/host-26C62/patches/xnu/series"],
                         "28b8d4ee76c603657021ed32ae9cdc53626100f6a937faba45d2e2139b62e332")

    def test_pin_parser(self):
        lines = pins.LOCK.read_text("ascii").splitlines()
        with scratch() as root:
            file = Path(root) / "sources.lock"
            for bad in (lines[1:], lines + lines[:1], ["../" + lines[0]] + lines[1:],
                        [lines[0].split()[0] + " repo/name main"] + lines[1:],
                        [lines[0] + " extra"] + lines[1:]):
                file.write_text("\n".join(bad), "ascii")
                with self.assertRaises(ValueError):
                    pins.load_pins(file)

    def test_host_tool_never_accepts_target(self):
        with self.assertRaises(ValueError):
            elf_host.check_tool(["-s", "-", "mach.development.bcm2837.unstripped"])
        with self.assertRaises(ValueError):
            elf_host.check_tool(["-s", "-", "../config"])


class TestKernelRepeat(unittest.TestCase):
    def setUp(self):
        self.link = dict(kernel={"bytes": 16384, "sha256": "c" * 64}, prepared_tree="a" * 40,
                         compiler_sha256="d" * 64, link_map_sha256="e" * 64, libraries=evidence.LIBS)
        self.record = dict(result="identical-kernel", runs=2, device_verified=False,
                           target_executed=False, bootable=False, prelinked=False, byte_equal=True,
                           prepared_tree="a" * 40, kernel_bytes=16384, kernel_sha256=["c"*64]*2,
                           compiler_sha256=["b"*64, "d"*64], map_sha256=["e"*64]*2,
                           archives_compared=6, same_archives=True, same_map=True)

    def test_repeat_identity(self):
        self.assertTrue(compare.validate_receipt(self.link, self.record))
        for key, value in (("runs", 1), ("kernel_sha256", ["b"*64, "c"*64]),
                           ("map_sha256", ["a"*64, "e"*64]), ("same_archives", False),
                           ("kernel_bytes", 16385), ("device_verified", True), ("prelinked", True),
                           ("byte_equal", False), ("prepared_tree", "f" * 40)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare.validate_receipt(self.link, {**self.record, key: value})

    def test_same_file_cannot_prove_repeat(self):
        with scratch() as tmp:
            image = Path(tmp) / compare.IMAGE
            image.parent.mkdir(parents=True)
            image.write_bytes(b"synthetic")
            with self.assertRaisesRegex(ValueError, "two separate runs"):
                compare.compare(Path(tmp), Path(tmp))


if __name__ == "__main__":
    unittest.main()
