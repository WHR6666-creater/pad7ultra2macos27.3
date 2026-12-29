"""Wire-format, ownership and cross-source checks for the O80 host importer."""
from hashlib import sha256
import json
from pathlib import Path
import random
import shutil
import struct
import subprocess
import unittest

from fixtures.fdt.make_fixture import (
    BANK_PATH, DYNAMIC_PATH, FAR, FB_PATH, HIGH, LOW, PAGE, build_dtb, descriptor,
    inputs, seal, u32, u64,
)
from tools.jinghu_fdt import (
    SnapshotError, efi_ranges, outside, parse_dtb, to_snapshot, unique_object,
)

ROOT = Path(__file__).resolve().parents[1]


class FdtImport(unittest.TestCase):
    def setUp(self):
        self.tree, self.rsv, self.efi, self.meta = inputs()

    def snapshot(self):
        return to_snapshot(*seal(self.tree, self.rsv, self.efi, self.meta))

    def rejected(self, code=None):
        with self.assertRaisesRegex(SnapshotError, code or r'\w+'):
            self.snapshot()

    def test_reproducible_detached_inputs(self):
        sample = ROOT / 'fixtures/fdt/synthetic.json'
        dtb, efi, m = seal(*inputs())
        self.assertEqual(json.loads(sample.read_bytes()), m)
        self.assertEqual(m['dtb']['sha256'], sha256(dtb).hexdigest())
        self.assertEqual(m['efi']['sha256'], sha256(efi).hexdigest())

    def test_tree_roundtrip_independent_encoder(self):
        nodes, reservations = parse_dtb(build_dtb(self.tree, self.rsv))
        self.assertEqual(self.tree, {p: n.props for p, n in nodes.items()})
        self.assertEqual(reservations, self.rsv_as_ranges())

    def rsv_as_ranges(self):
        return [(a, a+n) for a, n in self.rsv]

    def test_64bit_multireg_and_explicit_bank_labels(self):
        snap = self.snapshot()
        self.assertEqual(snap['kind'], 'synthetic')
        self.assertEqual([r['start'] for r in snap['ram']], [LOW, HIGH, FAR])
        self.assertEqual([r['bank'] for r in snap['ram']], ['Bank0', 'Bank1', 'Bank2'])
        self.assertEqual(len(snap['windows']), 4)
        self.assertTrue(all(r['owner'] == 'conventional' for r in snap['windows']))

    def test_expected_holes_and_alignment_pressure(self):
        rows = self.snapshot()['exclude']
        pairs = {r['reason']: (r['start'], r['end']) for r in rows}
        self.assertEqual(pairs['memreserve'], self.rsv_as_ranges()[0])
        self.assertEqual(pairs['initrd'], (HIGH+PAGE, HIGH+3*PAGE))
        self.assertEqual(pairs['framebuffer'], (LOW+8*PAGE, LOW+10*PAGE))
        self.assertEqual(pairs['firmware'], (HIGH+10*PAGE, HIGH+11*PAGE))
        self.assertEqual(pairs['unknown-physical-reg'], (LOW+10*PAGE, LOW+11*PAGE))
        self.assertIn('TEE+no-map+reserved-memory', pairs)
        self.assertIn('CMA+DMA+linux,cma-default+reserved-memory+reusable', pairs)
        self.assertIn('dynamic+DMA+reserved-memory+reusable', pairs)
        self.assertTrue(all(r['source'] for r in rows))

    def test_one_cell_root_and_one_cell_reserved_parent(self):
        for path in ('/', '/reserved-memory', '/chosen'):
            self.tree[path].update({'#address-cells': u32(1), '#size-cells': u32(1)})
        for path in (FB_PATH, '/reserved-memory/tee-memory@2003000',
                     '/reserved-memory/cma@2004000', '/unknown@200a000'):
            self.tree[path]['reg'] = u32(*struct.unpack('>QQ', self.tree[path]['reg']))
        self.tree[BANK_PATH]['reg'] = u32(LOW, 256*PAGE)
        self.tree[DYNAMIC_PATH].update({
            'size': u32(2*PAGE), 'alignment': u32(2*PAGE), 'alloc-ranges': u32(LOW, 16*PAGE)})
        self.tree['/chosen']['linux,initrd-start'] = u32(LOW+20*PAGE)
        self.tree['/chosen']['linux,initrd-end'] = u32(LOW+22*PAGE)
        self.tree['/bus@0']['ranges'] = u32(0, LOW+14*PAGE, 8*PAGE)
        self.meta['bank_by_reg'][BANK_PATH] = ['Bank0']
        self.assertEqual(self.snapshot()['ram'][0]['end'], LOW+256*PAGE)

    def test_nested_bus_translation(self):
        self.tree['/bus@0/node'] = {
            '#address-cells': u32(1), '#size-cells': u32(1),
            'ranges': u32(0x800, PAGE, PAGE)}
        self.tree['/bus@0/node/test@840'] = {'reg': u32(0x840, 0x50)}
        rows = self.snapshot()['exclude']
        x = next(r for r in rows if r['source'].endswith('test@840'))
        self.assertEqual((x['start'], x['end']), (HIGH+11*PAGE+0x40, HIGH+11*PAGE+0x90))

    def test_translation_must_be_total_and_unique(self):
        old = self.tree['/bus@0'].pop('ranges')
        self.rejected('missing_ranges')
        for data in (old*2, old[:-1], old[:-4] + u32(PAGE-1),
                     u32(PAGE) + old[4:], u32(0) + u64(2**64-4) + u32(512)):
            self.tree['/bus@0']['ranges'] = data
            self.rejected()

    def test_non_physical_bus_identifiers_are_not_pa(self):
        self.tree['/i2c'] = {'#address-cells': u32(1), '#size-cells': u32(0)}
        before = self.snapshot()
        self.tree['/i2c/device@61'] = {'reg': u32(0x61)}
        after = self.snapshot()
        for snap in (before, after):
            # The extra node legitimately changes the length of the live DTB.
            snap['exclude'] = [r for r in snap['exclude'] if r['reason'] != 'live-dtb']
        self.assertEqual(before, after)

    def test_chosen_limit_and_per_node_limit_both_apply(self):
        self.tree['/chosen']['linux,usable-memory-range'] = u64(LOW+12*PAGE, 8*PAGE, HIGH, PAGE)
        self.tree[BANK_PATH]['linux,usable-memory'] = u64(LOW, 15*PAGE)
        denied = [r for r in self.snapshot()['exclude'] if r['reason'] == 'outside-usable-memory']
        self.assertIn((LOW, LOW+12*PAGE), [(r['start'], r['end']) for r in denied])
        self.assertTrue(any(r['start'] == LOW+15*PAGE for r in denied))
        self.assertTrue(any(r['start'] == HIGH+PAGE for r in denied))

    def test_random_usable_range_against_byte_oracle(self):
        rand = random.Random(20261227)
        for _ in range(500):
            ranges = sorted(tuple(sorted(rand.sample(range(65), 2))) for _ in range(rand.randrange(8)))
            subset = set(range(5, 55))
            for a, b in ranges:
                subset.difference_update(range(a, b))
            self.assertEqual(subset, {v for a, b in outside((5, 55), ranges) for v in range(a, b)})

    def test_active_dynamic_requires_same_capture_size_alignment_and_limits(self):
        row = self.meta['dynamic'].pop(DYNAMIC_PATH)
        self.rejected('dynamic_reservation')
        for key, value, code in (('size', PAGE, 'dynamic_size'),
                                 ('capture_id', 'different', 'mixed_dynamic_sources'),
                                 ('firmware', 'different', 'mixed_dynamic_sources'),
                                 ('start', LOW+PAGE, 'dynamic_alignment'),
                                 ('start', LOW+16*PAGE, 'dynamic_window'),
                                 ('start', 2**64-1, 'dynamic_extent')):
            self.meta['dynamic'][DYNAMIC_PATH] = {**row, key: value}
            self.rejected(code)
        self.meta['dynamic'][DYNAMIC_PATH] = row
        self.tree[DYNAMIC_PATH]['alignment'] = u64(3*PAGE)
        self.rejected('dynamic_alignment')

    def test_disabled_dynamic_only_if_unreferenced(self):
        self.meta['dynamic'].clear()
        self.tree[DYNAMIC_PATH]['status'] = b'disabled\0'
        self.rejected('dynamic_reservation')
        del self.tree['/client']
        self.assertFalse(any('dynamic+' in x['reason'] for x in self.snapshot()['exclude']))

    def test_dynamic_conflict_and_stale_proof(self):
        extra = '/reserved-memory/other'
        self.meta['dynamic'][extra] = self.meta['dynamic'][DYNAMIC_PATH].copy()
        self.rejected('stale_dynamic_records')
        self.tree[extra] = dict(self.tree[DYNAMIC_PATH], phandle=u32(45))
        self.rejected('dynamic_overlap')

    def test_dynamic_cannot_overlap_immutable_or_live_reservations(self):
        row = self.meta['dynamic'][DYNAMIC_PATH]
        for page in (0, 2, 4, 8, 10):
            row['start'] = LOW + page*PAGE
            self.rejected('dynamic_fixed_conflict')
        row['start'] = LOW + 6*PAGE
        self.rsv.append((row['start'], row['size']))
        self.assertEqual(self.snapshot()['windows'][0]['attributes'], 8)

    def test_no_implicit_clearing_of_input_blockers(self):
        self.meta['unresolved'] = ['unknown allocation']
        self.rejected('unresolved_metadata')
        del self.meta['unresolved']
        self.meta['expected_firmware'] = 'mismatch'
        self.rejected('firmware_mismatch')

    def test_unresolved_region_ref_and_duplicate_handle(self):
        self.tree['/client'] = {'memory-region': u32(48)}
        self.rejected('unresolved_memory_region')
        self.tree['/client'] = {'phandle': u32(42)}
        self.rejected('bad_phandle')

    def test_unrecognized_bank_cannot_become_a_grant(self):
        self.meta['bank_by_reg'][BANK_PATH][1] = 'unknown'
        snap = self.snapshot()
        self.assertEqual(len(snap['ram']), 2)
        self.assertTrue(any(x['reason'] == 'unknown-or-disabled-memory' and
                            x['start'] == HIGH for x in snap['exclude']))
        self.meta['bank_by_reg'][BANK_PATH] = ['Bank0']
        self.rejected('bank_labels')
        del self.meta['bank_by_reg']
        self.rejected('ownership_metadata')

    def test_reservation_contradiction_and_unresolved_fb(self):
        self.tree[DYNAMIC_PATH]['no-map'] = b''
        self.rejected('incompatible_reservation_flags')
        del self.tree[DYNAMIC_PATH]['no-map']
        self.tree[FB_PATH]['stride'] = u32(257)
        self.rejected('framebuffer_overflow')
        del self.tree[FB_PATH]['reg']
        self.rejected('unresolved_memory_owner')

    def test_mixed_device_firmware_build_not_accepted(self):
        for key, value in (('board', 'O81A'), ('device', 'violin'), ('build', '26C5035r'),
                           ('build', '26C91'), ('page_size', 8192), ('installed_bytes', 16 << 30)):
            old = self.meta[key]
            self.meta[key] = value
            self.rejected()
            self.meta[key] = old
        self.meta['efi']['firmware'] = 'FW-OTHER'
        self.rejected('mixed_sources')

    def test_source_tamper_and_json_ambiguity(self):
        d, e, m = seal(*inputs())
        for dtb, efi in ((d[:-1], e), (d, e[:-1])):
            with self.assertRaisesRegex(SnapshotError, 'digest_mismatch'):
                to_snapshot(dtb, efi, m)
        with self.assertRaisesRegex(SnapshotError, 'duplicate_metadata_key'):
            json.loads('{"x":1,"x":2}', object_pairs_hook=unique_object)

    def test_synthetic_cannot_be_promoted_by_editing_kind(self):
        for row in (self.meta, self.meta['dtb'], self.meta['efi']):
            row['kind'] = 'capture'
        self.rejected('kind_mismatch')

    def test_conflicting_dtb_identity(self):
        self.tree['/']['compatible'] += b'xiaomi,violin\0'
        self.rejected('dt_board_conflict')
        self.tree['/']['compatible'] = b'xiaomi,somethingelse\0'
        self.rejected('dt_board_mismatch')

    def test_incomplete_dtb_or_unapplied_overlay(self):
        for path in ('/reserved-memory', '/chosen'):
            item = self.tree.pop(path)
            self.rejected('incomplete_tree')
            self.tree[path] = item
        self.tree['/__fixups__'] = {}
        self.rejected('bad_node_or_unapplied_overlay')

    def test_invalid_cell_lengths_and_overflow(self):
        for reg in (u64(LOW, 0), u64(2**64-1, 1), u64(LOW), b''):
            self.tree[BANK_PATH]['reg'] = reg
            self.rejected()
        self.tree['/']['#address-cells'] = u32(3)
        self.rejected('unsupported_bus_cells')

    def test_incomplete_chosen_and_bad_initrd(self):
        original = self.tree['/chosen'].copy()
        for key, data in (('linux,uefi-mmap-size', u32(1)), ('linux,uefi-mmap-desc-ver', u32(2)),
                          ('linux,uefi-system-table', u64(LOW+PAGE)),
                          ('linux,initrd-start', u64(FAR)), ('linux,initrd-end', u32(0)),
                          ('initrd-end', u64(HIGH))):
            self.tree['/chosen'] = {**original, key: data}
            self.rejected()
        self.tree['/chosen'] = original
        del self.tree['/chosen']['linux,initrd-end']
        self.rejected('bad_cells')

    def test_descriptor_order_is_irrelevant(self):
        good = self.snapshot()
        self.efi.reverse()
        self.assertEqual(good, self.snapshot())
        self.meta['efi']['byteorder'] = 'big'
        self.assertEqual(good, self.snapshot())

    def test_efi_conflicts_block(self):
        self.efi[2] = (7, LOW+PAGE, 64)
        self.rejected('efi_conflict')

    @unittest.skipUnless(shutil.which('dtc'), 'optional dtc unavailable')
    def test_compare_with_dtc_if_installed(self):
        # No execution of downloaded scripts. DTC only sees synthetic data.
        blob = build_dtb(self.tree, self.rsv)
        proc = subprocess.run(['dtc', '-I', 'dtb', '-O', 'dtb', '-V', '17', '-'],
                              input=blob, capture_output=True, check=True, timeout=10)
        nodes, rsv = parse_dtb(proc.stdout)
        self.assertEqual({k: n.props for k, n in nodes.items()}, self.tree)
        self.assertEqual(rsv, self.rsv_as_ranges())


class WireBounds(unittest.TestCase):
    def setUp(self):
        self.dtb, self.efi, self.meta = seal(*inputs())

    def test_exhaustive_truncation(self):
        for i in range(len(self.dtb)):
            with self.assertRaises(SnapshotError):
                parse_dtb(self.dtb[:i])

    def test_metadata_efi_maps_must_match_chosen(self):
        m = self.meta['efi']
        m['descriptor_size'] = 40
        with self.assertRaises(SnapshotError):
            to_snapshot(self.dtb, self.efi, self.meta)

    def test_deliberate_structure_corruption(self):
        _, _, structure, names, rsv, *_ = struct.unpack_from('>10I', self.dtb)
        for offset, value in (
            (0, u32(0xedfe0dd0)), (8, u32(structure+2)), (12, u32(structure+4)),
            (16, u32(rsv+4)), (20, u32(16)), (32, u32(len(self.dtb))), (36, u32(len(self.dtb))),
            (rsv, u64(2**64-1, 2)), (rsv+16, u64(9, 1)), (structure, u32(2)),
            (structure+8, u32(0x777)), (structure+12, u32(0xffffffff)),
            (structure+16, u32(len(self.dtb)-names)), (names-4, u32(4))):
            with self.subTest(offset=offset), self.assertRaises(SnapshotError):
                parse_dtb(self.dtb[:offset] + value + self.dtb[offset+len(value):])

    def test_seeded_decode_faults_are_controlled(self):
        rand = random.Random(80512)
        accepted = rejected = 0
        for _ in range(600):
            blob = bytearray(self.dtb)
            i = rand.randrange(len(blob))
            blob[i] ^= 1 << rand.randrange(8)
            self.meta['dtb']['sha256'] = sha256(blob).hexdigest()
            try:
                snap = to_snapshot(bytes(blob), self.efi, self.meta)
            except SnapshotError:
                rejected += 1
            else:
                self.assertEqual(snap['kind'], 'synthetic')
                self.assertTrue(all(row['start'] < row['end'] < 2**64
                                    for group in ('ram', 'windows', 'exclude')
                                    for row in snap[group]))
                accepted += 1
        # Padding and non-policy properties can change without invalidating a tree.
        self.assertGreater(rejected, 0)
        self.assertGreater(accepted, 0)

    def test_restricted_efi_attributes_and_types(self):
        decode = lambda b: list(efi_ranges(b, self.meta['efi']))[0][-1]
        for attrs in (0, 4, 8 | (1 << 63), 0x20008, 0x1008, 0x2008,
                      0x4008, 0x8008, 0x40008, 0x80008, 0x100008):
            self.assertNotEqual(decode(descriptor(7, HIGH, 1, attrs)), 'conventional')
        for typ in [*range(7), *range(8, 16), 0xff00]:
            self.assertNotEqual(decode(descriptor(typ, HIGH, 2)), 'conventional')
        self.assertEqual(decode(descriptor(7, HIGH, 1, 8)), 'conventional')

    def test_efi_native_stride_and_duplicate_record(self):
        desc = descriptor(7, LOW, 4, stride=40)
        m = {**self.meta['efi'], 'descriptor_size': 40}
        self.assertEqual(list(efi_ranges(desc + desc, m)),
                         [(LOW, LOW+4*PAGE, 7, 8, 'conventional')])

    def test_bad_efi_descriptor_extents_and_stride(self):
        for blob in (b'', self.efi[:-1], descriptor(7, LOW+1, 2),
                     descriptor(7, LOW, 0), descriptor(7, 2**64-PAGE, 1),
                     descriptor(7, LOW, 2**64-1)):
            with self.assertRaises(SnapshotError):
                list(efi_ranges(blob, self.meta['efi']))
        for key, value in (('descriptor_version', 2), ('descriptor_size', 39),
                           ('descriptor_size', 8), ('descriptor_size', 5000),
                           ('byteorder', 'guess')):
            with self.assertRaises(SnapshotError):
                list(efi_ranges(self.efi, {**self.meta['efi'], key: value}))

    def test_efi_capture_refuses_swapped_endian(self):
        for group in (self.meta, self.meta['efi'], self.meta['dtb']):
            group['kind'] = 'capture'
        self.meta['efi']['byteorder'] = 'big'
        with self.assertRaisesRegex(SnapshotError, 'target_efi_byteorder'):
            to_snapshot(self.dtb, self.efi, self.meta)


class EndToEnd(unittest.TestCase):
    def test_candidate_pages_manual_counts(self):
        from tools.jinghu_memory import audit
        report = audit(to_snapshot(*seal(*inputs())))
        self.assertEqual(report['status'], 'evaluated')
        self.assertFalse(report['device_verified'])
        self.assertIsNone(report['xnu_owned_bytes'])
        self.assertIsNone(report['runtime_free_bytes'])
        # Low pages 0..11 are excluded. High pages 1, 2, 10, 24..27 are
        # excluded. At 16 KiB these affect groups 0, 2 and 6 respectively.
        for k, high_count in [('4096', 512-7), ('16384', 512-12)]:
            by = report['pages'][k]['banks']
            self.assertEqual(by['Bank0']['bytes'], 244*PAGE)
            self.assertEqual(by['Bank1']['bytes'], high_count*PAGE)
            self.assertEqual(by['Bank2']['bytes'], 0)

    def test_cli_corrupt_input_overwrites_prior_report(self):
        import contextlib
        import io
        import tempfile
        from tools.jinghu_fdt import main
        with tempfile.TemporaryDirectory(dir=ROOT/'reports') as name:
            folder = Path(name)
            d, e, m = seal(*inputs())
            (folder/'tree.dtb').write_bytes(d)
            (folder/'map.bin').write_bytes(e)
            (folder/'meta.json').write_text(json.dumps(m), encoding='utf-8')
            args = ['--dtb', str(folder/'tree.dtb'), '--efi', str(folder/'map.bin'),
                    '--meta', str(folder/'meta.json'), '--out', str(folder)]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(args), 0)
                prior = (folder/'summary.json').read_bytes()
                self.assertEqual(main(args), 0)
                self.assertEqual((folder/'summary.json').read_bytes(), prior)
                (folder/'tree.dtb').write_bytes(d[:-1])
                self.assertEqual(main(args), 2)
            for fn in ('snapshot.json', 'summary.json'):
                doc = json.loads((folder/fn).read_bytes())
                self.assertEqual(doc['status'], 'blocked')
                self.assertEqual(doc['reasons'], ['digest_mismatch'])
                self.assertNotIn('pages', doc)
            self.assertNotIn('evaluated', (folder/'summary.md').read_text('utf-8'))
