"""Independent consistency tests using complete, synthetic O80 snapshots.

All modified observations below are re-bound to the same fixture identity.
Tests target cross-record agreement, not stale digest checks or device I/O.
"""

import struct
import unittest

from tools import boot_session as boot
from tools import boot_session_demo as samples

mu, m, records = boot.mu, boot.m, boot.r
M, G = mu.M, mu.G


def read_rows(table):
    return [(a, a + n) for a, n in struct.iter_unpack("<QQ", table) if n]


def table(rows, capacity):
    return b"".join(struct.pack("<QQ", a, b - a) for a, b in rows) + bytes(
        (capacity - len(rows)) * 16
    )


def descriptor_bytes(rows):
    return b"".join(
        mu.descriptor(typ, a, (b - a) // 4096, attr) for a, b, typ, attr, _ in sorted(rows)
    )


class Round:
    def __init__(self, page, early=False, auto=False):
        raw, self.blobs, _, side, self.files, _ = samples.bundle(page=page, early=early, auto=auto)
        self.id = records.parse_json(raw)["identity"]
        self.side = records.parse_json(side)
        self.meta = self.read("snapshot.json")
        self.layout = self.side["layout"]
        self.maps = {key: boot.efi(self.files[key], self.meta["efi"]) for key in boot.NAMES[2:]}
        self.maps["efi.bin"] = boot.efi(self.blobs["efi.bin"], self.meta["efi"])

    def read(self, alias):
        return records.parse_json(self.blobs[alias])

    def args_field(self, offset, value):
        raw = bytearray(self.files[boot.NAMES[0]])
        struct.pack_into("<Q", raw, offset, value)
        self.files[boot.NAMES[0]] = bytes(raw)

    def projection(self):
        return boot.bv.parse_projection(self.files[boot.NAMES[1]])

    def replace_projection(self, config, floor, excluded, outside):
        self.files[boot.NAMES[1]] = samples.projection(config, floor, excluded, outside)

    def evaluate(self):
        # Refresh all outer hashes after an intentional semantic disagreement.
        for name in boot.NAMES[2:]:
            self.files[name] = descriptor_bytes(self.maps[name])
        self.blobs["efi.bin"] = descriptor_bytes(self.maps["efi.bin"])
        trace, xnu, free = (self.read(k) for k in ("trace.json", "xnu.json", "free.json"))
        self.meta["efi"]["sha256"] = trace["final_efi"]["efi_sha256"] = records.digest(
            self.blobs["efi.bin"]
        )
        self.blobs["snapshot.json"] = samples.text(self.meta)
        trace["snapshot_sha256"] = records.digest(self.blobs["snapshot.json"])
        self.blobs["trace.json"] = samples.text(trace)
        hashes = {n: records.digest(self.blobs[n]) for n in boot.inp.BASE}
        xnu["handoff_sha256"] = boot.inp.chain(self.id, hashes)
        self.blobs["xnu.json"] = samples.text(xnu)
        free["xnu_sha256"] = hashes["xnu.json"] = records.digest(self.blobs["xnu.json"])
        self.blobs["free.json"] = samples.text(free)
        hashes["free.json"] = records.digest(self.blobs["free.json"])
        raw = samples.text(dict(schema=boot.inp.VERSION, identity=self.id, files=hashes))
        return boot.evaluate(
            *samples.bind(raw, self.blobs, self.side, self.files), kind="synthetic"
        )


class BootCrossAudit(unittest.TestCase):
    def denied(self, sample):
        report = sample.evaluate()
        self.assertEqual(report["status"], "blocked", report)
        self.assertNotIn("comparison", report)
        self.assertNotIn("E_BOOT_DIGEST", report["reasons"])
        self.assertFalse(report["device_verified"])

    def test_rebound_control_and_accounting(self):
        for page in m.PAGES:
            for early, auto in ((True, True), (True, False), (False, False)):
                with self.subTest(page=page, early=early, auto=auto):
                    report = Round(page, early, auto).evaluate()
                    self.assertEqual(report["status"], "synthetic-only", report)
                    row = report["comparison"]
                    self.assertEqual(row["window"], row["actual"] + row["excluded"])
                    self.assertEqual(row["outside"], row["outside_eligible"] + row["outside_above"])
                    self.assertEqual(
                        row["actual"] + row["outside_eligible"] - row["head"],
                        row["after_head_bytes"],
                    )
                    if not auto:
                        self.assertGreater(row["outside_above"], 0)
                    self.assertLessEqual(row["record_free_bytes"], row["record_managed_bytes"])
                    self.assertLessEqual(row["record_managed_bytes"], row["after_head_bytes"])
                    self.assertEqual(report["bank2_claimed_bytes"], 0)
                    self.assertFalse(report["bootable"])

    def test_efi_head_is_loader_code_not_loader_data(self):
        # Pinned DarwinBoot.c AllocateSpan requests EfiLoaderCode (type 1).
        fixture = Round(16384)
        head = fixture.layout["kernel_pa"]
        rows = fixture.maps["efi.bin"]
        self.assertEqual([t for a, b, t, _, _ in rows if a <= head < b], [1])
        rows[:] = [
            (a, b, 2 if a <= head < b else t, attr, reason) for a, b, t, attr, reason in rows
        ]
        self.denied(fixture)

    def test_untrusted_head_attributes_in_either_map(self):
        for key in (*boot.NAMES[2:], "efi.bin"):
            for attr in (1, 8 | 0x1000):
                with self.subTest(record=key, attr=attr):
                    fixture = Round(16384)
                    head = fixture.layout["kernel_pa"]
                    rows = fixture.maps[key]
                    rows[:] = [
                        (a, b, t, attr if a <= head < b else orig, nm) for a, b, t, orig, nm in rows
                    ]
                    self.denied(fixture)

    def test_bank2_not_an_auto_sizing_input(self):
        for key in boot.NAMES[2:]:
            for auto in (True, False):
                with self.subTest(record=key, automatic=auto):
                    fixture = Round(16384, True, auto)
                    fixture.maps[key].append((*mu.policy()["banks"][2], 7, 8, "conventional"))
                    self.denied(fixture)

    def test_main_selector_may_not_lose_preallocation_low_records(self):
        fixture = Round(16384)
        before = fixture.maps[boot.NAMES[2]]
        before[:] = [row for row in before if not (row[2] == 7 and row[0] < 4 * G)]
        self.denied(fixture)

    def test_gop_must_be_covered_not_merely_uncontested(self):
        fixture = Round(16384)
        for rows in fixture.maps.values():
            rows[:] = [row for row in rows if row[2] != 0]
        self.denied(fixture)

    def test_efi_reserved_is_not_a_display_owner(self):
        fixture = Round(16384)
        gop = fixture.layout["gop"]
        old = gop["base"]
        source = records.parse_json(
            records.read_bytes(mu.ROOT / "reports/memory/source-delta.json")
        )
        display = next(x for x in source["descriptor_table"] if x["name"] == "Display Reserved")
        base = next(
            x["start"]
            for x in source["nodes"]
            if not x["disabled"]
            and "start" in x
            and display["end"] <= x["start"] < 3 * G
            and x["end"] - x["start"] >= gop["size"]
        )
        gop["base"] = base
        fixture.args_field(40, base)
        for row in fixture.meta["live"]:
            if row["owner"] == "display":
                row["start"] = base
        for rows in fixture.maps.values():
            rows[:] = [
                (base, base + b - a, t, attr, k) if a == old and t == 0 else (a, b, t, attr, k)
                for a, b, t, attr, k in rows
            ]
        self.denied(fixture)

    def test_outside_trimming_valid_alignment_is_not_enough(self):
        for page in m.PAGES:
            fixture = Round(page)
            cfg, floor, excluded, outside = fixture.projection()
            rows = read_rows(outside)
            index = next(i for i, (a, b) in enumerate(rows) if b < 4 * G and b - a >= 2 * M)
            a, b = rows[index]
            rows[index] = a, b - 65536
            fixture.replace_projection(cfg, floor, excluded, table(rows, len(outside) // 16))
            self.denied(fixture)

    def test_outside_omission_non_xnu_region(self):
        for page in m.PAGES:
            fixture = Round(page)
            cfg, floor, excluded, outside = fixture.projection()
            rows = read_rows(outside)
            xnu = [m.interval(r) for r in fixture.read("xnu.json")["ranges"]]
            rows.remove(next(r for r in rows if r[1] <= 3 * G and not m.intersect([r], xnu)))
            fixture.replace_projection(cfg, floor, excluded, table(rows, len(outside) // 16))
            self.denied(fixture)

    def test_extra_exclusion_with_compensated_actual_total(self):
        for page in m.PAGES:
            fixture = Round(page)
            cfg, floor, excluded, outside = fixture.projection()
            position = fixture.layout["kernel_pa"] + 2 * G
            rows = sorted([*read_rows(excluded), (position, position + page)])
            fixture.replace_projection(cfg, floor, table(rows, len(excluded) // 16), outside)
            actual = struct.unpack_from("<Q", fixture.files[boot.NAMES[0]], 1144)[0]
            fixture.args_field(1144, actual - page)
            self.denied(fixture)

    def test_each_projection_table_limit_for_both_pages(self):
        for page in m.PAGES:
            for enlarge_excluded in (True, False):
                fixture = Round(page)
                cfg, floor, excluded, outside = fixture.projection()
                if enlarge_excluded:
                    excluded = table(read_rows(excluded), 65)
                else:
                    outside = table(read_rows(outside), 65)
                fixture.replace_projection(cfg, floor, excluded, outside)
                self.denied(fixture)

    def test_recomputed_outside_must_match_declared_capacity(self):
        for page in m.PAGES:
            fixture = Round(page)
            cfg, floor, holes, external = fixture.projection()
            self.assertEqual(fixture.layout["outside_slots"], len(external) // 16)
            # Independent expected four largest runs. There are no ties at
            # the retention boundary in the late-config control.
            by_size = sorted(read_rows(external), key=lambda r: r[1] - r[0], reverse=True)
            self.assertGreater(len(by_size), 4)
            self.assertGreater(by_size[3][1] - by_size[3][0], by_size[4][1] - by_size[4][0])
            compact = sorted(by_size[:4])
            fixture.replace_projection(cfg, floor, holes, table(compact, 4))
            self.denied(fixture)
            fixture.layout["outside_slots"] = 4
            self.assertEqual(fixture.evaluate()["reasons"], ["E_LOW_COUNT"])
            # The same 64 MiB are managed, but there are fewer refused pages
            # when small runs are absent from the loader's four-slot table.
            low = sum(b - a for a, b in compact if b <= fixture.layout["kernel_pa"])
            fixture.side["xnu_outside"]["refused_pages"] = (low - 64 * M) // page
            result = fixture.evaluate()
            self.assertEqual(result["status"], "synthetic-only", result)
            row = result["comparison"]
            self.assertEqual(row["outside"], m.total(compact))
            self.assertEqual(row["outside_eligible"], 1358364672)
            self.assertEqual(row["outside_above"] + row["outside_eligible"], row["outside"])

    def test_recomputed_exclusion_merge_requires_original_slot_count(self):
        for page in m.PAGES:
            fixture = Round(page)
            cfg, floor, excluded, outside = fixture.projection()
            self.assertEqual(fixture.layout["excluded_slots"], len(excluded) // 16)
            holes = read_rows(excluded)
            self.assertEqual(len(holes), 1)
            # Add a second *real* hole consistently to the three EFI snapshots.
            # A one-slot loader must merge across the gap and reduce Actual.
            first = fixture.layout["kernel_pa"] + 2 * G
            last = first + 65536
            self.assertLess(last, holes[0][0])
            for rows in fixture.maps.values():
                original = next(row for row in rows if row[0] < first < last < row[1])
                a, b, typ, attr, label = original
                self.assertEqual(typ, 7)
                rows.remove(original)
                rows.extend(
                    [
                        (a, first, typ, attr, label),
                        (first, last, 0, 8, "reserved"),
                        (last, b, typ, attr, label),
                    ]
                )
            merged = [(first, holes[0][1])]
            fixture.args_field(1144, cfg - m.total(merged))
            fixture.replace_projection(cfg, floor, table(merged, 1), outside)
            self.denied(fixture)
            fixture.layout["excluded_slots"] = 1
            result = fixture.evaluate()
            self.assertEqual(result["status"], "synthetic-only", result)
            row = result["comparison"]
            self.assertEqual(row["actual"], cfg - m.total(merged))
            self.assertEqual(row["excluded"], m.total(merged))

    def test_layout_only_cannot_redeclare_slots(self):
        for key in ("excluded_slots", "outside_slots"):
            for claimed in (0, 4, 65, True):
                with self.subTest(field=key, value=claimed):
                    fixture = Round(16384)
                    fixture.layout[key] = claimed
                    self.denied(fixture)

    def test_physical_capacity_and_goal_deltas_independent_of_projection(self):
        p = mu.policy()
        self.assertEqual(sum(b - a for a, b in p["banks"]), 12 * G)
        self.assertEqual(sum(b - a for a, b in p["banks"][:2]), 11 * G)
        self.assertFalse(m.intersect([p["banks"][2]], p["ceiling"]))
        for page in m.PAGES:
            # Four low pieces are already included. Main raw 8 GiB less
            # 192 MiB front matter and at least the 8 KiB end guard.
            low = m.total(m.align(m.intersect(p["ceiling"], [p["banks"][0]]), page))
            self.assertEqual(low, 1605828608)
            upper = low + 8 * G - 192 * M - max(8192, page)
            self.assertEqual(m.total(m.align(p["ceiling"], page)), upper)
            self.assertEqual(10 * G - upper, 742989824 if page == 4096 else 742998016)
            self.assertEqual(11 * G - upper, G + (10 * G - upper))


if __name__ == "__main__":
    unittest.main()
