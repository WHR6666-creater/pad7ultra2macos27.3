"""Read-only XNU lookup rules, x64 host only. No file arguments, valid synthetic trees only."""
from __future__ import annotations

import argparse
import ctypes as ct
from hashlib import sha1
import json
import os
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path

if __package__:
    from . import adt_projection as ap
else:
    import adt_projection as ap

ROOT, records, need = ap.bs.mu.ROOT, ap.records, ap.need
BUILD = ROOT/"build/adt-projection"
DARWIN = "e27fa7b0708023282b7bc9850e2b913efe96b51c"
XNU = "ac9718fb1af618d5ce8678d0dc6e8a58f252216f"
HEADER, CFILE = "pexpert/pexpert/device_tree.h", "pexpert/gen/device_tree.c"
D_FILE = "DarwinBootPkg/Driver/DarwinBoot.c"
D_SHA = "c69b5d21d7e0d837b1a74bd9c22ac71d473d4edf66b2e2cdb28a7784dc5a8ceb"
PIN = {HEADER: "4778156e16addc5cd631be849e6cb72c2eed7c6de6346e3638e5e5756a31e37c",
       CFILE: "8dccf6192ddaf4c77e504912a44883447a2eae23e3c7f149e0b0997042903614",
       "APPLE_LICENSE": "e5881019d8766c1e88a5fe1dbca4ba40c78011d41fcb18f6e9f50df60182685b"}
# One-based inclusive line spans. Preserve the upstream notices in both local excerpts.
EXCERPTS = {
    HEADER: ([(1, 27), (49, 90), (115, 116), (125, 130)],
             "391d01cd096c5e08f75eeab02ea39d129e6ef58f9095804e0b2257749dc9c468"),
    CFILE: ([(1, 30), (50, 53), (61, 85), (109, 230), (235, 245), (451, 491), (597, 632)],
            "ff211250bec267345d54c2909953ea3f68d0b26f788fa60f2601664f037ab6db"),
}


def pinned():
    """Only the two explicitly reviewed excerpts are compiled. DarwinBoot stays text-only."""
    darwin = ROOT/"refs/UniXNU/DarwinBoot"/DARWIN
    rows = json.loads((ROOT/"repo-lock.json").read_text("utf8"))
    rows += json.loads((ROOT/"reports/p1-lock.json").read_text("utf8"))
    need(any(row["slug"] == "UniXNU/DarwinBoot" and row["resolved_sha"] == DARWIN and
             row["files"].get(D_FILE) == D_SHA for row in rows), "E_ADT_DARWIN_LOCK")
    need(records.digest(records.read_bytes(darwin/D_FILE)) == D_SHA, "E_ADT_DARWIN_SOURCE")
    xnu = ROOT/"refs/apple-oss-distributions/xnu"/XNU
    lock = records.parse_json(records.read_bytes(ROOT/"reports/rehearsal/apple-oss-distributions--xnu.json"))
    need(lock["slug"] == "apple-oss-distributions/xnu" and lock["resolved_sha"] == XNU, "E_ADT_XNU")
    parts = {}
    for key, digest in PIN.items():
        raw = records.read_bytes(xnu/key)
        need(records.digest(raw) == lock["files"][key] == digest and
             sha1(b"blob %d\0" % len(raw)+raw).hexdigest() == lock["git_blob_ids"][key], "E_ADT_SOURCE")
        if key not in EXCERPTS:
            parts[key] = raw
            continue
        ranges, expected = EXCERPTS[key]
        text = raw.decode("utf8").splitlines()
        block = "".join("\n".join(text[a-1:b])+"\n" for a, b in ranges).encode("utf8")
        need(records.digest(block) == expected, "E_ADT_FRAGMENT")
        parts[key] = block
    return parts


PRELUDE = br"""
/* Private local compatibility wrapper for read-only, synthetic host examples. */
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <setjmp.h>
typedef uintptr_t vm_offset_t;
typedef size_t vm_size_t;
#define SECURITY_READ_ONLY_LATE(t) t
static jmp_buf *failure;
#define panic(...) longjmp(*failure,1)
static int os_add3_overflow(uintptr_t x, uintptr_t y, uintptr_t z, uintptr_t *out)
{
    if (y > UINTPTR_MAX-x || z > UINTPTR_MAX-(x+y)) return 1;
    *out=x+y+z;
    return 0;
}
"""
PROTOTYPE = br"""
_Static_assert(sizeof(DeviceTreeNode)==8 && sizeof(DeviceTreeNodeProperty)==36, "node ABI");
int SecureDTGetProperty(const DTEntry, const char *, void const **, unsigned int *);
"""
HARNESS = br"""
static int validate_chosen(const unsigned char *expected, const unsigned *lengths)
{
    static const char * const keys[6] = {
        "darwinboot-memory-size", "darwinboot-memory-floor", "darwinboot-memory-excluded",
        "darwinboot-memory-outside", "dram-base", "dram-size"
    };
    DTEntry node=NULL;
    unsigned i;
    if (SecureDTLookupEntry(NULL,"/chosen",&node)!=kSuccess) return 2;
    for (i=0; i<6; ++i) {
        const void *value=NULL;
        unsigned length=0;
        if (SecureDTGetProperty(node,keys[i],&value,&length)!=kSuccess ||
            !length || length>1024 || lengths[i]!=length ||
            memcmp(value,expected+i*1024U,length)!=0) return 3;
    }
    return 0;
}
__declspec(dllexport) int jh_adt_fixture(const unsigned char *tree, size_t size,
                                       const unsigned char *expected, const unsigned *lengths)
{
    jmp_buf local;
    int status;
    if (!tree || !expected || !lengths || !size || size>2097152 || size%4) return 1;
    failure=&local;
    if (setjmp(local)) status=4;
    else {
        SecureDTInit(tree,size);
        status=validate_chosen(expected,lengths);
    }
    DTInitialized=0;
    DTSize=0;
    DTRootNode=NULL;
    DTEnd=0;
    failure=NULL;
    return status;
}
"""
SCRIPT = r"""@echo off
setlocal
set "VSCMD_SKIP_SENDTELEMETRY=1"
call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 exit /b 1
cl.exe /nologo /std:c11 /utf-8 /MT /LD /W4 /WX /O2 lookup.c /link /INCREMENTAL:NO /OUT:lookup.dll
exit /b %ERRORLEVEL%
"""


def compile_host():
    parts = pinned()
    BUILD.mkdir(parents=True, exist_ok=True)
    (BUILD/"APPLE_LICENSE").write_bytes(parts["APPLE_LICENSE"])
    with TemporaryDirectory(prefix="local-", dir=BUILD) as scratch:
        temp = Path(scratch)
        (temp/"lookup.c").write_bytes(b"\n".join(
            (PRELUDE, parts[HEADER], PROTOTYPE, parts[CFILE], HARNESS)))
        (temp/"compile.cmd").write_text(SCRIPT, "ascii")
        env = dict(os.environ, TEMP=scratch, TMP=scratch)
        for key in ("CL", "_CL_", "LINK", "_LINK_"):
            env.pop(key, None)
        proc = subprocess.run(["cmd.exe", "/d", "/c", "compile.cmd"], env=env, cwd=temp,
                              timeout=60, capture_output=True)
        if proc.returncode:
            print((proc.stdout+proc.stderr).decode("utf8", "replace")[-1200:].replace(str(ROOT), "<project>"))
            raise ValueError("E_ADT_BUILD")
        os.replace(temp/"lookup.dll", BUILD/"lookup.dll")
    fn = ct.CDLL(str(BUILD/"lookup.dll")).jh_adt_fixture
    fn.argtypes = [ct.POINTER(ct.c_ubyte), ct.c_size_t, ct.POINTER(ct.c_ubyte), ct.POINTER(ct.c_uint)]
    fn.restype = ct.c_int
    return fn


def run():
    fn = compile_host()

    def check_valid_example(tree, expected):
        # Only ap.exercise produces the examples passed here, after project() succeeds.
        need(len(expected) == 6 and all(1 <= len(v) <= 1024 for v in expected), "E_ADT_VALUES")
        source = (ct.c_ubyte*len(tree)).from_buffer_copy(tree)
        values = (ct.c_ubyte*6144).from_buffer_copy(b"".join(v.ljust(1024, b"\0") for v in expected))
        sizes = (ct.c_uint*6)(*(len(v) for v in expected))
        need(fn(source, len(tree), values, sizes) == 0 and bytes(source) == tree, "E_ADT_XNU_LOOKUP")

    report = ap.exercise(check_valid_example)
    return dict(**report, xnu_revision=XNU, darwin_revision=DARWIN, darwin_compiled=False,
                full_kernel_compiled=False, executed_target_code=False, host="windows-x64-msvc",
                xnu_files=PIN, darwin_text_sha256=D_SHA, differences=0,
                selected_sha256={k: v[1] for k, v in EXCERPTS.items()},
                verified_values=6*report["valid_comparisons"])


def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    return ap.publish("native", run)


if __name__ == "__main__":
    raise SystemExit(main())
