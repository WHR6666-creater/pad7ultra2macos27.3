"""Read detached DTB and EFI memory-map bytes. Never reads physical memory.

The conversion is deliberately separate from the candidate-page policy.  All
addresses passed to the latter are physical, unsigned, half-open byte ranges.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
import re
import struct

U64 = (1 << 64) - 1
MAX_BLOB = 16 << 20
MAX_RANGES = 8192
MAX_NODES = 32768
MAGIC = 0xD00DFEED


class SnapshotError(ValueError):
    """A short stable code, without private data from the source blobs."""


def check(ok, code):
    if not ok:
        raise SnapshotError(code)


def num(value, name):
    if isinstance(value, str) and re.fullmatch(r'0[xX][a-fA-F0-9]{1,16}', value):
        return int(value, 16)
    check(type(value) is int and 0 <= value <= U64, name)
    return value


def extent(start, size, code="bad_extent"):
    check(0 <= start < U64 and 0 < size <= U64 - start, code)
    return start, start + size


def be(data, cells=None):
    check(isinstance(data, bytes) and len(data) in (4, 8) and
          (cells is None or len(data) == 4 * cells), 'bad_cells')
    return int.from_bytes(data, 'big')


def strings(data):
    check(data and data[-1] == 0 and b'\0\0' not in data and data[0] != 0,
          'invalid_dt_string')
    return data[:-1].split(b'\0')


@dataclass
class Node:
    path: str
    parent: Node | None
    props: dict[str, bytes] = field(default_factory=dict)
    has_children: bool = False

    @property
    def name(self):
        return self.path.rsplit('/', 1)[-1].split('@', 1)[0]

    def cells(self, key):
        # O80 profile requires unambiguous widths on relevant buses. The
        # chosen node describes root physical addresses unless it says more.
        if key not in self.props and self.path == '/chosen':
            return self.parent.cells(key)
        n = be(self.props.get(key), 1)
        check(n in (1, 2), 'unsupported_bus_cells')
        return n

    def widths(self):
        return self.cells('#address-cells'), self.cells('#size-cells')

    def tuples(self, data):
        ac, sc = self.widths()
        for base, length in unpack_cells(data, ac, sc):
            lo, hi = extent(base, length, 'invalid_reg')
            check(hi <= (1 << (32 * ac)), 'reg_crosses_bus_limit')
            yield self.physical(lo, hi)

    def physical(self, lo, hi):
        bus = self
        while bus.parent is not None:
            ranges = bus.props.get('ranges', b'' if bus.path == '/chosen' else None)
            check(ranges is not None, 'missing_ranges')
            pac = bus.parent.cells('#address-cells')
            if ranges:
                ac, sc = bus.widths()
                matches = []
                for child, parent, size in unpack_cells(ranges, ac, pac, sc):
                    _, top = extent(child, size, 'bad_child_window')
                    _, parent_top = extent(parent, size, 'bad_parent_window')
                    check(top <= 1 << (32 * ac) and parent_top <= 1 << (32 * pac),
                          'window_crosses_bus_limit')
                    if child < hi and lo < top:
                        check(child <= lo and hi <= top, 'partial_translation')
                        matches.append(parent - child)
                check(len(matches) == 1, 'unresolved_translation')
                lo, hi = lo + matches[0], hi + matches[0]
            check(hi <= 1 << (32 * pac), 'translated_out_of_bounds')
            bus = bus.parent
        return lo, hi


def unpack_cells(data, *widths):
    step = 4 * sum(widths)
    check(data and len(data) % step == 0 and len(data) // step <= MAX_RANGES,
          'invalid_cell_array')
    spec = '>' + ''.join('I' if width == 1 else 'Q' for width in widths)
    yield from struct.iter_unpack(spec, data)


def parse_dtb(blob: bytes):
    """Parse a flattened, big-endian FDT v17, including its reserve map."""
    check(isinstance(blob, bytes) and 40 <= len(blob) <= MAX_BLOB, 'dt_size')
    magic, total, off, names, rsv, ver, compat, _, nlen, slen = struct.unpack_from('>10I', blob)
    check(magic == MAGIC and ver == 17 and 0 < compat <= 17, 'dt_version_or_endian')
    check(total == len(blob) and 40 <= rsv < off < names <= total and
          not (rsv % 8 or off % 4 or slen % 4) and
          off + slen <= names and names + nlen <= total, 'dt_layout')
    reserved = []
    while True:
        check(rsv + 16 <= off, 'unterminated_memreserve')
        start, size = struct.unpack_from('>QQ', blob, rsv)
        rsv += 16
        if (start, size) == (0, 0):
            break
        reserved.append(extent(start, size, 'bad_memreserve'))
        check(len(reserved) <= MAX_RANGES, 'too_many_memreserves')
    names_end, end = names + nlen, off + slen
    nodes, stack = {}, []
    while off < end:
        tok = struct.unpack_from('>I', blob, off)[0]
        off += 4
        if tok == 1:  # BEGIN_NODE
            z = blob.find(b'\0', off, min(end, off + 256))
            check(z >= off, 'unterminated_node')
            name = blob[off:z]
            off = (z + 4) & ~3
            parent = stack[-1] if stack else None
            if parent is None:
                check(not nodes and not name, 'invalid_root')
                path = '/'
            else:
                check(re.fullmatch(rb'[A-Za-z0-9,._+-]+(?:@[A-Za-z0-9,._+-]+)?', name)
                      and name not in (b'.', b'..', b'__fixups__', b'__local_fixups__',
                                       b'__overlay__'), 'bad_node_or_unapplied_overlay')
                parent.has_children = True
                path = parent.path.rstrip('/') + '/' + name.decode('ascii')
            check(path not in nodes, 'duplicate_node')
            check(len(path) <= 1024 and len(stack) < 64 and len(nodes) < MAX_NODES,
                  'tree_too_large')
            nodes[path] = node = Node(path, parent)
            stack.append(node)
        elif tok == 2:  # END_NODE
            check(stack, 'unexpected_end_node')
            stack.pop()
        elif tok == 3:  # PROP
            check(stack and not stack[-1].has_children and off + 8 <= end,
                  'invalid_property')
            length, nameoff = struct.unpack_from('>II', blob, off)
            off += 8
            start = names + nameoff
            z = blob.find(b'\0', start, min(start + 256, names_end))
            check(z > start and off + length <= end and
                  re.fullmatch(rb'[A-Za-z0-9,._+?#-]+', blob[start:z]), 'invalid_property')
            name = blob[start:z].decode('ascii')
            check(name not in stack[-1].props, 'duplicate_property')
            stack[-1].props[name] = blob[off:off + length]
            off = (off + length + 3) & ~3
        elif tok == 4:  # NOP
            continue
        elif tok == 9:  # END
            check(nodes and not stack and off == end, 'invalid_dt_end')
            return nodes, reserved
        else:
            raise SnapshotError('unknown_dt_token')
    raise SnapshotError('missing_dt_end')


EFI_NAMES = (
    'reserved', 'loader-code', 'loader-data', 'boot-code', 'boot-data',
    'runtime-code', 'runtime-data', 'conventional', 'unusable', 'acpi-reclaim',
    'acpi-nvs', 'mmio', 'mmio-port', 'pal', 'persistent', 'unaccepted',
)


def efi_ranges(blob: bytes, meta: dict):
    """Decode a complete array of EFI_MEMORY_DESCRIPTOR v1 (no count prefix)."""
    check(isinstance(blob, bytes) and isinstance(meta, dict), 'efi_input')
    stride = num(meta.get('descriptor_size'), 'efi_stride')
    order = meta.get('byteorder')
    check(order in ('little', 'big') and num(meta.get('descriptor_version'),
          'efi_version') == 1, 'efi_format')
    check(40 <= stride <= 4096 and stride % 8 == 0 and
          0 < len(blob) <= MAX_BLOB and len(blob) % stride == 0 and
          len(blob) // stride <= MAX_RANGES, 'efi_layout')
    unpack = struct.Struct(('<' if order == 'little' else '>') + 'I4xQQQQ')
    rows = set()
    for offset in range(0, len(blob), stride):
        typ, start, virtual, pages, attr = unpack.unpack_from(blob, offset)
        check(not ((start | virtual) & 4095), 'efi_alignment')
        lo, hi = extent(start, pages * 4096, 'efi_range')
        rows.add((lo, hi, typ, virtual, attr))
    last = 0
    for lo, hi, typ, _, attr in sorted(rows):
        check(lo >= last, 'efi_conflict')
        last = hi
        reason = EFI_NAMES[typ] if typ < len(EFI_NAMES) else 'unknown'
        if attr & (1 << 63):
            reason += '+runtime'
        elif typ == 7:
            # Require write-back capability. Unknown/protected attributes,
            # NV, special-purpose memory and CPU-crypto need separate proof.
            if attr & ~0x1001f or not attr & 8:
                reason = 'restricted-or-unknown-attributes'
        yield lo, hi, typ, attr, reason


def validate_inputs(dtb, efi, m, *, expected_gib=12):
    check(isinstance(m, dict) and type(m.get('schema_version')) is int and
          m['schema_version'] == 1, 'metadata_version')
    check(not m.get('unresolved') and not m.get('blocked'), 'unresolved_metadata')
    check(m.get('expected_firmware', m.get('firmware')) == m.get('firmware'),
          'firmware_mismatch')
    check(m.get('kind') in ('synthetic', 'capture') and m.get('board') == 'O80'
          and m.get('device') == 'jinghu' and m.get('build') == '26C62', 'wrong_target')
    check(type(m.get('page_size')) is int and m['page_size'] in (4096, 16384) and
          type(m.get('installed_bytes')) is int and type(expected_gib) is int and
          expected_gib in (12, 16) and m['installed_bytes'] == expected_gib << 30 and
          (expected_gib == 12 or (type(m.get('storage_sku_gb')) is int and
                                  m['storage_sku_gb'] == 1024)),
          'wrong_page_or_sku')
    for key in ('firmware', 'capture_id', 'source', 'compatible'):
        check(isinstance(m.get(key), str) and
              re.fullmatch(r'[a-zA-Z0-9_.+,-]{1,120}', m[key]), 'bad_identity')
    check(m['firmware'].casefold() not in ('unknown', 'null', 'none') and
          m['capture_id'].casefold() not in ('unknown', 'null', 'none'), 'missing_identity')
    for key, blob in (('dtb', dtb), ('efi', efi)):
        doc = m.get(key)
        check(isinstance(doc, dict) and all(doc.get(k) == m[k] for k in
              ('device', 'board', 'firmware', 'capture_id', 'kind')), 'mixed_sources')
        check(isinstance(blob, bytes) and 0 < len(blob) <= MAX_BLOB and
              doc.get('sha256') == sha256(blob).hexdigest(), 'digest_mismatch')
        extent(num(doc.get('start'), 'missing_blob_address'), len(blob))
    check(m['kind'] == 'synthetic' or m['efi'].get('byteorder') == 'little',
          'target_efi_byteorder')
    check(isinstance(m.get('bank_by_reg'), dict) and isinstance(m.get('live'), list),
          'ownership_metadata')
    check(len(m['live']) <= MAX_RANGES, 'too_many_live_ranges')


def unique_object(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs), 'duplicate_metadata_key')
    return obj


def check_identity(nodes, meta):
    root = nodes['/']
    root.widths()
    names = strings(root.props.get('compatible'))
    expected = meta['compatible'].encode('ascii')
    check(names[0] == expected and re.search(rb'(^|[.,_-])(jinghu|o80)($|[.,_-])',
          expected.lower()), 'dt_board_mismatch')
    check(not any(re.search(rb'(^|[.,_-])(violin|o81a|erhai|dijun)($|[.,_-])',
                            n.lower()) for n in names), 'dt_board_conflict')
    artificial = 'jinghu,synthetic' in root.props or any(
        n.startswith(b'synthetic,') for n in names)
    check(artificial == (meta['kind'] == 'synthetic'), 'kind_mismatch')
    if not artificial:
        check(expected == b'XiaoMi,Franklin1-o80-pad' and
              root.props.get('model') == b'XiaoMi Franklin1 O80 PAD\0', 'unverified_o80_identity')
    check('/chosen' in nodes and '/reserved-memory' in nodes, 'incomplete_tree')
    reserved = nodes['/reserved-memory']
    reserved.widths()
    check('ranges' in reserved.props, 'missing_reserved_ranges')
    for node in nodes.values():
        if node.name in ('reserved-memory', 'chosen'):
            check(node.path == '/' + node.name, 'ambiguous_special_node')


def outside(r, allowed):
    """Yield the parts of one interval excluded by a usable-memory limit."""
    cursor, end = r
    for lo, hi in sorted(allowed):
        if cursor >= end:
            break
        if lo > cursor:
            yield cursor, min(lo, end)
        cursor = max(cursor, hi)
    if cursor < end:
        yield cursor, end


def chosen_ranges(nodes, efi_rows, efi_size, meta, deny):
    chosen = nodes['/chosen'].props
    root = nodes['/']
    ac, _ = root.widths()
    if 'linux,initrd-start' in chosen or 'linux,initrd-end' in chosen:
        lo = be(chosen.get('linux,initrd-start'), ac)
        hi = be(chosen.get('linux,initrd-end'), ac)
        deny(*extent(lo, hi - lo, 'initrd_range'), 'initrd', 'dt:/chosen')
    for prop in ('linux,elfcorehdr', 'linux,crashkernel'):
        if prop in chosen:
            for lo, hi in root.tuples(chosen[prop]):
                deny(lo, hi, prop, 'dt:/chosen')
    # Never dereference UEFI pointers. If recorded, the DT and detached
    # descriptor array must describe the identical map, down to its stride.
    values = {
        'linux,uefi-mmap-start': (2, num(meta['efi']['start'], 'efi_address')),
        'linux,uefi-mmap-size': (1, efi_size),
        'linux,uefi-mmap-desc-size': (1, num(meta['efi']['descriptor_size'], 'efi_stride')),
        'linux,uefi-mmap-desc-ver': (1, 1),
    }
    if chosen.keys() & values.keys():
        for key, (width, val) in values.items():
            check(be(chosen.get(key), width) == val, 'chosen_efi_mismatch')
    if 'linux,uefi-system-table' in chosen:
        addr = be(chosen['linux,uefi-system-table'], 2)
        check(any(lo <= addr < hi and typ != 7 for lo, hi, typ, _, _ in efi_rows),
              'system_table_ownership')
    for key in chosen:
        if ('initrd' in key and key not in ('linux,initrd-start', 'linux,initrd-end')
                or 'usable-memory' in key and key != 'linux,usable-memory-range'
                or 'uefi-mmap' in key and key not in values):
            raise SnapshotError('unresolved_chosen_memory')
    if 'linux,usable-memory-range' in chosen:
        return list(root.tuples(chosen['linux,usable-memory-range']))
    return None


def memory_regions(nodes):
    """All references must point to regions that will be excluded."""
    handles, users = {}, set()
    for p, n in nodes.items():
        vals = {be(n.props[k], 1) for k in ('phandle', 'linux,phandle') if k in n.props}
        if vals:
            check(len(vals) == 1, 'conflicting_phandle')
            handle = vals.pop()
            check(0 < handle < 0xffffffff and handle not in handles, 'bad_phandle')
            handles[handle] = p
        if 'memory-region' in n.props:
            users.update(v for v, in unpack_cells(n.props['memory-region'], 1))
    for ref in users:
        check(handles.get(ref, '').startswith('/reserved-memory/'), 'unresolved_memory_region')
    return {handles[ref] for ref in users}


def is_memory(n):
    val = n.props.get('device_type')
    if n.name == 'memory':
        check(val in (None, b'memory\0'), 'conflicting_memory_type')
    return n.name == 'memory' or val == b'memory\0'


def owner_flags(n):
    labels = set()
    p = n.props
    markers = n.name.encode('ascii').lower() + b',' + p.get('compatible', b'').lower()
    for key in ('no-map', 'reusable', 'linux,cma-default', 'linux,dma-default'):
        if key in p:
            check(not p[key], 'bad_reservation_flag')
            labels.add(key)
    check(not {'no-map', 'reusable'} <= labels, 'incompatible_reservation_flags')
    if n.path.startswith('/reserved-memory/'):
        labels.add('reserved-memory')
    for k, v in ((b'cma', 'CMA'), (b'dma-pool', 'DMA'), (b'ramoops', 'ramoops'),
                 (b'optee', 'TEE'), (b'tee-memory', 'TEE'), (b'secure-memory', 'TEE'),
                 (b'framebuffer', 'framebuffer'), (b'firmware', 'firmware')):
        if k in markers:
            labels.add(v)
    if n.path.startswith('/firmware/'):
        labels.add('firmware')
    return labels


def allocation(n, meta, record):
    """A request is never an address. Require a matching final allocation."""
    check(isinstance(record, dict), 'dynamic_reservation')
    check(all(record.get(k) == meta[k] for k in ('capture_id', 'firmware', 'source')),
          'mixed_dynamic_sources')
    width = n.parent.cells('#size-cells')
    length = be(n.props.get('size'), width)
    check(length == num(record.get('size'), 'dynamic_size'), 'dynamic_size')
    lo, hi = extent(num(record.get('start'), 'dynamic_address'), length, 'dynamic_extent')
    if 'alignment' in n.props:
        align = be(n.props['alignment'], width)
        check(align > 0 and align & (align - 1) == 0 and lo % align == 0,
              'dynamic_alignment')
    if 'alloc-ranges' in n.props:
        limits = list(n.parent.tuples(n.props['alloc-ranges']))
        check(any(a <= lo and hi <= b for a, b in limits), 'dynamic_window')
    return lo, hi


def to_snapshot(dtb: bytes, efi: bytes, meta: dict, *, expected_gib=12) -> dict:
    """Produce the strict memory-audit v1 input, or fail without partial data."""
    validate_inputs(dtb, efi, meta, expected_gib=expected_gib)
    nodes, rsv = parse_dtb(dtb)
    check_identity(nodes, meta)
    referenced = memory_regions(nodes)
    dynamic = meta.get('dynamic', {})
    check(isinstance(dynamic, dict) and len(dynamic) <= MAX_RANGES, 'dynamic_metadata')
    resolved = {}
    efi_rows = list(efi_ranges(efi, meta['efi']))
    ram, windows, exclude = [], [], []

    def deny(lo, hi, reason, source):
        check(len(exclude) < MAX_RANGES, 'too_many_exclusions')
        exclude.append(dict(start=lo, end=hi, source=source, reason=reason))

    for lo, hi, typ, attr, reason in efi_rows:
        src = f'efi:{typ}:0x{attr:x}'
        if reason == 'conventional':
            windows.append(dict(start=lo, end=hi, owner='conventional', attributes=attr, source=src))
        else:
            deny(lo, hi, 'efi:' + reason, src)
    check(windows, 'no_efi_windows')
    if meta['kind'] == 'capture':
        # The locked O1FdtDxe copies the DT to EfiBootServicesData before
        # publishing its configuration-table address. Match that exact stage.
        start = num(meta['dtb']['start'], 'blob_address')
        check(len(dtb) <= 2 << 20 and start % 4096 == 0 and
              any(lo <= start and start + len(dtb) <= hi and typ == 4
                  for lo, hi, typ, _, _ in efi_rows), 'uefi_fdt_copy_unproven')
    for lo, hi in rsv:
        deny(lo, hi, 'memreserve', 'dt:reserve-map')
    loaded = []
    for key, blob in (('dtb', dtb), ('efi', efi)):
        r = extent(num(meta[key]['start'], 'blob_address'), len(blob))
        check(not any(r[0] < b and a < r[1] for a, b in loaded), 'overlapping_input_blobs')
        loaded.append(r)
        deny(*r, 'live-' + key, 'metadata:' + key)
    for item in meta['live']:
        check(isinstance(item, dict) and item.get('owner') in (
            'loader', 'kernel', 'firmware', 'tee', 'dma', 'display', 'unknown',
            'runtime', 'acpi', 'initrd'), 'bad_live_owner')
        deny(*extent(num(item.get('start'), 'live_start'), num(item.get('size'), 'live_size')),
             item['owner'], 'metadata:live')
    usable = chosen_ranges(nodes, efi_rows, len(efi), meta, deny)
    matched = set()
    for path, n in sorted(nodes.items()):
        if path in ('/', '/chosen', '/reserved-memory'):
            check('reg' not in n.props, 'unexpected_special_reg')
            continue
        p = n.props
        source = 'dt:' + path
        flags = owner_flags(n)
        if is_memory(n):
            check(not flags and 'reg' in p, 'invalid_memory_node')
            ancestor = n.parent
            while ancestor:
                check(ancestor.props.get('status', b'okay\0') in (b'ok\0', b'okay\0'),
                      'inactive_memory_parent')
                ancestor = ancestor.parent
            records = list(n.parent.tuples(p['reg']))
            banks = meta['bank_by_reg'].get(path)
            check(isinstance(banks, list) and len(banks) == len(records), 'bank_labels')
            matched.add(path)
            local = list(n.parent.tuples(p['linux,usable-memory'])) if (
                'linux,usable-memory' in p) else None
            for (lo, hi), bank in zip(records, banks):
                check(bank in ('Bank0', 'Bank1', 'Bank2', 'unknown'), 'unknown_bank_label')
                if bank == 'unknown' or p.get('status', b'okay\0') not in (b'ok\0', b'okay\0'):
                    deny(lo, hi, 'unknown-or-disabled-memory', source)
                    continue
                check(len(ram) < MAX_RANGES, 'too_many_ram_ranges')
                ram.append(dict(start=lo, end=hi, bank=bank, source=source))
                for limit, origin in ((usable, 'dt:/chosen'), (local, source)):
                    if limit is not None:
                        for a, b in outside((lo, hi), limit):
                            deny(a, b, 'outside-usable-memory', origin)
            continue
        if 'reg' not in p:
            if 'reserved-memory' in flags or 'alloc-ranges' in p or ('size' in p and flags):
                if p.get('status') == b'disabled\0' and path not in referenced:
                    continue
                lo, hi = allocation(n, meta, dynamic.get(path))
                check(not any(lo < b and a < hi for a, b in resolved.values()),
                      'dynamic_overlap')
                resolved[path] = lo, hi
                deny(lo, hi, 'dynamic+' + '+'.join(sorted(flags)), source)
                continue
            if flags - {'TEE', 'firmware'}:
                check('memory-region' in p, 'unresolved_memory_owner')
            continue
        # A zero-size-cell bus (CPU IDs, I2C addresses, etc.) is not a
        # physical-memory bus. Never use a bus address as an implicit PA.
        if not flags and n.parent.props.get('#size-cells') == b'\0' * 4:
            count = n.parent.cells('#address-cells')
            check(p['reg'] and len(p['reg']) % (4 * count) == 0, 'malformed_bus_identifier')
            continue
        regs = list(n.parent.tuples(p['reg']))
        if 'framebuffer' in flags and ('stride' in p or 'height' in p):
            need = be(p.get('stride'), 1) * be(p.get('height'), 1)
            check(need > 0 and need <= regs[0][1] - regs[0][0], 'framebuffer_overflow')
        for lo, hi in regs:
            deny(lo, hi, '+'.join(sorted(flags)) or 'unknown-physical-reg', source)
    check(matched == set(meta['bank_by_reg']), 'stale_bank_labels')
    check(ram, 'no_known_ram')
    check(set(resolved) == set(dynamic), 'stale_dynamic_records')
    for lo, hi in resolved.values():
        check(any(row['start'] <= lo and hi <= row['end'] for row in ram),
              'dynamic_outside_declared_ram')
        for row in exclude:
            if row['source'].startswith('efi:') or row['reason'].startswith('dynamic+'):
                continue
            if row['reason'] == 'outside-usable-memory':  # an OS limit, not an owner
                continue
            if row['reason'] == 'memreserve' and (row['start'], row['end']) == (lo, hi):
                continue
            check(not (row['start'] < hi and lo < row['end']), 'dynamic_fixed_conflict')
    keys = ('schema_version', 'kind', 'board', 'device', 'firmware', 'build',
            'source', 'page_size', 'installed_bytes')
    result = {k: meta[k] for k in keys}
    result['capture_id'] = meta['capture_id']
    for name in ('mu_commit', 'expected_firmware'):
        if name in meta:
            result[name] = meta[name]
    key = lambda x: (x['start'], x['end'], x['source'], x.get('reason', ''), x.get('bank', ''))
    result.update(ram=sorted(ram, key=key), windows=sorted(windows, key=key),
                  exclude=sorted(exclude, key=key))
    return result


def read_capped(path: Path):
    with path.open('rb') as stream:
        data = stream.read(MAX_BLOB + 1)
    check(len(data) <= MAX_BLOB, 'file_limit')
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description='离线解析 O80 DTB 和脱敏 EFI 描述符副本')
    for param in ('meta', 'dtb', 'efi', 'out'):
        parser.add_argument('--' + param, type=Path, required=True)
    args = parser.parse_args(argv)
    if __package__:
        from .jinghu_memory import audit, blocked, write_report
    else:
        from jinghu_memory import audit, blocked, write_report
    try:
        m = json.loads(read_capped(args.meta).decode('utf-8-sig'), object_pairs_hook=unique_object)
        snapshot = to_snapshot(read_capped(args.dtb), read_capped(args.efi), m)
        result = audit(snapshot)
        result['diagnostics'] = {
            'dtb_sha256': m['dtb']['sha256'], 'efi_sha256': m['efi']['sha256'],
            'efi_stride': m['efi']['descriptor_size'], 'efi_byteorder': m['efi']['byteorder'],
            'dynamic_allocations': len(m.get('dynamic', {})),
        }
        if result['status'] == 'blocked':
            snapshot = result
    except (ValueError, OSError, RecursionError) as exc:
        reason = str(exc) if (isinstance(exc, SnapshotError) or
                              re.fullmatch(r'E_\w+', str(exc))) else 'input_or_policy_error'
        snapshot = result = blocked(reason)
    args.out.mkdir(parents=True, exist_ok=True)
    normalized = args.out / 'snapshot.json'
    tmp = normalized.with_suffix('.tmp')
    tmp.write_text(json.dumps(snapshot, sort_keys=True, ensure_ascii=False, indent=2) + '\n',
                   encoding='utf-8', newline='\n')
    tmp.replace(normalized)
    write_report(result, args.out)
    print('FDT/EFI:', result['status'])
    return 0 if result['status'] == 'evaluated' else 2


if __name__ == '__main__':
    raise SystemExit(main())
