"""No compiler or local source mirror needed for the in-memory responder."""
import random
import struct
import unittest

from tools.ufs_replay import BLOCK, RamVolume


def read10(lun=1, lba=12, blocks=3, tag=1, dma=0x700000):
    command = (bytes([1, 0x40, lun, tag]) + bytes(8)
               + (blocks*BLOCK).to_bytes(4, 'big') + b'\x28\x00'
               + lba.to_bytes(4, 'big') + b'\0' + blocks.to_bytes(2, 'big') + bytes(7))
    descriptor = struct.pack('<QII', dma, 0, max(blocks*BLOCK - 1, 0))
    return command, descriptor


class UfsReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = random.Random(5127).randbytes(64*BLOCK)
        cls.volume = RamVolume(cls.image, 1, 10, 40, 0x700000, 16*BLOCK)

    def test_data_is_read_only_and_correlated(self):
        response, payload = self.volume.serve(*read10(tag=17))
        self.assertEqual(response, b'\x21\x00\x01\x11' + bytes(28))
        self.assertEqual(payload, self.image[12*BLOCK:15*BLOCK])
        self.assertTrue(memoryview(payload).readonly)
        self.assertIs(self.volume.image, self.image)

    def test_no_arbitrary_cdb(self):
        command, descriptor = read10()
        for opcode in range(256):
            if opcode != 0x28:
                with self.assertRaisesRegex(ValueError, 'only_read10'):
                    self.volume.serve(command[:16] + bytes([opcode]) + command[17:], descriptor)

    def test_direction_rejected_before_payload(self):
        command, descriptor = read10()
        for flags in (0, 0x20, 0x60, 0xff):
            with self.assertRaisesRegex(ValueError, 'read_direction'):
                self.volume.serve(bytes([1, flags]) + command[2:], descriptor)

    def test_lun_mismatch_zero_tag(self):
        for fields in [dict(lun=2), dict(lun=0xc4), dict(tag=0)]:
            with self.assertRaisesRegex(ValueError, 'read_direction'):
                self.volume.serve(*read10(**fields))

    def test_slice_begin_and_last_permitted_block(self):
        for start, count in [(10, 1), (24, 16), (39, 1)]:
            payload = self.volume.serve(*read10(lba=start, blocks=count))[1]
            self.assertEqual(payload, self.image[start*BLOCK:(start+count)*BLOCK])

    def test_reject_partial_or_overlapping_slice(self):
        for start, count in [(0, 1), (9, 3), (39, 2), (40, 1), (10, 0),
                             (10, 17), (0xffffffff, 16)]:
            with self.assertRaisesRegex(ValueError, 'slice_bounds'):
                self.volume.serve(*read10(lba=start, blocks=count))

    def test_explicit_configuration_required(self):
        for lun, first, end in [(4, 10, 40), (128, 10, 40), (None, 10, 40),
                                (1, 0, 64), (1, -1, 40), (1, 11, 10), (1, 10, 64)]:
            with self.assertRaises(ValueError):
                RamVolume(self.image, lun, first, end, 0x700000, BLOCK)

    def test_backing_rejects_mutable_inputs_paths_and_partial_blocks(self):
        for data in (bytearray(self.image), self.image[:-1], 'not-an-image', None):
            with self.assertRaisesRegex(ValueError, 'ram_image'):
                RamVolume(data, 1, 10, 40, 0x700000, BLOCK)

    def test_descriptor_wrong_address_count_or_reserved(self):
        command, descriptor = read10()
        for i in range(len(descriptor)):
            changed = bytearray(descriptor)
            changed[i] ^= 1
            with self.assertRaisesRegex(ValueError, 'dma_descriptor'):
                self.volume.serve(command, bytes(changed))

    def test_guard_page_overflow_or_alignment(self):
        for dma, size in [(0, BLOCK), (0x700001, BLOCK), (0x700000, BLOCK+1),
                          (2**64-2*BLOCK, BLOCK), (0x700000, 17*BLOCK)]:
            with self.assertRaisesRegex(ValueError, 'dma_scratch'):
                RamVolume(self.image, 1, 10, 40, dma, size)

    def test_64bit_scratch_is_unsigned(self):
        addr = 0x100400000
        v = RamVolume(self.image, 1, 10, 40, addr, 2*BLOCK)
        self.assertEqual(len(v.serve(*read10(dma=addr, blocks=2))[1]), 2*BLOCK)
        with self.assertRaisesRegex(ValueError, 'dma_descriptor'):
            v.serve(*read10(dma=addr & 0xffffffff, blocks=2))
        with self.assertRaisesRegex(ValueError, 'dma_descriptor'):
            v.serve(*read10(dma=addr, blocks=3))

    def test_command_shape_and_lengths(self):
        command, descriptor = read10()
        for a, b in [(command[:-1], descriptor), (command, descriptor+b'\0')]:
            with self.assertRaisesRegex(ValueError, 'command_size'):
                self.volume.serve(a, b)
        for i in [*range(4, 16), 17, 22, *range(25, 32)]:
            changed = bytearray(command)
            changed[i] ^= 1
            with self.assertRaises(ValueError):
                self.volume.serve(bytes(changed), descriptor)
