"""Early kernel execution on QEMU virt only. No vendor OS, board firmware or disks.

Use through the isolated runner. The reference is an observed stop, never
a successful boot. Discard guest state, seed and all raw traces with tmpfs.
"""
from __future__ import annotations

import ctypes as c
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import time

from . import darwin, restore, sources
from .restore import require
from ..xnu_host import macho

QEMU = "/probe/usr/bin/qemu-system-aarch64"
QEMU_SHA = "b488eab6024f00b2485256042f7d817732b8fc280f8d0a01b8728cb604699ad5"
HELPERS = {
    "__init__.py": "c6ae444a32411f12494607894581cc27d6bfec49c2f5712fe47a26cece5d1007",
    "devicetree.py": "b3a6bb6af4bf9f49a063195f9c914983724484aed78cf530163cb8d92e7bd817",
    "util.py": "4ea3213a727fc52760791b48ea45699ce074b4f8dc8bc5c7131b54ef277a95c5",
}
ENTRY = "DarwinBootPkg/Driver/Entry.S"
# All addresses belong to the emulated virt machine. Never use them on an O80.
BASE, SPAN, FB = 0x45004000, 0x50000000, 0x40800000
SOURCE = b"qemu,vm\0XiaoMi,Franklin1-o80-pad\0"
CURRENT = b"qemu,vm\0XiaoMi,Xring_o1-o80-pad\0XiaoMi,Franklin1-o80-pad\0xring,o1\0"
VIDEO = (FB, 1, 12800, 3200, 2136, 32)
SCENARIOS = (
    ("source-compatible", SOURCE, VIDEO, 4),
    ("two-compatible", CURRENT, VIDEO, 4),
    ("no-video", SOURCE, (0,) * 6, 1),
    ("wrong-geometry", SOURCE, (FB, 1, 12800, 2560, 1600, 32), 2),
    ("short-row", SOURCE, (FB, 1, 12796, 3200, 2136, 32), 3),
    ("other-board", b"qemu,vm\0", VIDEO, 0),
    ("prefix-only", SOURCE[:-1] + b"x\0", VIDEO, 0),
)
STAGES = (
    "DarwinEnter", "__start", "_arm_init", "_PE_init_platform", "_ml_parse_cpu_topology",
    "_arm_vm_init", "_PE_init_platform", "_kernel_bootstrap", "_kernel_bootstrap_thread",
    "_PE_init_iokit", "_InitIOKit", "_ConfigureIOKit", "_jinghu_observe_console",
    "_o80_console_probe", "probe_return", "_read_random", "_panic", "_panic_trap_to_debugger",
)
WATCH = ("_register_and_init_prng", "_register_crypto_functions", "_PE_lockdown_iokit",
         "_StartIOKitMatching", "_bsd_init")


def adt(tag, node, empty_nvram_proxy):
    """Synthetic CPU, GIC and RAM. Only the two compatible labels refer to O80."""
    def u32(n):
        return struct.pack("<I", n)

    chosen = node("chosen", [("random-seed", os.urandom(256)), ("dram-base", struct.pack("<Q", BASE)),
                             ("dram-size", struct.pack("<Q", SPAN)), *empty_nvram_proxy()],
                  [node("memory-map"), node("manifest-properties")])
    cpu = node("cpu0", [("reg", u32(0)), ("state", b"running\0"), ("device_type", b"cpu\0"),
                        ("compatible", b"arm,cortex-a57\0"), ("timebase-frequency", u32(62500000)),
                        ("cluster-type", u32(ord("E")))])
    intc = node("intc", [("compatible", b"arm,gic-v3\0"),
                         ("reg", struct.pack("<4Q", 0, 0x10000, 0xa0000, 0xf60000))])
    io = node("arm-io", [("device_type", b"arm-io\0"), ("#address-cells", u32(2)),
                         ("#size-cells", u32(2)), ("ranges", struct.pack("<QQQ", 0, 0x08000000, 0x02000000))],
              [intc])
    return node("device-tree", [("compatible", tag), ("#address-cells", u32(2)),
                                ("#size-cells", u32(2)), ("model", b"Synthetic QEMU\0")],
                [chosen, node("cpus", [], [cpu]), io, node("defaults"), node("options"), node("product")])


def build_entry(source):
    """Supply a six-argument call site and the EDK2 label macro for an ELF build."""
    Path("AsmMacroLib.h").write_text("#define ASM_FUNC(x) .global x ; .p2align 2 ; x:\n")
    Path("Entry.S").write_text(source)
    Path("call.S").write_text("""
.text
.global start_test
start_test:
    adr x6, test_parameters
    ldp x0, x1, [x6]
    ldp x2, x3, [x6, #16]
    ldp x4, x5, [x6, #32]
    b DarwinEnter
    .balign 8
test_parameters:
    .space 48
""")
    for stem in ("call", "Entry"):
        subprocess.run(["clang", "-target", "aarch64-none-elf", "-I.", "-c", stem+".S",
                        "-o", stem+".o"], check=True, timeout=20)
    subprocess.run(["ld.lld", "-e", "start_test", "-Ttext=0x44000000", "--no-undefined",
                    "call.o", "Entry.o", "-o", "entry.elf"], check=True, timeout=20)
    symbols = subprocess.check_output(["llvm-nm", "-n", "entry.elf"], text=True)
    subprocess.run(["llvm-objcopy", "-O", "binary", "--only-section=.text", "entry.elf",
                    "entry.bin"], check=True, timeout=20)
    at = {n: int(x, 16) for x, n in re.findall(r"^([0-9a-f]+) [Tt] (\w+)$", symbols, re.M)}
    code = Path("entry.bin").read_bytes()
    offset = at["test_parameters"] - 0x44000000
    require(at["start_test"] == 0x44000000 and offset == 24 and
            0 < len(code) < 4096 and code[offset:offset+48] == bytes(48) and
            0x44000000 + offset + 48 <= at["DarwinEnter"] < 0x44000000 + len(code), "entry layout")
    return code, offset, at["DarwinEnter"]


def place(kernel, geom, segments, tree, video, loader):
    lo, hi, entry = geom[:3]
    args = BASE + hi - lo
    table = args + 16384
    top = (table + len(tree) + 16383) & -16384
    require(BASE % (32 << 20) == lo % (32 << 20) and args % 16384 == 0 and
            hi > lo and top - BASE < SPAN and FB + video[2] * video[4] <= 0x44000000 and
            0 < len(tree) <= (1 << 20), "invalid synthetic layout")
    frame = bytearray(1152)
    struct.pack_into("<HH4x4Q6Q", frame, 0, 2, 2, lo, BASE, SPAN, top, *video)
    struct.pack_into("<QI", frame, 96, lo + table - BASE, len(tree))
    command = b"-v" if video[0] else b"-v -noprogress"
    frame[108:108+len(command)] = command
    struct.pack_into("<Q", frame, 1144, SPAN)
    expected = bytearray(top-BASE)
    for start, end, first, last, _ in segments.values():
        if last > first:
            require(lo <= start < end <= hi and last - first <= end - start, "placement range")
            expected[start-lo:start-lo+last-first] = kernel[first:last]
    expected[args-BASE:args-BASE+len(frame)] = frame
    expected[table-BASE:table-BASE+len(tree)] = tree
    size = len(expected)
    buf = c.create_string_buffer(size + 32768)
    ptr = (c.addressof(buf) + 16384) & -16384
    c.memset(ptr - 1, 0xa5, size + 2)
    values = (darwin.U64 * 6)(*video)
    params = (kernel, len(kernel), tree, len(tree), values, command, BASE, SPAN)
    require(loader.replay_scatter(ptr, size-1, *params) != 0 and c.string_at(ptr, size) == b"\xa5"*size,
            "short backing accepted or modified")
    require(loader.replay_scatter(ptr, size, *params) == 0, "DarwinBoot scatter rejected")
    data = c.string_at(ptr, size)
    require(data == expected and c.string_at(ptr-1, 1) == c.string_at(ptr+size, 1) == b"\xa5",
            "independent scatter differs or exceeded allocation")
    return data, (args, BASE + entry-lo, BASE, size, video[0], video[2] * video[4])


def symbols(kernel, cmds, sections, enter, first):
    wanted = {s.encode() for s in (*STAGES, *WATCH) if s.startswith("_") and s != "__start"}
    found, _ = macho.symbol_table(kernel, cmds, wanted)
    syms = {key.decode(): value[0] for key, value in found.items()}
    # Observe X0 immediately after our own C probe's direct call. Never edit
    # any guest instruction, supply function results, or save a register dump.
    start = syms["_jinghu_observe_console"]
    call = syms["_o80_console_probe"]
    lo, hi, off = sections["__TEXT_EXEC", "__text"][:3]
    require(lo <= call < hi and lo <= start and start + 512 <= hi, "observer bounds")
    points = []
    for pc in range(start, start + 512, 4):
        word, = struct.unpack_from("<I", kernel, off + pc-lo)
        if word >> 26 == 0x25:
            disp = ((word & 0x03ffffff) ^ 0x02000000) - 0x02000000
            if pc + 4 * disp == call:
                points.append(pc+4)
    require(len(points) == 1, "expected one call from startup to the probe")
    syms.update(DarwinEnter=enter, __start=first, probe_return=points[0])
    require(len(set(syms.values())) == len(syms), "duplicate trace location")
    return {address: name for name, address in syms.items()}


def trace(data, points, code):
    command = [
        QEMU, "-machine", "virt,gic-version=3,virtualization=off",
        "-cpu", "max", "-accel", "tcg,thread=single", "-icount", "shift=0,sleep=off", "-smp", "1", "-m", "1536M",
        "-nic", "none", "-nodefaults", "-no-user-config", "-display", "none", "-no-reboot",
        "-monitor", "none", "-serial", "null", "-device",
        f"loader,file=kernel.bin,addr={BASE:#x},force-raw=on", "-device",
        "loader,file=entry.bin,addr=0x44000000,cpu-num=0,force-raw=on",
        "-d", "exec,cpu,nochain,int", "-dfilter", ",".join(f"{x:#x}+0x4" for x in sorted(points)),
        "-D", "trace",
    ]
    env = dict(os.environ, LD_LIBRARY_PATH="/probe/usr/lib/x86_64-linux-gnu:/aux")
    flags = {v: k for k, v in points.items()}
    done = f'PC={flags["_panic_trap_to_debugger"]:016x}'.encode()
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        folder = Path(temp)
        (folder/"kernel.bin").write_bytes(data)
        (folder/"entry.bin").write_bytes(code)
        path = folder/"trace"
        proc = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            timeout = time.monotonic() + 20
            while time.monotonic() < timeout:
                require(proc.poll() is None, "guest failed before end of trace")
                if path.exists():
                    require(path.stat().st_size < 256 * 1024, "unexpected trace size")
                    if done in path.read_bytes():
                        break
                time.sleep(0.05)
            else:
                raise ValueError("timeout without a trace terminator")
        finally:
            proc.terminate()
            try:
                proc.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
        require(proc.returncode == 0 and 0 < path.stat().st_size < 256 * 1024, "QEMU exit")
        raw = path.read_bytes()
    return classify(raw, points)


def classify(raw, points):
    visited = [points.get(int(x, 16)) for x in re.findall(rb"\[[0-9a-f]+/([0-9a-f]+)/", raw)]
    require(tuple(visited) == STAGES, "changed boot path, inspect privately before updating evidence")
    addr = {n: a for a, n in points.items()}
    values = re.findall(f'PC={addr["probe_return"]:016x}'.encode() + rb"\s+X00=([0-9a-f]{16})", raw)
    faults = re.findall(rb"with ELR 0x([0-9a-f]+)", raw)
    require(len(values) == 1 and faults and
            0 <= int(faults[0], 16) - addr["_read_random"] < 128, "unrecognized stop location")
    return int(values[0], 16)


def run():
    require(sys.platform == "linux" and os.getuid() != 0 and not sys.flags.optimize and
            Path("/proc/self/ns/net").exists() and Path.cwd() == Path("/project"),
            "use the unprivileged isolated host runner")
    require(restore.digest(Path(QEMU).read_bytes()) == QEMU_SHA, "QEMU build")
    # The Unixnu helpers are read-only source files, mounted without cached bytecode.
    for name, pin in HELPERS.items():
        sources.load(Path("/core/unixnu") / name, pin)
    sys.path.insert(0, "/core")
    from unixnu.devicetree import node, empty_nvram_proxy
    files = sources.verified("/darwin", "darwin")
    kernel = restore.read_file(Path("/extra/kernel.macho"), sources.EXTENDED_IMAGE)
    geom = darwin.image_geometry(kernel)
    cmds = macho.commands(kernel, macho.MH_EXECUTE)
    segments, sections = macho.parse_segments(kernel, cmds)
    os.chdir("/tmp")
    entry, pos, start = build_entry(files[ENTRY])
    points = symbols(kernel, cmds, sections, start, BASE + geom[2] - geom[0])
    loader = darwin.oracle(files, Path.cwd())
    from . import virtual_efi
    cases = {}
    firmware = None
    for name, tag, video, expected in SCENARIOS:
        tree = adt(tag, node, empty_nvram_proxy)
        data, args = place(kernel, geom, segments, tree, video, loader)
        launch = bytearray(entry)
        struct.pack_into("<6Q", launch, pos, *args)
        result = trace(data, points, launch)
        require(result == expected, "wrong console return in " + name)
        cases[name] = result
        if name == 'two-compatible':
            firmware = virtual_efi.execute(data, args, SPAN, QEMU, points, STAGES)
    return dict(kernel_sha256=sources.EXTENDED_IMAGE[1], qemu_sha256=QEMU_SHA, guest="virt-aarch64",
                entry_source_sha256=restore.digest(files[ENTRY].encode()), stages=STAGES, not_seen=WATCH,
                video_results=cases, cases=len(cases), compared_entire_buffer=True,
                short_buffers_rejected=len(cases), boot_args_bytes=1152, synthetic=True,
                startup_hook_called=True, xnu_executed_in_qemu=True, guest_firmware_executed=True, virtual_efi=firmware,
                first_fault_in="read_random", status="kernel-panic", system_components_loaded=False,
                device_accessed=False, macos_desktop=False, device_verified=False, bootable=False)


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))
