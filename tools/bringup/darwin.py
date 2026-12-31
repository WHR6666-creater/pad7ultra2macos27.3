"""Offline checks against pinned DarwinBoot C sources and the XNU arm64 ABI.

Run through the isolated Linux runner. No UEFI services are provided.
"""
from __future__ import annotations

import ast
import ctypes as c
from pathlib import Path
import re
import subprocess
import sys

from . import sources
from .restore import require
from ..xnu_host import macho

TRIALS = {"adt-window": 0, "kernel-parser": 0, "loader-inputs": 4,
          "memory-outside": 2, "memory-window": 2, "packed-ramdisk": 0}
KERNEL_TEST = "Test/test-kernel-parser.py"
LOADER = "DarwinBootPkg/Driver/DarwinBoot.c"
CC = "/opt/unixnu-linux/llvm/bin/clang"
U64 = c.c_uint64
FIELDS = (
    ("Revision", "Revision", 0, 2), ("Version", "Version", 2, 2),
    ("VirtualBase", "virtBase", 8, 8), ("PhysicalBase", "physBase", 16, 8),
    ("MemorySize", "memSize", 24, 8), ("TopOfKernelData", "topOfKernelData", 32, 8),
    ("Video", "Video", 40, 48), ("MachineType", "machineType", 88, 4),
    ("DeviceTree", "deviceTreeP", 96, 8), ("DeviceTreeLength", "deviceTreeLength", 104, 4),
    ("CommandLine", "CommandLine", 108, 1024), ("BootFlags", "bootFlags", 1136, 8),
    ("MemorySizeActual", "memSizeActual", 1144, 8),
)


def batch_source(name, text):
    """Host wrappers use memcpy with deliberately unaligned inputs.

    Replace only the pointer type of their memcpy shims, never a production
    declaration, a check, a sanitizer switch, or an assertion.
    """
    pattern = (r"(?m)^(static (?:void|UINT(?:16|32|64)) (?:Read|Write)Unaligned(?:16|32|64)"
               r"\((?:const )?)UINT(?:16|32|64) \*p(?=[^\n]*\bmemcpy\()")
    patched, count = re.subn(pattern, r"\1void *p", text)
    require(count == TRIALS[name], "unexpected unaligned helper count")
    return patched


def exercise_upstream(files, folder, kernel):
    """Run only the pinned host test harnesses, in a directory of verified copies."""
    folder.mkdir()
    for name, text in files.items():
        dst = folder / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if name.startswith("Test/test-"):
            text = batch_source(Path(name).stem[5:], text)
        dst.write_text(text, encoding="utf-8")
    entry = (
        'import ctypes,runpy,sys\n'
        'ctypes.CDLL("libubsan.so.1",mode=ctypes.RTLD_GLOBAL)\n'
        'sys.argv=sys.argv[1:]\n'
        'runpy.run_path(sys.argv[0],run_name="__main__")'
    )
    for name in TRIALS:
        args = [sys.executable, "-B", "-c", entry, "test-" + name + ".py"]
        if name == "kernel-parser":
            args.append(str(kernel))
        run = subprocess.run(args, check=True, cwd=folder / "Test", text=True,
                             stdout=subprocess.PIPE, timeout=120)
        require("PASS:" in run.stdout and (name != "kernel-parser" or
                "PASS: actual kernel " in run.stdout), "upstream harness incomplete")
    return dict(suites=sorted(TRIALS), host_unaligned_prototypes=sum(TRIALS.values()),
                changed_production_files=0, random_maps=800+600+1200, parser_accepted_link=True)


def declarations(uefi):
    t = "DARWIN_BOOT_ARGS" if uefi else "boot_args"
    includes = ('#include <Uefi.h>\n#include "BootArgs.h"\n' if uefi else
                '#include <stdbool.h>\n#include <mach/boolean.h>\n'
                '#include <mach/machine/vm_types.h>\n#include <pexpert/arm64/boot.h>\n')
    code = '#include <stddef.h>\n#include <stdint.h>\n' + includes
    code += f'_Static_assert(sizeof({t}) == 1152 && _Alignof({t}) == 8, "frame");\n'
    for loader, kernel, offset, width in FIELDS:
        key = loader if uefi else kernel
        code += (f'_Static_assert(offsetof({t},{key}) == {offset} && '
                 f'sizeof((({t}*)0)->{key}) == {width}, "{key}");\n')
    if uefi:
        code += ('_Static_assert(sizeof(EFI_MEMORY_DESCRIPTOR)==40 && '
                 'offsetof(EFI_MEMORY_DESCRIPTOR,PhysicalStart)==8 && '
                 'offsetof(EFI_MEMORY_DESCRIPTOR,VirtualStart)==16 && '
                 'offsetof(EFI_MEMORY_DESCRIPTOR,NumberOfPages)==24 && '
                 'offsetof(EFI_MEMORY_DESCRIPTOR,Attribute)==32,"EFI map");\n'
                 '_Static_assert(EfiLoaderCode==1 && EfiConventionalMemory==7 && '
                 'EFI_MEMORY_WB==8 && EFI_MEMORY_DESCRIPTOR_VERSION==1,"EFI ABI");\n'
                 '_Static_assert(EFI_INVALID_PARAMETER==0x8000000000000002ULL && '
                 'EFI_BUFFER_TOO_SMALL==0x8000000000000005ULL,"status");\n')
    else:
        code += ('_Static_assert(kBootArgsRevision2==2 && kBootArgsVersion2==2,"revision");\n'
                 '_Static_assert(offsetof(Boot_Video,v_depth)==40,"video");\n')
    return code


def check_abi(verified_folder):
    sources.load(Path("/xnu/pexpert/pexpert/arm64/boot.h"), sources.XNU_HEADER)
    resource = subprocess.check_output([CC, "-print-resource-dir"], text=True).strip()
    for side, target, inc in (
        (True, "aarch64-pc-windows-msvc", ["/mu/AArch64", "/mu", str(verified_folder / "DarwinBootPkg/Driver")]),
        (False, "arm64e-apple-ios27.0", ["/xnu/pexpert", "/sdk/usr/include", "/xnu/bsd"]),
    ):
        args = [CC, "-target", target, "-std=c11", "-ffreestanding", "-Werror", "-nostdinc",
                "-isystem", resource+"/include"]
        for path in inc:
            args.extend(["-isystem", path])
        subprocess.run([*args, "-fsyntax-only", "-x", "c", "-"], text=True, input=declarations(side),
                       check=True, timeout=30)
    return dict(boot_args=1152, alignment=8, fields=len(FIELDS), efi_header_bytes=40,
                xnu_header_sha256=sources.XNU_HEADER, compiled_separately=True)


def image_geometry(data):
    digest = macho.audit_kernel(data)
    segs, sections = macho.parse_segments(data, macho.commands(data, macho.MH_EXECUTE))
    ordered = sorted((a, b) for a, b, *_ in segs.values() if b > a)
    require(len(ordered) <= 64 and all(x[1] <= y[0] for x, y in zip(ordered, ordered[1:])),
            "overlapping kernel segments")
    lo, hi = ordered[0][0], ordered[-1][1]
    require(lo % 16384 == 0 and 0 < hi-lo <= 254 << 20, "kernel placement")
    text = sections["__TEXT_EXEC", "__text"]
    return (lo, hi, int(digest["entry"], 16), text[0], text[1])


def section(text, start, end):
    require(text.count(start) == 1, "nonunique production scope")
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


def scatter_source(files):
    """Compile the original segment copy / BootArgs block, independent of real EFI services.

    In the host shim Address points at an aligned private buffer. Rebase just
    the two host physical fields after the copy. DeviceTree is already virtual.
    The caller checks the entire resulting buffer, including zero-fill.
    """
    driver = files[LOADER]
    types = files["DarwinBootPkg/Driver/BootArgs.h"]
    checks = types[types.index("typedef struct {"):types.index("#endif")]
    start = "  ZeroMem ((VOID *)(UINTN)Address, (UINTN)Used);"
    stop = "  CopyMem ((VOID *)(UINTN)TreeAddress, Tree, TreeSize);"
    require(driver.count(stop) == 1, "copy block end")
    copy = section(driver, start, stop) + stop
    return r"""
typedef uint16_t UINT16;
typedef char CHAR8;
#define OFFSET_OF(t, m) offsetof(t, m)
#define STATIC_ASSERT _Static_assert
#define CopyMem(d,s,n) memcpy(d,s,n)
""" + checks + r"""
int replay_scatter(void *out, UINTN size, const UINT8 *Image, UINTN n,
                   const void *Tree, UINTN TreeSize, const UINT64 video_input[6],
                   const char *command, UINT64 guest, UINT64 WindowSize) {
    UINT64 Address = (UINTN)out;
    UINTN Index;
    KERNEL Kernel = {0}; LAYOUT Layout = {0};
    CHAR8 CommandLine[1024] = {0};
    UINT64 Video[6];
    DARWIN_BOOT_ARGS *Args;
    if (!size || !TreeSize || TreeSize > (1u << 20) || !out || !Image || !Tree || !video_input ||
        !command || strlen(command) >= sizeof(CommandLine) || (Address & (SIZE_16KB-1)) ||
        size > WINDOW_SIZE || Address > MAX_UINT64 - size || guest > MAX_UINT64 - WindowSize ||
        size > WindowSize || n > WINDOW_SIZE) return 1;
    if (ParseKernel(Image, n, &Kernel) != EFI_SUCCESS || Kernel.Base >= Kernel.End ||
        Kernel.End - Kernel.Base > size || Kernel.Base > MAX_UINT64 - size) return 2;
    PlaceImage(Address, &Kernel, TreeSize, 0, 0, 0, 0, &Layout);
    UINT64 ArgsAddress = Layout.Args, TreeAddress = Layout.Tree, Used = Layout.Used;
    if (Used != size || ArgsAddress < Address || ArgsAddress > Address + size - sizeof(*Args) ||
        TreeSize > size || TreeAddress < ArgsAddress + sizeof(*Args) ||
        TreeAddress > Address + size - TreeSize) return 3;
    for (Index = 0; Index < Kernel.Count; Index++) {
        SEGMENT s = Kernel.Segments[Index];
        if (!s.FileSize) continue;
        if (s.FileSize > n || s.FileOffset > n - s.FileSize || s.Address < Kernel.Base ||
            s.FileSize > Kernel.End - Kernel.Base || s.Address > Kernel.End - s.FileSize) return 4;
    }
    memcpy(CommandLine, command, strlen(command));
    memcpy(Video, video_input, sizeof(Video));
""" + copy + r"""
    if (Args->PhysicalBase != Address || Args->TopOfKernelData != Address + size) return 5;
    Args->PhysicalBase = guest;
    Args->TopOfKernelData = guest + size;
    return 0;
}
"""


def oracle(files, work):
    """Compile the actual ParseKernel and PlaceImage functions with the upstream test types."""
    tree = ast.parse(files[KERNEL_TEST])
    nodes = [x for x in tree.body if isinstance(x, ast.Assign) and isinstance(x.targets[0], ast.Name)
             and x.targets[0].id == "preamble"]
    require(len(nodes) == 1, "parser test preamble")
    body = files[LOADER]
    abi = body[body.index("typedef struct {"):body.index("STATIC EFI_HANDLE")]
    parser = section(body, "STATIC\nEFI_STATUS\nParseKernelHeader", "STATIC\nBOOLEAN\nAdtNode")
    place = section(body, "STATIC\nVOID\nPlaceImage", "\n}\n") + "\n}\n"
    bridge = r"""
#define VOID void
#define SIZE_16KB 16384ULL
#define ALIGN_VALUE(x,a) (((x)+(a)-1) & ~((a)-1))
"""
    probe = r"""
int geometry(const UINT8 *data, UINTN length, UINT64 *values) {
    KERNEL k;
    if (ParseKernel(data, length, &k) != EFI_SUCCESS) return 1;
    values[0] = k.Base; values[1] = k.End; values[2] = k.Entry;
    return 0;
}
void place_image(UINT64 base, UINT64 end, UINT64 load, UINTN tree,
                 const UINT64 *sizes, UINT64 *offsets) {
    KERNEL k = {0}; LAYOUT l = {0};
    k.Base = base; k.End = end;
    PlaceImage(load, &k, tree, sizes[0], sizes[1], sizes[2], sizes[3], &l);
    offsets[0] = l.Args-load; offsets[1] = l.Tree-load; offsets[2] = l.Used;
}
"""
    code = ast.literal_eval(nodes[0].value) + bridge + abi + parser + place + probe + scatter_source(files)
    lib = work / "darwin-geometry.so"
    subprocess.run(["clang", "-Wall", "-Wextra", "-Werror", "-O2", "-fPIC", "-shared",
                    "-fsanitize=undefined", "-fno-sanitize-recover=all", "-fno-sanitize-link-runtime",
                    "-x", "c", "-", "-lubsan", "-o", str(lib)], input=code, text=True,
                   check=True, timeout=60)
    dll = c.CDLL(str(lib))
    dll.geometry.argtypes = [c.c_char_p, c.c_size_t, c.POINTER(U64)]
    dll.geometry.restype = c.c_int
    dll.place_image.argtypes = [U64, U64, U64, U64, c.POINTER(U64), c.POINTER(U64)]
    dll.place_image.restype = None
    dll.replay_scatter.argtypes = [c.c_void_p, c.c_size_t, c.c_char_p, c.c_size_t, c.c_char_p,
                                   c.c_size_t, c.POINTER(U64), c.c_char_p, U64, U64]
    dll.replay_scatter.restype = c.c_int
    return dll


def check_protocol(core, work):
    root = "package/UniXNUPkg/"
    text = core[root + "Library/UniXNULib/Boot.c"]
    run_xnu = section(text, "STATIC\nEFI_STATUS\nRunXnu (", "\nEFI_STATUS\nUniXNUBootEntry (")
    (work / "RunXnu.test.inc").write_text(run_xnu, "utf-8")
    inc = work / "Protocol"
    inc.mkdir()
    (inc / "UniXNULoader.h").write_text(core[root+"Include/Protocol/UniXNULoader.h"], "utf-8")
    src = sources.PROJECT / "tests/native/o80_protocol.c"
    for native in (False, True):
        args = ["clang", "-std=c11", "-fshort-wchar", "-O2", "-Werror", "-Wall", "-Wextra",
                "-I", str(work), "-isystem", "/mu/X64" if native else "/mu/AArch64", "-isystem", "/mu"]
        if native:
            args += ["-DO80_HOST_MAIN", "-fsanitize=undefined", "-fno-sanitize-recover=all",
                     "-fno-sanitize-link-runtime", str(src), "-lubsan", "-o", str(work/"request")]
        else:
            args += ["-target", "aarch64-pc-windows-msvc", "-ffreestanding", "-mgeneral-regs-only",
                     "-c", str(src), "-o", str(work/"request.obj")]
        subprocess.run(args, check=True, timeout=60)
    subprocess.run([str(work/"request")], check=True, timeout=10)
    return dict(request=72, test_cases=9, production_run_xnu=True, boot_services="synthetic",
                native="x86_64", object_target="aarch64-pc-windows-msvc")
