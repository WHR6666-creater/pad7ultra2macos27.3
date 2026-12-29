"""Generate only miniature, non-bootable, synthetic input data using Python 3."""
from hashlib import sha256
import json
from pathlib import Path
import struct

PAGE = 4096
LOW, HIGH, FAR = 0x02000000, 0x160000000, 0x881000000
BANK_PATH = '/memory@2000000'
DYNAMIC_PATH = '/reserved-memory/graphics'
FB_PATH = f'/chosen/framebuffer@{LOW + 8 * PAGE:x}'
BOOT = 4
GRANT = 7


def u32(*values):
    return struct.pack('>' + len(values) * 'I', *values)


def u64(*values):
    return struct.pack('>' + len(values) * 'Q', *values)


def pad(data):
    return data + b'\0' * (-len(data) % 4)


def build_dtb(props, reservations):
    """Emit the simple v17 subset used in these fixtures."""
    names = bytearray()
    offsets = {}
    for entries in props.values():
        for key in entries:
            if key not in offsets:
                offsets[key] = len(names)
                names.extend(key.encode('ascii') + b'\0')

    def emit(path):
        buf = bytearray(u32(1)) + pad(path.split('/')[-1].encode('ascii') + b'\0')
        for k, data in props[path].items():
            buf.extend(u32(3, len(data), offsets[k]) + pad(data))
        for child in props:
            if child != '/' and (child.rsplit('/', 1)[0] or '/') == path:
                buf.extend(emit(child))
        return buf + u32(2)

    rsv = b''.join(u64(a, n) for a, n in reservations) + bytes(16)
    tree = emit('/') + u32(9)
    structure = 40 + len(rsv)
    strings = structure + len(tree)
    header = u32(0xd00dfeed, strings + len(names), structure, strings, 40, 17, 16,
                 0, len(names), len(tree))
    return header + rsv + tree + names


def descriptor(typ, start, count, attrs=8, order='little', stride=48):
    """EFI_MEMORY_DESCRIPTOR v1, with explicit stride and nonzero tail."""
    def field(x, n=8):
        return x.to_bytes(n, order)
    return (field(typ, 4) + bytes(4) + field(start) + bytes(8) + field(count)
            + field(attrs) + bytes([0x55]) * (stride - 40))


def inputs():
    p, l, h = PAGE, LOW, HIGH
    descriptors = [
        (BOOT, l, 1), (GRANT, l+p, 255), (GRANT, h, 24),
        (6, h+24*p, 2, (1 << 63) | 8), (GRANT, h+26*p, 1, (1 << 63) | 8),
        (0x80001234, h+27*p, 1), (GRANT, h+28*p, 484), (GRANT, FAR, 256),
    ]
    regs = lambda *items: b''.join(u64(base, length) for base, length in items)
    props = {
        '/': {'#address-cells': u32(2), '#size-cells': u32(2),
              'compatible': b'synthetic,jinghu-o80\0', 'jinghu,synthetic': b''},
        BANK_PATH: {'device_type': b'memory\0', 'reg': regs((l, 256*p), (h, 512*p), (FAR, 256*p))},
        '/reserved-memory': {'#address-cells': u32(2), '#size-cells': u32(2), 'ranges': b''},
        '/reserved-memory/tee-memory@2003000': {
            'no-map': b'', 'reg': u64(l+3*p, p)},
        '/reserved-memory/cma@2004000': {
            'compatible': b'shared-dma-pool\0', 'linux,cma-default': b'',
            'reusable': b'', 'reg': u64(l+4*p, 2*p)},
        DYNAMIC_PATH: {
            'compatible': b'shared-dma-pool\0', 'reusable': b'', 'phandle': u32(42),
            'size': u64(2*p), 'alignment': u64(2*p), 'alloc-ranges': u64(l, 16*p)},
        '/client': {'memory-region': u32(42)},
        '/chosen': {'#address-cells': u32(2), '#size-cells': u32(2), 'ranges': b'',
                    'linux,initrd-start': u64(h+p), 'linux,initrd-end': u64(h+3*p),
                    'linux,uefi-system-table': u64(h+24*p),
                    'linux,uefi-mmap-start': u64(l+p),
                    'linux,uefi-mmap-size': u32(len(descriptors)*48),
                    'linux,uefi-mmap-desc-size': u32(48), 'linux,uefi-mmap-desc-ver': u32(1)},
        FB_PATH: {'compatible': b'simple-framebuffer\0', 'reg': u64(l+8*p, 2*p),
                  'width': u32(64), 'height': u32(32), 'stride': u32(256),
                  'format': b'x8r8g8b8\0'},
        '/unknown@200a000': {'reg': u64(l+10*p, p)},
        '/bus@0': {'#address-cells': u32(1), '#size-cells': u32(1),
                   'ranges': u32(0) + u64(h+10*p) + u32(8*p)},
        '/bus@0/firmware@0': {'reg': u32(0, p)},
    }
    identity = dict(kind='synthetic', device='jinghu', board='O80',
                    firmware='SYNTHETIC-FW1', capture_id='offline-example-01')
    metadata = dict(identity, schema_version=1, build='26C62', source='offline-example',
                    compatible='synthetic,jinghu-o80', page_size=4096, installed_bytes=12 << 30,
                    bank_by_reg={BANK_PATH: ['Bank0', 'Bank1', 'Bank2']},
                    dtb=dict(identity, start=l),
                    efi=dict(identity, start=l+p, descriptor_size=48,
                             descriptor_version=1, byteorder='little'),
                    live=[dict(start=l+11*p, size=p, owner='loader')],
                    dynamic={DYNAMIC_PATH: dict(capture_id=identity['capture_id'],
                                                source='offline-example',
                                                firmware=identity['firmware'],
                                                start=l+6*p, size=2*p)})
    return props, [(l+2*p, p-1)], descriptors, metadata


def seal(props, reservations, descriptors, metadata):
    dtb = build_dtb(props, reservations)
    efi = b''.join(descriptor(*row, order=metadata['efi']['byteorder']) for row in descriptors)
    metadata['dtb']['sha256'] = sha256(dtb).hexdigest()
    metadata['efi']['sha256'] = sha256(efi).hexdigest()
    return dtb, efi, metadata


if __name__ == '__main__':
    out = Path(__file__).resolve().parent
    dtb, efi, meta = seal(*inputs())
    (out / 'synthetic.dtb').write_bytes(dtb)
    (out / 'synthetic.efi.bin').write_bytes(efi)
    (out / 'synthetic.json').write_text(
        json.dumps(meta, sort_keys=True, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(f'synthetic DTB {len(dtb)} bytes, EFI map {len(efi)} bytes')
