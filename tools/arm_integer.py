"""Integer-only test model for the reviewed board functions.

No file, syscall, device, host address or native code interface. PC is an index into
an approved object, stored pointers refer only to isolated copied byte arrays. All
unsupported operations, including privileged and authenticated return instructions,
stop the comparison. Does not model an OS, Apple CPU, or timing.
"""

U64 = (1 << 64) - 1
U32 = (1 << 32) - 1
END = 0x7FFFFFFC
STRIDE = 1 << 20
SP = 14 * STRIDE + 8192


def guard(condition, label):
    if not condition:
        raise ValueError("integer." + label)


def signed(n, bits):
    return (n ^ (1 << (bits - 1))) - (1 << (bits - 1))


def shift(x, how, count, width):
    guard(0 <= count < width, "shift")
    mask = (1 << width) - 1
    if how == 0:
        return (x << count) & mask
    if how == 1:
        return x >> count
    if how == 2:
        return (signed(x, width) >> count) & mask
    return ((x >> count) | (x << (width - count))) & mask


def bitmask(w, bits):
    n, r, s = (w >> 22) & 1, (w >> 16) & 63, (w >> 10) & 63
    sign = ((n << 6) | (~s & 63)).bit_length() - 1
    guard(sign >= 1 and 1 << sign <= bits, "mask_width")
    size = 1 << sign
    count = (s % size) + 1
    guard(count < size, "mask_count")
    seed = shift((1 << count) - 1, 3, r % size, size)
    return seed * (((1 << bits) - 1) // ((1 << size) - 1))


def condition(flags, cond):
    n, z, c, v = bool(flags & 8), bool(flags & 4), bool(flags & 2), bool(flags & 1)
    table = (z, c, n, v, c and not z, n == v, n == v and not z, True)
    return table[cond >> 1] ^ (cond < 14 and bool(cond & 1))


def nzcv(a, b, width, sub):
    k = 1 << (width - 1)
    answer = (a - b if sub else a + b) & ((k << 1) - 1)
    carry = a >= b if sub else a + b >= k * 2
    overflow = bool(((a ^ b) if sub else ~(a ^ b)) & (a ^ answer) & k)
    flags = (
        (8 if answer >= k else 0) | (4 if not answer else 0) | (2 if carry else 0) | int(overflow)
    )
    return answer, flags


class Buffers:
    def __init__(self, args):
        guard(len(args) <= 9, "argument_count")
        self.blocks = {14: (bytearray(8200), True)}
        self.outputs = []
        self.stack_written = bytearray(8200)
        self.inputs = []
        for i, arg in enumerate(args, 1):
            if type(arg) is int:
                guard(0 <= arg <= U64, "argument_value")
                self.inputs.append(arg)
                continue
            guard(type(arg) in (bytes, bytearray) and len(arg) <= 262144, "argument_block")
            block = bytearray(arg)
            writable = type(arg) is bytearray
            if writable:
                guard(not any(dest is arg for dest, _ in self.outputs), "overlapping_output")
                self.outputs.append((arg, block))
            self.blocks[i] = (block, writable)
            self.inputs.append(i * STRIDE)
        if len(args) == 9:
            self.blocks[14][0][8192:] = self.inputs[-1].to_bytes(8, "little")
            self.stack_written[8192:] = b"\1" * 8

    def locate(self, addr, size, write):
        index, start = divmod(addr, STRIDE)
        guard(index in self.blocks and 1 <= size <= 8, "outside_buffer")
        span, can_write = self.blocks[index]
        guard(start + size <= len(span) and (not write or can_write), "buffer_extent")
        if index == 14:
            if write:
                guard(start + size <= 8192, "stack_limit")
                self.stack_written[start : start + size] = b"\1" * size
            else:
                guard(all(self.stack_written[start : start + size]), "uninitialized_stack")
        return span, start

    def get(self, addr, size):
        buf, pos = self.locate(addr, size, False)
        return int.from_bytes(buf[pos : pos + size], "little")

    def put(self, addr, size, val):
        buf, pos = self.locate(addr, size, True)
        buf[pos : pos + size] = (val & ((1 << (8 * size)) - 1)).to_bytes(size, "little")

    def commit(self):
        for dest, buffer in self.outputs:
            dest[:] = buffer


class IntegerRun:
    def __init__(self, image, entry, args):
        self.image = image
        self.memory = Buffers(args)
        self.x = [(i + 11) * 0x0101010101010101 for i in range(31)]
        p = self.memory.inputs[:8]
        self.x[: len(p)] = p
        self.x[30] = END
        self.saved = self.x[18:30]
        self.sp = SP
        self.pc = entry
        self.flags = 0
        self.returns = [END]
        self.steps = 0

    def read(self, index, width=64, sp=False):
        val = self.x[index] if index < 31 else (self.sp if sp else 0)
        return val & (U64 if width == 64 else U32)

    def write(self, index, val, width=64, sp=False):
        val &= U64 if width == 64 else U32
        if index < 31:
            self.x[index] = val
        elif sp:
            guard(SP - 8192 <= val <= SP and val % 16 == 0, "stack_alignment")
            self.sp = val

    def access(self, w):
        rt, rn, rm = w & 31, (w >> 5) & 31, (w >> 16) & 31
        base = self.read(rn, sp=True)
        pair = not bool(w & (1 << 28))
        writeback = False
        offset = 0
        place = base
        load = bool(w & (1 << 22))
        guard(not w & (1 << 26), "not_general_register")
        if pair:
            opc = w >> 30
            guard(opc in (0, 2), "pair_width")
            size = 8 if opc == 2 else 4
            off = signed((w >> 15) & 127, 7) * size
            mode = (w >> 23) & 3
            guard(mode in (1, 2, 3), "pair_mode")
            writeback = mode in (1, 3)
            offset = off
            if mode != 1:
                place += off
            targets = (rt, (w >> 10) & 31)
        else:
            size = 1 << (w >> 30)
            guard(not w & (1 << 23), "signed_load")
            targets = (rt,)
            if w & (1 << 24):
                place += ((w >> 10) & 4095) * size
            elif w & (1 << 21):
                option = (w >> 13) & 7
                guard(((w >> 10) & 3) == 2 and option in (2, 3), "index_mode")
                place += self.read(rm, 32 if option == 2 else 64) * (size if w & (1 << 12) else 1)
            else:
                offset = signed((w >> 12) & 511, 9)
                mode = (w >> 10) & 3
                guard(mode != 2, "offset_mode")
                writeback = mode in (1, 3)
                if mode != 1:
                    place += offset
        guard(
            0 <= place <= U64 and (not writeback or rn == 31 or rn not in targets), "load_address"
        )
        for counter, target in enumerate(targets):
            addr = place + counter * size
            if load:
                self.write(target, self.memory.get(addr, size))
            else:
                self.memory.put(addr, size, self.read(target))
        if writeback:
            self.write(rn, base + offset, sp=True)

    def step(self, w, here):
        rd, rn, rm = w & 31, (w >> 5) & 31, (w >> 16) & 31
        width = 64 if w >> 31 else 32
        mask = (1 << width) - 1
        a = self.read(rn, width)
        b = self.read(rm, width)
        if w == 0xD65F03C0:  # RET X30
            guard(self.returns and self.x[30] == self.returns[-1], "return_address")
            self.pc = self.returns.pop()
            return
        if w & 0x7C000000 == 0x14000000:  # B, BL. Local targets only.
            if w >> 31:
                guard(len(self.returns) < 8, "call_limit")
                self.returns.append(self.pc)
                self.x[30] = self.pc
            self.pc = self.image.local.get(here, here + signed(w & 0x3FFFFFF, 26) * 4)
            return
        if w & 0xFF000010 == 0x54000000:
            if condition(self.flags, w & 15):
                self.pc = here + signed((w >> 5) & 0x7FFFF, 19) * 4
            return
        if w & 0x7E000000 == 0x34000000:
            if bool(self.read(rd, width)) == bool(w & (1 << 24)):
                self.pc = here + signed((w >> 5) & 0x7FFFF, 19) * 4
            return
        if w & 0x7E000000 == 0x36000000:
            bit = ((w >> 31) << 5) | ((w >> 19) & 31)
            if (self.read(rd) >> bit) & 1 == (w >> 24) & 1:
                self.pc = here + signed((w >> 5) & 16383, 14) * 4
            return
        if w & 0x3A000000 in (0x28000000, 0x38000000):
            self.access(w)
            return
        kind = w & 0x1F800000
        if kind == 0x12800000:  # MOVN, MOVZ, MOVK
            how = (w >> 29) & 3
            shift_by = ((w >> 21) & 3) * 16
            guard(how != 1 and shift_by < width, "constant")
            ans = ((w >> 5) & 65535) << shift_by
            if how == 0:
                ans = ~ans
            if how == 3:
                ans |= self.read(rd, width) & ~(65535 << shift_by)
        elif w & 0x7F800000 == 0x53000000:  # UBFM, including LSL/LSR
            r, s = (w >> 16) & 63, (w >> 10) & 63
            guard(r < width and s < width and ((w >> 22) & 1) == (w >> 31), "unsigned_bitfield")
            if s >= r:
                ans = (a >> r) & ((1 << (1 + s - r)) - 1)
            else:
                ans = (a & ((1 << (s + 1)) - 1)) << (width - r)
        elif kind == 0x12000000 or w & 0x1F000000 == 0x0A000000:
            op = (w >> 29) & 3
            if kind == 0x12000000:
                b = bitmask(w, width)
            else:
                b = shift(b, (w >> 22) & 3, (w >> 10) & 63, width)
                if w & (1 << 21):
                    b ^= mask
            ans = (a & b, a | b, a ^ b, a & b)[op]
            if op == 3:
                self.flags = (8 if ans >> (width - 1) else 0) | (4 if ans == 0 else 0)
            self.write(rd, ans, width, sp=op != 3 and kind == 0x12000000)
            return
        elif kind == 0x11000000 or w & 0x1F000000 == 0x0B000000:
            sub = bool(w & (1 << 30))
            flags = bool(w & (1 << 29))
            base = kind == 0x11000000 or bool(w & (1 << 21))
            if base:
                a = self.read(rn, width, sp=True)
            if kind == 0x11000000:
                b = ((w >> 10) & 4095) << (12 if w & (1 << 22) else 0)
            elif w & (1 << 21):
                mode = (w >> 13) & 7
                amount = (w >> 10) & 7
                guard(mode in (2, 3) and amount <= 4 and not ((w >> 22) & 3), "extension")
                b = (self.read(rm, 32 if mode == 2 else 64) << amount) & mask
            else:
                guard(((w >> 22) & 3) != 3, "add_shift")
                b = shift(b, (w >> 22) & 3, (w >> 10) & 63, width)
            ans, nz = nzcv(a, b, width, sub)
            if flags:
                self.flags = nz
            self.write(rd, ans, width, sp=base and not flags)
            return
        elif w & 0x3FE00410 == 0x3A400000:
            if condition(self.flags, (w >> 12) & 15):
                _, self.flags = nzcv(a, rm if w & (1 << 11) else b, width, bool(w & (1 << 30)))
            else:
                self.flags = w & 15
            return
        elif w & 0x3FE00800 == 0x1A800000:
            if condition(self.flags, (w >> 12) & 15):
                ans = a
            else:
                ans = (~b if w & (1 << 30) else b) + ((w >> 10) & 1)
        elif w & 0x7FE0FC00 == 0x1AC02000:
            ans = (a << (b % width)) & mask
        elif w & 0x7FE0FC00 == 0x1AC00800:
            ans = a // b if b else 0
        elif w & 0xFFFFFC00 in (0x5AC00800, 0xDAC00C00):
            ans = int.from_bytes(a.to_bytes(width // 8, "little"), "big")
        elif w & 0xFFE0FC00 == 0x9BC07C00:
            ans = (a * b) >> 64
        elif w & 0x7FE00000 == 0x1B000000 or w & 0xFFE00000 == 0x9BA00000:
            if w & 0xFFE00000 == 0x9BA00000:
                a, b = a & U32, b & U32
            acc = self.read((w >> 10) & 31, width)
            ans = acc - a * b if w & (1 << 15) else acc + a * b
        else:
            raise ValueError("integer.unhandled." + hex(w))
        self.write(rd, ans, width)

    def run(self):
        while self.pc != END:
            here = self.pc
            guard(0 <= here < 4 * len(self.image.words) and not here % 4, "pc")
            guard(self.steps < 120000, "steps")
            self.steps += 1
            self.pc += 4
            self.image.covered.add(here)
            self.step(self.image.words[here // 4], here)
        guard(not self.returns and self.sp == SP and self.x[18:30] == self.saved, "preservation")
        self.memory.commit()
        self.image.steps += self.steps
        self.image.calls += 1
        return self.x[0] & U32
