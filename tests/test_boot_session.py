"""Detached record, ABI and memory coverage. Synthetic material only."""

from pathlib import Path
import copy, struct, tempfile, unittest
from tools import (
    boot_session as bs,
    boot_session_demo as d,
    boot_view as view,
    boot_tables as t,
    xnu_outside as xo,
)

G, M, parse = d.G, d.M, bs.r.parse_json


def put(a, i, fmt, x):
    raw = bytearray(a)
    struct.pack_into(fmt, raw, i, x)
    return bytes(raw)


class Session(unittest.TestCase):
    def setUp(self):
        self.raw, self.blobs, self.h, self.side, self.files, self.sign = d.bundle()
        self.spec = parse(self.side)

    def mutated(self, edit=None, files=None):
        spec = copy.deepcopy(self.spec)
        if edit:
            edit(spec)
        data = d.bind(self.raw, self.blobs, spec, files if files is not None else self.files)
        return bs.evaluate(*data, kind="synthetic")

    def blocked(self, row, why=None):
        self.assertEqual(row["status"], "blocked")
        self.assertFalse(row["device_verified"])
        self.assertFalse(row["bootable"])
        self.assertIsNone(row["actual_free_bytes"])
        self.assertIsNone(row["actual_device_bytes"])
        self.assertEqual(row["authorized_increment_bytes"], 0)
        self.assertNotIn("comparison", row)
        if why:
            self.assertIn(why, row["reasons"])

    def test_accounting_truth_labels(self):
        out = bs.demo()
        self.assertEqual(out["status"], "synthetic-only")
        self.assertEqual(len(out["cases"]), 8)
        for key, row in out["cases"].items():
            self.assertEqual(row["window"] - row["excluded"], row["actual"])
            self.assertEqual(row["partial_page_loss"], 12288 if key == "16384-partial" else 0)
            self.assertEqual(row["actual"] - row["whole_page_bytes"], row["partial_page_loss"])
            self.assertEqual(
                row["after_head_bytes"],
                row["whole_page_bytes"] - row["head"] + row["outside_eligible"],
            )
            self.assertEqual(row["record_managed_bytes"], 1088 * M)
            self.assertEqual(row["record_free_bytes"], 128 * M)
            x = row["outside_accounting"]
            self.assertEqual(x["adopted_bytes"], 64 * M)
            self.assertEqual(
                x["reported_increment_bytes"], 32 * M if key.endswith("-auto") else 64 * M
            )

    def test_auto_can_differ_from_config(self):
        good = bs.evaluate(*d.bundle(early=True, auto=True), kind="synthetic")["comparison"]
        self.assertGreater(good["automatic_bytes"], good["configured_bytes"])
        self.assertEqual(good["automatic_bytes"], good["window"])
        self.blocked(bs.evaluate(*d.bundle(early=False, auto=True), kind="synthetic"))

    def test_no_kind_promotion(self):
        for kind in ("capture", "unknown", None):
            self.blocked(
                bs.evaluate(
                    self.raw, self.blobs, self.h, self.side, self.files, self.sign, kind=kind
                )
            )

    def test_both_anchors_required(self):
        for key in (2, 5):
            args = [self.raw, self.blobs, self.h, self.side, self.files, self.sign]
            args[key] = "0" * 64
            self.blocked(bs.evaluate(*args, kind="synthetic"))

    def test_file_digest(self):
        for name in bs.NAMES:
            files = dict(self.files)
            files[name] = files[name][:-1]
            self.blocked(
                bs.evaluate(
                    self.raw, self.blobs, self.h, self.side, files, self.sign, kind="synthetic"
                ),
                "E_BOOT_DIGEST",
            )

    def test_cross_boot_and_unknown_fields(self):
        self.blocked(self.mutated(lambda s: s["identity"].update(capture_id="1" * 32)), "E_BOOT_ID")
        self.blocked(self.mutated(lambda s: s.update(notes="hidden data")), "E_BOOT_FIELDS")
        self.blocked(self.mutated(lambda s: s["layout"].update(model="other")), "E_LAYOUT")
        other = d.bundle(early=True, auto=True)
        self.blocked(
            bs.evaluate(self.raw, self.blobs, self.h, *other[3:], kind="synthetic"),
            "E_BOOT_BINDING",
        )

    def test_no_binary_abi_leak(self):
        k = bs.NAMES[0]
        a = self.files[k]
        private = a[:108] + b"never_echo" + a[118:]
        row = self.mutated(files={**self.files, k: private})
        self.blocked(row, "E_REDACTION_REQUIRED")
        self.assertNotIn("never_echo", str(row))
        for cut in (0, 96, 108, 1132, 1151, 1153):
            self.blocked(self.mutated(files={**self.files, k: (a + b"\0")[:cut]}))

    def test_boot_scalars_and_flags(self):
        k = bs.NAMES[0]
        a = self.files[k]
        for i, fmt, value in (
            (0, "<H", 1),
            (2, "<H", 256),
            (4, "<I", 1),
            (8, "<Q", bs.m.MAX),
            (16, "<Q", 32 * G),
            (24, "<Q", 0),
            (32, "<Q", 1),
            (88, "<Q", 1),
            (96, "<Q", 0),
            (104, "<I", 0xFFFFFFFF),
            (1132, "<I", 1),
            (1136, "<Q", 1),
            (1144, "<Q", 6 * G),
        ):
            with self.subTest(offset=i):
                self.blocked(self.mutated(files={**self.files, k: put(a, i, fmt, value)}))

    def test_all_video_words(self):
        key = bs.NAMES[0]
        for offset in range(40, 88, 8):
            self.blocked(
                self.mutated(files={**self.files, key: put(self.files[key], offset, "<Q", 0)}),
                "E_VIDEO",
            )
        for k, x in (
            ("format", 0),
            ("width", 0),
            ("height", 3200),
            ("pixels_per_line", 100),
            ("size", 4),
            ("base", 32 * G),
        ):
            self.blocked(self.mutated(lambda s: s["layout"]["gop"].update({k: x})))

    def test_excluded_length_and_graph(self):
        k = bs.NAMES[1]
        d = self.files[k]
        for edit in (
            d + b"\0",
            d[:-1],
            bytes(4097),
            d[::-1],
            d.replace(b"dram-size", b"dram-base"),
            d.replace(b"chosen\0", b"chosenX"),
            put(d, 0, ">I", 1),
            put(d, 40, "<I", 0xFFFFFFFF),
        ):
            self.blocked(self.mutated(files={**self.files, k: edit}))

    def test_tuple_slots_and_padding(self):
        r = d.pairs([(M, 2 * M)], slots=2)
        self.assertEqual(view.rows(r, 0, 4 * M, 4096), [(M, 2 * M)])
        for bad in (
            b"",
            r[:-1],
            r[16:] + r[:16],
            r[:16] * 2,
            put(r, 0, "<Q", 1),
            put(r, 8, "<Q", bs.m.MAX),
            bytes(1040),
        ):
            with self.assertRaises(ValueError):
                view.rows(bad, 0, 4 * M, 4096)

    def test_equal_total_moved_hole(self):
        k = bs.NAMES[1]
        cfg, floor, holes, external = view.parse_projection(self.files[k])
        x = struct.unpack_from("<Q", holes)[0]
        moved = d.projection(cfg, floor, put(holes, 0, "<Q", x - 16384), external)
        self.blocked(self.mutated(files={**self.files, k: moved}), "E_RETAINED_CONFLICT")

    def test_dram_from_chosen(self):
        k = bs.NAMES[1]
        args = view.parse_projection(self.files[k])
        for base, size in ((1, 12 * G), (0, 4 * G), (0, bs.m.MAX), (G, 12 * G)):
            new = d.projection(*args, dram_base=base, dram_bytes=size)
            self.blocked(self.mutated(files={**self.files, k: new}), "E_DRAM_VIEW")
        self.blocked(
            self.mutated(lambda s: s["xnu_outside"].update(dram_bytes=16 * G)), "E_DRAM_VIEW"
        )

    def test_xnu_counter_independence(self):
        for key, val in (
            ("adopted_pages", 0),
            ("refused_pages", 0),
            ("enabled", False),
            ("report_limit_mib", 1),
            ("reported_increment_bytes", 65 * M),
            ("enabled", 1),
            ("dram_bytes", 0),
            ("source", "android"),
        ):
            self.blocked(self.mutated(lambda s: s["xnu_outside"].update({key: val})))
        low = parse(self.blobs["xnu.json"])["ranges"][0]["start"]
        self.blocked(
            self.mutated(lambda s: s["xnu_outside"].update(kept=[dict(start=low, size=1)]))
        )

    def test_blocked_directory_never_echoes_paths(self):
        (bs.mu.ROOT / "build").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=bs.mu.ROOT / "build") as tmp:
            p = Path(tmp)
            result = bs.capture(p, self.h, self.sign)
            self.blocked(result)
            self.assertNotIn(tmp, str(result))
            content = {
                "record.json": self.raw,
                "boot-view.json": self.side,
                **self.blobs,
                **self.files,
            }
            for name, val in content.items():
                (p / name).write_bytes(val)
            self.blocked(bs.capture(p, self.h, self.sign))
            self.assertEqual({k.name: k.read_bytes() for k in p.iterdir()}, content)

    def test_protocol_field_types(self):
        for field in bs.expected_fields[:-1]:
            self.blocked(self.mutated(lambda s: s["layout"].update({field: True})))
        for mode in (False, "auto", "fallback"):
            self.blocked(self.mutated(lambda s: s.update(selection=mode)))


class RangeTests(unittest.TestCase):
    def test_rounding_hole_alignment(self):
        aligned = bs.m.align(bs.m.subtract([(0, M)], [(4096, 8192)]), 16384)
        self.assertEqual(aligned, [(16384, M)])
        with self.assertRaises(ValueError):
            view.rows(d.pairs([(1, 4097)]), 0, M, 4096)

    def test_tie_and_smallest_gap(self):
        wire = [(a * M, b * M, 7, 8, "") for a, b in ((0, 1), (2, 3), (4, 5), (6, 8))]
        self.assertEqual(t.exclusions(wire, 0, 8 * M, 2), [(M, 2 * M), (3 * M, 6 * M)])
        self.assertEqual(t.exclusions(wire, 0, 8 * M, 1), [(M, 6 * M)])
        self.assertEqual(t.outside(wire, 9 * M, M, 2), [(2 * M, 3 * M), (6 * M, 8 * M)])

    def test_disallowed_overflow(self):
        for cap in (0, -1, 65, True, "1"):
            for fn in (t.outside, t.exclusions):
                with self.assertRaises(ValueError):
                    fn([], 0, 8 * M, cap)

    def test_no_boot_services(self):
        rows = [(M, 4 * M, 3, 8, ""), (4 * M, 8 * M, 4, 8, ""), (8 * M, 12 * M, 2, 8, "")]
        self.assertEqual(t.exclusions(rows, 0, 12 * M, 64), [(0, 8 * M)])
        self.assertEqual(t.outside(rows, 12 * M, 8 * M, 64), [])

    def test_account_without_adoption(self):
        doc = dict(
            source="xnu-outside-accounting",
            enabled=False,
            kept=[],
            dram_base=0,
            dram_bytes=12 * G,
            adopted_pages=0,
            refused_pages=0,
            reported_increment_bytes=0,
            report_limit_mib=None,
        )
        counts, runs = xo.account(4096, 4 * G, [(M, 2 * M), (32 * G, 33 * G)], [], doc)
        self.assertEqual(
            (counts["ignored_bytes"], counts["held_or_disabled_bytes"], runs), (G, M, [])
        )
        self.assertEqual(counts["eligible_bytes"], 0)
