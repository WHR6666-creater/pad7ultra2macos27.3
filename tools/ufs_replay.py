"""Independent READ(10) decoder backed only by an immutable bytes object."""
from dataclasses import dataclass
import struct

BLOCK = 4096
MAX_CHUNK = 16
UINT64 = (1 << 64) - 1


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


@dataclass(frozen=True)
class RamVolume:
    image: bytes
    lun: int
    first: int
    end: int
    dma_start: int
    dma_bytes: int

    def __post_init__(self):
        require(type(self.image) is bytes and len(self.image) % BLOCK == 0, 'ram_image')
        require(all(type(x) is int for x in
                    (self.lun, self.first, self.end, self.dma_start, self.dma_bytes)), 'integer')
        require(0 <= self.lun < 4, 'normal_lun')
        require(0 < self.first < self.end <= len(self.image)//BLOCK-1, 'explicit_slice')
        require(self.dma_start >= BLOCK and self.dma_start % BLOCK == 0 and
                BLOCK <= self.dma_bytes <= BLOCK*MAX_CHUNK and self.dma_bytes % BLOCK == 0
                and self.dma_start + self.dma_bytes + BLOCK <= UINT64, 'dma_scratch')

    def serve(self, upiu: bytes, prdt: bytes):
        require(type(upiu) is bytes and len(upiu) == 32 and
                type(prdt) is bytes and len(prdt) == 16, 'command_size')
        require(upiu[0:3] == bytes([1, 0x40, self.lun]) and upiu[3] > 0
                and not any(upiu[4:12]), 'read_direction_or_lun')
        cdb = upiu[16:]
        require(cdb[:2] == b'\x28\x00' and cdb[6] == 0 and not any(cdb[9:]), 'only_read10')
        lba, blocks = struct.unpack_from('>IxH', cdb, 2)
        require(1 <= blocks <= MAX_CHUNK and self.first <= lba and
                lba+blocks <= min(self.end, 1 << 32), 'slice_bounds')
        size = blocks * BLOCK
        require(struct.unpack_from('>I', upiu, 12)[0] == size, 'expected_length')
        addr, reserved, count = struct.unpack('<QII', prdt)
        require((addr, reserved, count+1) == (self.dma_start, 0, size)
                and size <= self.dma_bytes, 'dma_descriptor')
        reply = bytes([0x21, 0, self.lun, upiu[3]]) + bytes(28)
        data = self.image[lba*BLOCK:(lba+blocks)*BLOCK]
        return reply, data
