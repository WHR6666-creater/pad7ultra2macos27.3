"""In-memory firmware test for O80Dual and DarwinEnter. Only called from firstboot.

Build a disposable ARM64 PE/COFF EFI application, use the Ubuntu QEMU firmware
with a read-only virtual FAT, and send keypresses only to its private pipe.
No real disk, production EFI image, vendor ROM or Apple system volume is used.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import time

from .restore import digest, require

FIRMWARE = "d2d1228a664adbaed2148c2661e30c930af9bf09f03b6d5aa2a8bbc9cb5cab43"
CASES = {"timeout": (), "cancel": (b"m", b"c"), "enter-only": (b"\r",), "manual": (b"m", b"\r")}
BOARD = Path("/project/boards/jinghu/bringup")
HARNESS = Path("/project/tests/native")
RAM_MIN = 0x40000000
RAM_END = 0xd0000000


def application(image, args, size):
    hdr = b"dram-base".ljust(32, b"\0") + struct.pack("<IQ", 8, args[2])
    tree = args[0] - args[2] + 16384
    require(image.count(hdr, tree) == 1 and len(image) == args[3] < size, "synthetic DRAM property")
    start = image.index(hdr, tree) + 36
    names = ("ARGS", "ENTRY", "BASE", "USED", "FB", "VIDEO_BYTES", "SPAN",
             "RAM_MIN", "RAM_END", "DRAM_OFFSET")
    values = (*args, size, RAM_MIN, RAM_END, start)
    Path("VirtLayout.h").write_text("".join(f"#define VIRT_{n} {x:#x}ULL\n" for n, x in zip(names, values)))
    Path("blob.bin").write_bytes(image)
    Path("blob.S").write_text('.section .rdata,"dr"\n.p2align 4\n.globl TestKernel\n'
                              'TestKernel:\n.incbin "blob.bin"\n')
    Path("efi.c").write_text('#include "o80_virt.h"\n#include "o80_efi.c"\n')
    cc = ["clang", "-target", "aarch64-pc-windows-msvc", "-ffreestanding", "-fno-builtin",
          "-fshort-wchar", "-mgeneral-regs-only", "-Os", "-Wall", "-Werror", "-std=c11",
          "-I"+str(BOARD), "-I/headers/AArch64", "-I/headers", "-I.", "-I"+str(HARNESS),
          "-DO80_VIRT_TEST=1", "-DO80_ISOLATED_LOADER=1"]
    objects = []
    for src in (BOARD / "O80Dual.c", Path("efi.c"), Path("blob.S"), Path("Entry.S")):
        dest = src.stem + ".obj"
        subprocess.run([*cc, "-c", str(src), "-o", dest], check=True, timeout=25)
        objects.append(dest)
    target = Path("esp/EFI/BOOT/BOOTAA64.EFI")
    target.parent.mkdir(parents=True)
    subprocess.run(["lld-link", "/timestamp:0", "/nodefaultlib", "/machine:arm64", "/entry:EfiMain",
                    "/subsystem:efi_application", "/out:"+str(target), *objects], check=True, timeout=25)
    buf = target.read_bytes()
    pe, = struct.unpack_from("<I", buf, 60)
    require(buf[:2] == b"MZ" and buf[pe:pe+6] == b"PE\0\0\x64\xaa" and
            struct.unpack_from("<H", buf, pe+24+68)[0] == 10 and buf.count(image) == 1,
            "missing or invalid ARM64 EFI application")
    return target.parents[2].resolve()


def console_test(mode, esp, qemu, points):
    reverse = {v: k for k, v in points.items()}
    marker = f'PC={reverse["_panic_trap_to_debugger"]:016x}'.encode()
    command = [
        qemu, "-machine", "virt,gic-version=3", "-cpu", "max", "-accel", "tcg,thread=single",
        "-icount", "shift=1,sleep=on", "-smp", "1", "-m", "2304M", "-nic", "none", "-nodefaults",
        "-no-user-config", "-display", "none", "-no-reboot", "-monitor", "none", "-serial", "stdio",
        "-bios", "/QEMU_EFI.fd", "-drive", f"file=fat:ro:{esp},format=raw,readonly=on,if=none,id=media",
        "-device", "virtio-blk-device,drive=media", "-d", "exec,cpu,nochain", "-dfilter",
        ",".join(f"{x:#x}+0x4" for x in sorted(points)), "-D", "trace",
    ]
    env = dict(os.environ, LD_LIBRARY_PATH="/probe/usr/lib/x86_64-linux-gnu:/aux")
    keys = CASES[mode]
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        output = Path(temp) / "serial"
        path = Path(temp) / "trace"
        with output.open("wb") as stream:
            proc = subprocess.Popen(command, cwd=temp, env=env, stdin=subprocess.PIPE,
                                    stdout=stream, stderr=subprocess.PIPE)
            try:
                sent = 0
                limit = time.monotonic() + 60
                while time.monotonic() < limit:
                    require(proc.poll() is None and output.stat().st_size < 65536, "unexpected EFI exit")
                    buf = output.read_bytes()
                    if path.exists():
                        require(path.stat().st_size < 256 * 1024, "EFI trace exceeded bound")
                        if marker in path.read_bytes():
                            break
                    if b"O80 SELECTED HyperOS" in buf:
                        break
                    prompt = b"O80 CONFIRM" if sent else b"O80 CHOOSE"
                    if sent < len(keys) and prompt in buf:
                        proc.stdin.write(keys[sent])
                        proc.stdin.flush()
                        sent += 1
                    time.sleep(0.04)
                else:
                    raise ValueError("EFI timeout in " + mode)
            finally:
                proc.terminate()
                try:
                    proc.communicate(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
        require(proc.returncode == 0 and sent == len(keys), "firmware console session")
        raw = path.read_bytes()
    require(buf.count(b"O80 POLICY OK") == buf.count(b"O80 CHOOSE") == 1 and
            buf.count(b"O80 CONFIRM") == int(bool(keys) and keys[0] == b"m"), "selection protocol")
    select = mode == "manual"
    require(buf.count(b"O80 SELECTED HyperOS") == 1-int(select) and
            buf.count(b"O80 SELECTED macOS test") == buf.count(b"O80 VIRT GET MAP") == int(select),
            "wrong selector result")
    return raw


def execute(data, args, span, qemu, points, stages):
    """Prove menu events and the separate, synthetic OS transfer on a RAM disk."""
    require(Path.cwd() == Path("/tmp") and digest(Path("/QEMU_EFI.fd").read_bytes()) == FIRMWARE,
            "wrong virtual firmware")
    esp = application(data, args, span)
    trace = {x: name for x, name in points.items() if name not in ("DarwinEnter", "__start")}
    # Each eligible allocation is congruent to the kernel base modulo the L2
    # block size. Watch every possible entry rather than prescribing a location.
    for x in range(RAM_MIN, RAM_END-span+1, 1 << 25):
        trace[x + (args[1] % (1 << 25))] = "__start"
    results = {}
    for name in CASES:
        raw = console_test(name, esp, qemu, trace)
        marks = [trace.get(int(x, 16)) for x in re.findall(rb"\[[0-9a-f]+/([0-9a-f]+)/", raw)]
        if name != "manual":
            require(not marks, "unexpected kernel transfer")
            results[name] = "stock-selection-only"
            continue
        require(tuple(marks) == stages[1:], "unexpected EFI kernel execution path")
        pos = next(x for x, value in points.items() if value == "probe_return")
        values = re.findall(f"PC={pos:016x}".encode() + rb"\s+X00=([0-9a-f]{16})", raw)
        require(values == [b"0000000000000004"], "wrong firmware display report")
        results[name] = "xnu-kernel-panic"
    files = (BOARD/"O80Dual.h", BOARD/"O80Dual.c", HARNESS/"o80_efi.c", HARNESS/"o80_virt.h")
    return dict(sha256=FIRMWARE, menu=results, keys_injected_into_vm_only=True,
                readiness_masks=64, guest_efi_application=True, guest_exit_boot_services=True,
                verified_final_allocations=True, console_probe=4, guest_stages=stages[1:],
                hyperos_executed=False, macos_executed=False, persistent_writes=False,
                machine="virt", source_files={x.name: digest(x.read_bytes()) for x in files})
