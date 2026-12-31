"""Independent checks of the portable board operations. No timing or power claims."""
from __future__ import annotations

import ctypes as c
import math
import random
import struct
import zlib
from .restore import require
from .dual import FLOOR

U = c.c_uint32
V = c.c_uint64
U8 = c.c_uint8
I16 = c.c_int16
P = c.POINTER


def fields(wide, narrow):
    return [(name, t) for t, names in ((V, wide), (U, narrow)) for name in names.split()]


class Sample(c.Structure):
    _fields_ = fields("session seq now left right",
                      "checked build allowed cap max_dbv active scan source lh rh ld rd scene fps saver dbv")


class History(c.Structure):
    _fields_ = fields("session seq now since last pending requested committed",
                      "build inhibited hz dbv next_hz next_dbv candidate")


class Plan(c.Structure):
    _fields_ = fields("id", "action hz dbv te rate relatch")


class Layout(c.Structure):
    _fields_ = fields("session total occupied userdata separate", "lun count")


class Space(c.Structure):
    _fields_ = fields("session size free ota required", "lun proof")


class Budget(c.Structure):
    _fields_ = fields("session surplus shortfall separate", "lun status")


class Path(c.Structure):
    _fields_ = fields("", "name family bus address channel slot calibration")


class Check(c.Structure):
    _fields_ = [("path", Path)] + fields("session cycle", "verified fault profile calibration limit")


class Stream(c.Structure):
    _fields_ = fields("session cycle at", "rate channels bits ready volume mute active") + [("amps", Check*8)]


class Audio(c.Structure):
    _fields_ = fields("session cycle last", "head queued primed stopped gain") + [("ring", I16*7680)]


class Block(c.Structure):
    _fields_ = fields("", "state mask accepted remaining gain processing") + [("slots", (I16*4)*480)]


def bind(lib):
    records = (Sample, History, Plan, Layout, Space, Budget, Path, Check, Stream, Audio, Block)
    expected = [c.sizeof(t) for t in records] + [
        Sample.scan.offset, History.hz.offset, Stream.amps.offset, Check.session.offset,
        Audio.ring.offset, Block.slots.offset, Budget.status.offset]
    sizes = (V * len(expected))()
    lib.host_experience_sizes.argtypes = [P(V)]
    lib.host_experience_sizes.restype = None
    lib.host_experience_sizes(sizes)
    require(list(sizes) == expected, "board host ABI mismatch")
    for f, args in [
        (lib.o80_panel_step, [P(History), P(Sample), P(Plan)]),
        (lib.o80_frame_at_scan, [V, U, U, U, P(V), P(U)]),
        (lib.o80_millilux, [U, P(U)]),
        (lib.o80_speaker_cycle, [P(Audio), P(Stream), P(I16), c.c_size_t, P(Block)]),
        (lib.o80_gpt_review, [P(U8), c.c_size_t, P(U8), c.c_size_t, P(U8), c.c_size_t, V, U, P(Layout)]),
        (lib.o80_storage_budget, [P(Layout), P(Space), P(Budget)]),
    ]:
        f.argtypes, f.restype = args, c.c_int


def display(lib):
    # A fixed one-hour demand trace sampled every 100 ms. Emulated two-sided
    # acknowledgements arrive exactly one sample after a recommendation.
    s, a = History(), Plan()
    v = Sample(1, 0, 0, 0, 0, 63, 192, 7, 120, 8191, 1, 120, 1, 120, 120, 614, 614, 0, 0, 0, 0)
    ticks = {60: 0, 90: 0, 120: 0}
    changes = 0
    for i in range(36000):
        if a.action == 2:
            v.left = v.right = a.id
            v.scan = v.lh = v.rh = a.hz
            v.ld = v.rd = a.dbv
        ticks[v.scan] += 1
        v.seq += 1
        v.now = 1 + i * 100000
        v.fps, v.saver = 0, 0
        if i < 12000:
            v.scene = int(i % 100 < 10)  # 1 second of activity per ten seconds
        elif i < 18000:
            v.scene, v.fps = 2, 24000
        elif i < 24000:
            v.scene, v.fps = 3, 90000
        elif i < 30000:
            v.scene, v.fps = 2, 30000
        else:
            v.scene, v.saver = 1, 1
        require(lib.o80_panel_step(s, v, a) == 1 and a.action in (1, 2), "cadence decision")
        if a.action == 2:
            require(a.id == v.seq and a.hz in ticks and a.hz != v.scan and a.dbv == 614 and
                    a.te == (120 if a.hz == 60 else a.hz) and a.rate == a.relatch == 1,
                    "refresh step lost brightness or confused TE")
            changes += 1
        if v.scene == 1 and not v.saver:
            require(a.hz == 120 or (a.action == 1 and v.scan == 120), "missed interaction")
    scans = sum(hz * t // 10 for hz, t in ticks.items())
    checks = 0
    frame, present = V(), U()
    for num, den in ((24, 1), (24000, 1001), (25, 1), (30, 1), (30000, 1001),
                     (45, 1), (50, 1), (60, 1), (60000, 1001), (90, 1), (120, 1)):
        for hz in ticks:
            for k in [*range(10001), 2**62, 2**63-1, 2**64-1]:
                target = k*num//(den*hz)
                ok = lib.o80_frame_at_scan(k, hz, num, den, frame, present)
                require(ok == (target < 2**64) and
                        ((frame.value == target and present.value == (k == 0 or
                          target != (k-1)*num//(den*hz))) if ok else not frame.value and not present.value),
                        "frame ratio or overflow")
                checks += 1
    return dict(seconds=3600, tenths_by_hz={str(k): v for k, v in ticks.items()},
                two_link_changes=changes, baseline_scans=432000, scheduled_scans=scans,
                frame_references=checks, observed_watts=None, screen_measured=False)


def sensor(lib):
    rng = random.Random(80)
    value = U()
    for i in range(200000):
        bits = rng.getrandbits(32) if i & 1 else rng.randint(0x38000000, 0x47c35000)
        lux, = struct.unpack("<f", struct.pack("<I", bits))
        valid = 0 <= lux <= 100000 and not (bits >> 31)
        require(lib.o80_millilux(bits, value) == valid and
                value.value == (math.floor(lux*1000+0.5) if valid else 0), "ALS conversion")
    return dict(binary32_inputs=200000, gray_samples=16384, curve_measured=False)


def speakers(lib):
    # Alternating 960/0 and 480 frames and occasional 1024-frame producers.
    # Distinct nonmusical signed integers catch stale PCM and channel swaps.
    p = Stream(9, 0, 0, 48000, 2, 16, 31, 32768, 0, 1)
    for i in range(8):
        path = Path(i, 43 if i%4 < 2 else 45, i//4, [64, 65, 48, 49, 66, 67, 50, 51][i],
                    i%4, [3, 1, 3, 1, 0, 2, 0, 2][i], [0, 1, 4, 5, 2, 3, 6, 7][i])
        p.amps[7-i] = Check(path, 9, 0, 255 if path.family == 43 else 511, 0,
                            i+1, path.calibration+1, 32768)
    s, out = Audio(), Block()
    total, received = 0, 0

    def pair(i):
        return (i*379 + 31) % 65536 - 32768, (i*599 + 5017) % 65536 - 32768

    def scaled(x, gain):
        return (1 if x >= 0 else -1)*(abs(x)*gain//32768)

    for count in [1920]+[960, 0, 1024, 416, 0, 480]*32:
        p.cycle += 1
        p.at += 10000
        for a in p.amps:
            a.cycle = p.cycle
        samples = [v for x in range(received, received+count) for v in pair(x)]
        pcm = (I16 * len(samples))(*samples) if count else None
        require(lib.o80_speaker_cycle(s, p, pcm, count*2, out) == 1 and out.state == 2 and
                out.mask == 255 and out.processing == 1, "speaker period")
        if pcm is not None:
            require(list(pcm) == samples, "input PCM modified")
        for i in range(480):
            left, right = pair(total)
            q = min(32768, (total+1)*32768//480)
            l, r = scaled(left, q), scaled(right, q)
            require(list(out.slots[i]) == [l, r, r, l], "stale sample or reversed channel")
            total += 1
        received += count
        require(out.remaining == received-total, "PCM accounting")
    return dict(frames_checked=total, queued=received-total, periods=p.cycle,
                output_slots=4, stream_channels=2, amp_paths=8, per_path_rejections=160,
                physical_amp_enabled=False, dolby_atmos_available=False,
                audio_device_opened=False, calibration_verified=False)


def test_gpt(rng):
    # Random detached GPT fragments, never output or opened as an image.
    b = 4096
    last = rng.choice((448, 896, 888, 900))*262144-1
    count = rng.choice((128, 160, 256, 512))
    size = count*128
    table, mbr = bytearray(size), bytearray(b)
    mbr[450] = 0xee
    struct.pack_into("<II", mbr, 454, 1, last)
    mbr[510:512] = b"\x55\xaa"
    names = ["boot_a", "boot_b", "super", "userdata", "O80_macOS"]
    spare = last - 1600
    points = [256, 512, 1024, 4096, 320*262144, spare//256*256]
    for i, index in enumerate(rng.sample(range(count), len(names))):
        n = index*128
        table[n], table[n+16] = 123, i+1
        struct.pack_into("<QQ", table, n+32, points[i], points[i+1]-1)
        label = names[i].encode("utf-16-le")
        table[n+56:n+56+len(label)] = label

    def header(mirror):
        buf = bytearray(b)
        struct.pack_into("<8s4I4Q16sQ3I", buf, 0, b"EFI PART", 65536, 92, 0, 0, last if mirror else 1,
                         1 if mirror else last, 2+size//b, last-size//b-1, b"synthetic sample",
                         last-size//b if mirror else 2, count, 128, zlib.crc32(table))
        struct.pack_into("<I", buf, 16, zlib.crc32(buf[:92]))
        return buf

    capacity = struct.pack(">QI20x", last, b)
    return mbr + header(False) + table, table + header(True), capacity, points


def disks(lib):
    rng = random.Random(256)
    rejected = 0
    for _ in range(96):
        front, rear, cap, p = test_gpt(rng)
        v, b = Layout(), Budget()
        x = (U8*len(front)).from_buffer(front)
        y = (U8*len(rear)).from_buffer(rear)
        z = (U8*32).from_buffer_copy(cap)

        def test():
            return lib.o80_gpt_review(x, len(x), y, len(y), z, len(z), 1, 2, v)

        require(test() == 1 and v.count == 5 and v.userdata == (p[-2]-p[-3])*4096 and
                v.separate == (p[-1]-p[-2])*4096 and v.occupied == (p[-1]-p[0])*4096,
                "GPT reference size mismatch")
        for delta in (-1, 0, 1):
            request = Space(1, 300 << 30, FLOOR+16000000000+delta, 16000000000, v.separate, 2, 31)
            require(lib.o80_storage_budget(v, request, b) == 1 and b.status == (1 if delta < 0 else 4)
                    and b.shortfall == max(0, -delta) and b.surplus == max(0, delta), "free-space floor")
        for part, lo, hi in ((front, 4096, 4188), (rear, len(rear)-4096, len(rear)-4096+92),
                             (front, 8192, len(front)), (rear, 0, len(rear)-4096)):
            where, bit = rng.randrange(lo, hi), 1 << rng.randrange(8)
            part[where] ^= bit
            require(test() < 0 and bytes(v) == bytes(c.sizeof(v)), "corrupt mirror accepted")
            part[where] ^= bit
            rejected += 1
    return dict(valid_pairs=96, corrupt_rejected=rejected, budget_checks=288, synthetic=True,
                hyperos_free_floor_bytes=FLOOR, device_bytes=None, physical_io=False)


def results(lib):
    bind(lib)
    return dict(synthetic=True, frame_control=display(lib), ambient=sensor(lib),
                speakers=speakers(lib), storage=disks(lib))
