"""Target compiler canaries. No target-side code is run."""
from pathlib import Path
import re
import subprocess
import tempfile

from macho import audit_object, check

CC = "/opt/unixnu-linux/llvm/bin/clang"
FLAGS = [CC, "-target", "arm64e-apple-ios27.0", "-ffreestanding", "-mkernel",
         "-fptrauth-function-pointer-type-discrimination", "-O2", "-Werror"]
TYPES = r'''
struct A { unsigned long word; void *pointer; };
struct B { long word; const int *value; };
struct C { void *pointer; long word; };
#ifndef __cplusplus
#define static_assert _Static_assert
#endif
static_assert(__builtin_xnu_types_compatible(struct A, struct B), "compatible");
static_assert(!__builtin_xnu_types_compatible(struct B, struct C), "incompatible");
static_assert(__builtin_xnu_type_summary(struct A) == 6, "data + pointer");
static_assert(__builtin_strcmp(__builtin_xnu_type_signature(struct A), "21") == 0, "layout");
'''
POINTERS = r'''
#include <ptrauth.h>
struct Cell {
    void * __ptrauth(ptrauth_key_process_independent_data,1,7,"authenticates-null-values") value;
};
void store(struct Cell *s) { s->value = 0; }
void *readback(struct Cell *s) { return s->value; }
'''


def main():
    with tempfile.TemporaryDirectory() as out:
        obj = Path(out, "sample.o")
        for lang in ("c", "c++"):
            subprocess.run([*FLAGS, "-x", lang, "-c", "-", "-o", obj], text=True,
                           input=TYPES, check=True)
            audit_object(obj.read_bytes())
        asm = subprocess.check_output([*FLAGS, "-x", "c", "-S", "-", "-o", "-"],
                                      text=True, input=POINTERS)
        store, load = asm.split("_readback:", 1)
        check(re.search(r"\bpacda\b", store) and re.search(r"\bautda\b", load),
              "missing pointer authentication")
        invalid = POINTERS.replace("authenticates-null-values", "unknown-qualifier")
        bad = subprocess.run([*FLAGS, "-x", "c", "-fsyntax-only", "-"], input=invalid,
                             text=True, capture_output=True)
        check(bad.returncode == 1 and "error:" in bad.stderr, "invalid qualifier accepted")
        print("C/C++ XNU traits, arm64e output, pointer authentication and negative control passed")


if __name__ == "__main__":
    main()
