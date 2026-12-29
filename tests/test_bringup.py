"""Portable negative tests. No compiler, upstream code, network, or hardware required."""
import ctypes
import io
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

from tools.bringup import bundles, darwin, evidence, host, local_inputs, prelink, replay, restore, route
from tools.bringup import sources


def graph():
    data = {"bus": {"CFBundleIdentifier": "bus", "CFBundleVersion": "3.0.0",
                    "OSBundleCompatibleVersion": "1.4.1"},
            "kbd": {"CFBundleIdentifier": "kbd", "CFBundleVersion": "2.1",
                    "OSBundleLibraries": {"bus": "2.0"}}}
    return data


class BundleVersions(unittest.TestCase):
    def test_ordered_versions(self):
        ordered = ["0.3d0", "0.3a2", "0.3b9", "0.3fc2", "0.3f8", "0.3", "0.3.1d1", "1", "1.10"]
        values = list(map(bundles.number, ordered))
        self.assertEqual(values, sorted(set(values)))
        self.assertEqual(bundles.number("1.2.3"), 1000200039000)
        self.assertEqual(bundles.number("1.0fc1"), bundles.number("1f1"))

    def test_release_normalization(self):
        self.assertEqual(bundles.version("1"), bundles.version("1.0.0"))
        self.assertEqual(bundles.version("1.20b2"), (1, 20, 0, 5, 2))

    def test_reject_bad_versions(self):
        for raw in ("", "a", ".", "1.3.", "0.1fc0", "1.1f", "3.9a256", "2.3rc1", "1.0.2.3",
                    "1b-1", "1.1a1000", "10000", "1.2\0", "1.2 ", True, None, "１"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                bundles.version(raw)

    def test_closed_and_partial(self):
        data = graph()
        table = prelink.inventory(data.values())
        for scope, outside in (({"kbd", "bus"}, 0), ({"kbd"}, 1)):
            info, _ = bundles.declarations(data, table, scope)
            self.assertEqual(info["declarations"], 1)
            self.assertEqual(info["outside_selection"], outside)
            self.assertEqual(info["below_floor"] + info["above_version"], 0)

    def test_version_edges_inclusive(self):
        data = graph()
        for version, low, high in (("1.4", 1, 0), ("1.4.1", 0, 0), ("3", 0, 0), ("3.1", 0, 1)):
            data["kbd"]["OSBundleLibraries"]["bus"] = version
            row, _ = bundles.declarations(data, prelink.inventory(data.values()), set(data))
            self.assertEqual((row["below_floor"], row["above_version"]), (low, high))

    def test_invalid_floor_or_provider(self):
        for value in (None, "4.0"):
            data = graph()
            if value:
                data["bus"]["OSBundleCompatibleVersion"] = value
            else:
                del data["bus"]["OSBundleCompatibleVersion"]
            with self.assertRaises(ValueError):
                bundles.declarations(data, prelink.inventory(data.values()), set(data))

    def test_declaration_changed(self):
        data = graph()
        table = prelink.inventory(data.values())
        data["kbd"]["OSBundleLibraries"].clear()
        with self.assertRaises(ValueError):
            bundles.declarations(data, table, set(data))


class ArchiveTest(unittest.TestCase):
    def test_local_member_integrity(self):
        for method in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, "w", compression=method) as archive:
                archive.writestr("test", b"abcd")
            with zipfile.ZipFile(stream, "r") as archive:
                digest = restore.digest(b"abcd")
                self.assertEqual(local_inputs.member(archive, "test", (4, digest)), b"abcd")
                for pin in ((3, digest), (4, "0"*64)):
                    with self.assertRaises(ValueError):
                        local_inputs.member(archive, "test", pin)

    def test_encrypted_members_refused(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("name", b"abcd")
        with zipfile.ZipFile(buf, "r") as archive:
            archive.getinfo("name").flag_bits |= 1
            with self.assertRaises(ValueError):
                local_inputs.member(archive, "name", (4, restore.digest(b"abcd")))

    def test_short_archive_cannot_produce_an_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            (root/"tiny").write_bytes(b"abcd")
            with self.assertRaises(ValueError):
                local_inputs.from_zip(root/"tiny", root)
            self.assertEqual([p.name for p in root.iterdir()], ["tiny"])

    def test_decoder_rejects_unpinned_program(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            (root/"unknown").write_text("not a program")
            with self.assertRaises(ValueError):
                local_inputs.decode(root, root/"unknown", root)

    def test_repeated_build_cannot_be_same_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            path = root/host.IMAGE
            path.parent.mkdir(parents=True)
            path.write_bytes(b"not a kernel")
            with self.assertRaises(ValueError):
                host.repeated(root, root)


class FirmwareReferences(unittest.TestCase):
    def test_host_alignment_helper(self):
        body = "\n".join(f"static void WriteUnaligned{k}(UINT{k} *p, UINT{k} x) " +
                         "{ memcpy(p, &x, sizeof(x)); }" for k in (32, 64))
        result = darwin.batch_source("memory-window", body)
        self.assertEqual(result.count("void *p"), 2)
        self.assertEqual(result.count("memcpy"), 2)
        with self.assertRaises(ValueError):
            darwin.batch_source("loader-inputs", body)

    def test_non_shim_source(self):
        original = "void WriteUnaligned64(UINT64 *p, UINT64 v) { *p = v; }"
        self.assertEqual(darwin.batch_source("kernel-parser", original), original)

    def test_guid_layout(self):
        raw = "{ 0x12345678, 0x1234, 0xabcd, { 0x10, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77 } }"
        self.assertEqual(route.guid(raw), "12345678-1234-abcd-1011-223344556677")
        with self.assertRaises(ValueError):
            route.guid(raw.replace("0x10,", ""))

    def test_uefi_conditional(self):
        text = "!if $(ENABLE_MACOS) == 1\n enabled\n!else\n disabled\n!endif\n"
        self.assertEqual(route.enabled(text, True), ["enabled"])
        self.assertEqual(route.enabled(text, False), ["disabled"])
        for invalid in (text[:-7], text.replace("== 1", "== 2"), text.replace("enabled", "!if x")):
            with self.assertRaises(ValueError):
                route.enabled(invalid, True)

    def test_call_order_and_ambiguity(self):
        route.ordered("connect load start", ["load", "start"])
        with self.assertRaises(ValueError):
            route.ordered("start load", ["load", "start"])
        with self.assertRaises(ValueError):
            route.once(r"(load)", "load load")

    def test_field_names(self):
        self.assertEqual(len(darwin.FIELDS), 13)
        for loader, kernel, offset, width in darwin.FIELDS:
            self.assertIn(f"ARGS,{loader}) == {offset}", darwin.declarations(True))
            self.assertIn(f"args,{kernel}) == {offset}", darwin.declarations(False))
            self.assertGreater(width, 0)

    def test_descriptor_tail(self):
        for stride in (40, 48, 64, 128):
            data = replay.wire([(7, 0x1000, 0x4000, 8)], stride)
            self.assertEqual(len(data), stride)
            self.assertEqual(struct.unpack_from("<I4xQQQQ", data), (7, 4096, 0, 3, 8))
            self.assertEqual(data[40:], b"\xa5" * (stride-40))

    def test_page_alignment(self):
        for a in (0, 1, 4095, 16383, 16384, 2**32-1):
            self.assertLessEqual(replay.down(a), a)
            self.assertGreaterEqual(replay.up(a), a)
            self.assertEqual(replay.up(a) % 16384, 0)

    def test_independent_memory_reference(self):
        plan = replay.Plan()
        plan.load = 32 << 20
        plan.window = 64 << 20
        plan.dram_bytes = 128 << 20
        plan.display = replay.Gop(4 << 20, 4 << 20, 0, 0, 0, 0, 0)
        cut = plan.load + (1 << 20)
        allowed, covered, holes, lower, upper = replay.expected(
            [(0, 128 << 20)], plan, [(cut+1, cut+2)], [])
        self.assertEqual(holes, [(cut, cut+16384)])
        self.assertEqual(upper, 32 << 20)
        self.assertEqual(lower, [(0, 4 << 20), (8 << 20, 32 << 20)])
        self.assertTrue(covered and allowed)

    def test_abi_offsets(self):
        self.assertEqual(ctypes.sizeof(replay.Map), 32)
        self.assertEqual(ctypes.sizeof(replay.Image), 40)
        self.assertEqual(replay.Transfer.view.offset - replay.Transfer.args.offset, 1152)


class OfflineRecords(unittest.TestCase):
    def test_matrix_rejects_changed_capacity(self):
        for key, value in (("bank2_offered", 16384), ("synthetic", False),
                           ("real_memory_bytes", 0), ("trials", 0), ("maps", 0)):
            matrix = evidence.read("matrix")
            matrix["native"]["replay"][key] = value
            with self.assertRaises(ValueError):
                evidence.verify_matrix(matrix)

    def test_no_hidden_pac_claim(self):
        for key in ("kernel_executed", "apple_code_executed", "pac_on_o80_verified"):
            matrix = evidence.read("matrix")
            matrix["arm"][key] = True
            with self.assertRaises(ValueError):
                evidence.verify_matrix(matrix)

    def test_call_and_return_both_required(self):
        for k in ("blraa", "pacibsp", "retab", "pacia"):
            line = evidence.read("matrix")
            del line["arm"]["operations"][k]
            with self.assertRaises((ValueError, KeyError)):
                evidence.verify_matrix(line)

    def test_no_unknown_emulator_outcome(self):
        matrix = evidence.read("matrix")
        matrix["arm"]["cpu_a53_refused_before_call"] = 0
        with self.assertRaises(ValueError):
            evidence.verify_matrix(matrix)

    def test_low_and_main_must_sum(self):
        original = evidence.read("matrix")
        evidence.verify_matrix(original)
        original["native"]["replay"]["first"]["bank0"] += 16384
        with self.assertRaises(ValueError):
            evidence.verify_matrix(original)

    def test_dependency_audit(self):
        check = evidence.verify_dependencies
        pre = evidence.read("prelink")
        post = evidence.read("extended-prelink")
        version = evidence.read("bundles")
        check(pre, post, version)
        post["counts"]["upstream_profile"]["unresolved"] = 0
        with self.assertRaises(ValueError):
            check(pre, post, version)

    def test_component_status_cannot_be_promoted(self):
        for key in ("bootable", "complete_abi_verified", "device_verified", "system_prelinked"):
            data = evidence.read("bundles")
            data[key] = True
            with self.assertRaises(ValueError):
                evidence.verify_dependencies(evidence.read("prelink"), evidence.read("extended-prelink"), data)

    def test_external_dependencies_remain_disclosed(self):
        version = evidence.read("bundles")
        version["groups"]["upstream_profile"]["outside_selection"] = 0
        with self.assertRaises(ValueError):
            evidence.verify_dependencies(evidence.read("prelink"), evidence.read("extended-prelink"), version)

    def test_mac_restore_identity(self):
        result = evidence.read("restore")
        evidence.verify_restore(result)
        result["reference_model"] = "jinghu"
        with self.assertRaises(ValueError):
            evidence.verify_restore(result)

    def test_manifest_does_not_prove_signature(self):
        result = evidence.read("restore")
        result["signature_validation_performed"] = True
        with self.assertRaises(ValueError):
            evidence.verify_restore(result)

    def test_route_does_not_prove_hardware(self):
        for key in ("firmware_executed", "payload_volume_verified", "device_verified", "bootable"):
            r = evidence.read("route")
            evidence.verify_route(r)
            r[key] = True
            with self.assertRaises(ValueError):
                evidence.verify_route(r)

    def test_wrong_source_version(self):
        r = evidence.read("route")
        r["references"]["mu"] = route.PRIOR
        with self.assertRaises(ValueError):
            evidence.verify_route(r)

    def test_read_only_pins(self):
        self.assertEqual(len(sources.pins()["mu"]["files"]), 11)
        with self.assertRaises(ValueError):
            evidence.read("../restore")

    def test_wrong_kernel_input(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d).resolve()/"fake"
            p.write_bytes(b"wrong target")
            with self.assertRaises(ValueError):
                restore.read_file(p, sources.EXTENDED_IMAGE)
