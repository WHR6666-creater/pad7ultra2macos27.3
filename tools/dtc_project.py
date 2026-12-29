"""Build only the pinned full host DTC in this project. No network, installation or device I/O."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import dtc_project_sources as source, zig_portable as zig
from tools.dtc_project_sources import BUILD, DTC, ROOT, REPORT, check, guarded, save, sha

MSVC = Path(r"C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Tools\MSVC\14.41.34120")
SDK = Path(r"C:\Program Files (x86)\Windows Kits\10")
SDKVER = "10.0.22621.0"
LINK = MSVC / "bin/Hostx64/x64/link.exe"
HOST = ROOT / "tests/native"
PROGRAM = BUILD / "dtc.exe"
UNITS = ("dtc", "flattree", "fstree", "data", "livetree", "treesource", "srcpos", "checks",
         "util", "dtc-lexer.lex", "dtc-parser.tab")
SHIPPED = ("dtc-lexer.lex.c", "dtc-parser.tab.c", "dtc-parser.tab.h")


def local(name):
    return guarded(BUILD / name, BUILD)


def verify_compiler():
    # Check the existing signed archive and compare the installed frontend + builtin headers byte for byte.
    zig.verify()
    selected = set()
    with zipfile.ZipFile(zig.ARCHIVE) as archive:
        for f in archive.infolist():
            if f.is_dir() or (f.filename != zig.NAME + "/zig.exe" and
                              not f.filename.startswith(zig.NAME + "/lib/include/")):
                continue
            path = zig.HOME / f.filename
            zig.check_dir(path)
            check(path.read_bytes() == archive.read(f), "compiler input differs from verified archive")
            selected.add(path)
    actual = {p for p in (zig.PROGRAM.parent / "lib/include").rglob("*") if p.is_file()}
    check(selected == actual | {zig.PROGRAM}, "unexpected compiler header")
    check(LINK.is_file() and (SDK / "Include" / SDKVER / "ucrt/stdlib.h").is_file(), "MSVC dependency")


def environment():
    # Keep PATH unchanged. Isolate compiler caches and discard implicit compile/link argument variables.
    env = {k: v for k, v in os.environ.items() if k.upper() not in {
        "CFLAGS", "CPPFLAGS", "C_INCLUDE_PATH", "CPATH", "CPLUS_INCLUDE_PATH", "INCLUDE",
        "LIB", "LIBPATH", "CL", "_CL_", "LINK", "_LINK_", "LDFLAGS", "ZIG_CC_FLAGS"}}
    for name in ("temp", "cache-local", "cache-global"):
        local(name).mkdir(parents=True, exist_ok=True)
    env.update(TMP=str(local("temp")), TEMP=str(local("temp")), TMPDIR=str(local("temp")),
               ZIG_GLOBAL_CACHE_DIR=str(local("cache-global")), ZIG_LOCAL_CACHE_DIR=str(local("cache-local")),
               ZIG_LIB_DIR=str(zig.PROGRAM.parent / "lib"))
    return env


def run(args, env):
    cmd = [str(a) for a in args]
    proc = subprocess.run(cmd, cwd=BUILD, env=env, capture_output=True, timeout=120)
    if proc.returncode:
        msg = (proc.stderr + proc.stdout).decode("utf8", "replace")
        print(msg.replace(str(ROOT), "<project>")[:3500], file=sys.stderr)
        raise ValueError("host tool failed: " + Path(cmd[0]).name)
    return proc


def prepare():
    make = (DTC / "Makefile").read_text("utf8").replace("\\\n", " ")
    units = [name for line in make.splitlines() if line.startswith("dtc-objs")
             for name in re.findall(r"([\w.-]+)\.o\b", line)]
    check(tuple(units) == UNITS, "upstream object inventory")
    local("frontend").mkdir(parents=True, exist_ok=True)
    util = (DTC / "util.h").read_text("utf8")
    declaration = "static inline void NORETURN PRINTF(1, 2) die(const char *str, ...)"
    check(declaration in util and util.split(declaration, 1)[1].split("\n}", 1)[0].rstrip().endswith("exit(1);"),
          "upstream die() declaration or non-return contract changed")
    for name in SHIPPED:
        data = (DTC / (name + "_shipped")).read_bytes()
        copy = local("frontend/" + name)
        if not copy.exists():
            with copy.open("xb") as stream:
                stream.write(data)
        check(copy.read_bytes() == data, "shipped frontend changed")
    local("include").mkdir(parents=True, exist_ok=True)
    for name in ("getopt.h", "dirent.h", "unistd.h"):
        local("include/" + name).write_bytes(b'#include "dtc_windows.h"\n')
    check({p.name for p in local("frontend").iterdir()} == set(SHIPPED), "unexpected generated input")
    check({p.name for p in local("include").iterdir()} == {"getopt.h", "dirent.h", "unistd.h"},
          "unexpected platform header")
    for name in ("dtc_windows.h", "dtc_windows.c"):
        check((HOST / name).resolve() == (HOST / name).absolute(), "host source link")
    local("obj").mkdir(parents=True, exist_ok=True)


def build():
    record = source.verify()
    verify_compiler()
    env = environment()
    prepare()
    check(run([zig.PROGRAM, "version"], env).stdout.decode("ascii").strip() == zig.VERSION,
          "compiler version mismatch")
    inc = SDK / "Include" / SDKVER
    lib = SDK / "Lib" / SDKVER
    flags = ["cc", "-target", "x86_64-windows-msvc", "-std=gnu11", "-O2", "-fcommon",
             "-D_MT", "-D_CRT_SECURE_NO_WARNINGS", "-D_CRT_NONSTDC_NO_DEPRECATE",
             "-Werror=implicit-function-declaration", "-Werror=incompatible-pointer-types",
             "-nostdinc", "-I", local("include"), "-I", local("frontend"), "-I", DTC,
             "-I", DTC / "libfdt", "-I", HOST, "-isystem", zig.PROGRAM.parent / "lib/include",
             "-isystem", MSVC / "include", "-isystem", inc / "ucrt", "-isystem", inc / "shared",
             "-isystem", inc / "um"]
    objects = {}
    warnings = {}
    for unit in (*UNITS, "dtc_windows"):
        path = HOST if unit == "dtc_windows" else local("frontend") if unit + ".c" in SHIPPED else DTC
        dest = local("obj/" + unit + ".obj")
        print("Compiling", unit, flush=True)
        warn = ["-Wall", "-Wextra", "-Werror"] if unit == "dtc_windows" else ["-DDTC_UPSTREAM_C", "-Werror"]
        proc = run([zig.PROGRAM, *flags, *warn, "-c", path / (unit + ".c"), "-o", dest], env)
        if proc.stderr:
            warnings[unit] = proc.stderr.decode("utf8", "replace").replace(str(ROOT), "<project>")[:2000]
        objects[unit] = sha(dest.read_bytes())
    link = [LINK, "/NOLOGO", "/MACHINE:X64", "/SUBSYSTEM:CONSOLE", "/INCREMENTAL:NO", "/Brepro",
            "/INCLUDE:dtc_stream_init", "/LIBPATH:" + str(MSVC / "lib/x64"),
            "/LIBPATH:" + str(lib / "ucrt/x64"), "/LIBPATH:" + str(lib / "um/x64"),
            "/OUT:" + str(local("dtc.exe")), *[local("obj/" + k + ".obj") for k in objects],
            "libcmt.lib", "libvcruntime.lib", "libucrt.lib", "kernel32.lib"]
    linked = run(link, env)
    if linked.stdout or linked.stderr:
        warnings["link"] = (linked.stdout + linked.stderr).decode("utf8", "replace")[:1000]
    check(source.verify() == record, "input drift while compiling")
    result = {"source_revision": source.REV, "source_manifest_sha256": sha((REPORT / "sources.json").read_bytes()),
              "compiler": "Zig " + zig.VERSION, "compiler_archive_sha256": zig.SHA,
              "msvc": MSVC.name, "sdk": SDKVER, "target": "x86_64-windows-msvc",
              "upstream_units": list(UNITS), "original_frontend": list(SHIPPED),
              "object_sha256": objects, "host_sources": {name: sha((HOST / name).read_bytes())
                    for name in ("dtc_windows.h", "dtc_windows.c")},
              "warnings": warnings, "binary_sha256": sha(PROGRAM.read_bytes()),
              "program": PROGRAM.relative_to(ROOT).as_posix(), "compiled": True, "installed": False,
              "device_accessed": False, "upstream_scripts_executed": False, "synthetic_only": True}
    save("build", result)
    return result


if __name__ == "__main__":
    check(len(sys.argv) == 1, "no external build arguments")
    try:
        done = build()
    except Exception:
        save("build", {"compiled": False, "installed": False, "device_accessed": False})
        raise
    print("Built", done["program"], done["binary_sha256"], "warnings in", list(done["warnings"]))
