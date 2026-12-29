"""Validate the published host link evidence. Optionally reread a local, unstripped image."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

if __package__:
    from .macho import audit_kernel, check
    from .pins import load_pins
else:
    from macho import audit_kernel, check
    from pins import load_pins

# Inside the Linux build namespace /local is deliberately shallow. The audit
# calls identities() with explicit mounted paths. The public CLI runs in-tree.
ROOT = Path(__file__).resolve().parent.parent.parent
BOARD = ROOT / "boards/jinghu/host-26C62"
REPORT = ROOT / "reports/xnu-host/link.json"
SERIES_TREE = "91600fb34371b8b7648327698bae9dd6c099b181"
TOOL_FILES = (
    "audit.py", "board_objects.py", "compiler.py", "compiler_check.py", "elf_host.py", "evidence.py",
    "host_tools.py", "iig_audit.py", "link.py", "linux_matrix.py", "macho.py",
    "pins.py", "run.py", "sources.lock", "stage.py", "target.py",
)
LIBS = {"libArmCpu.a": 1, "libArmDTPlatform.a": 1, "libpthread_kernel.a": 4,
        "libJinghuBoard.a": 24, "libcc_kext.a": 6, "libfirehose_kernel.a": 1}
NEGATIVE = ["file-type", "cpu-subtype", "undefined-flag", "truncated", "thread-pc", "wrong-export"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identities(tools, board):
    values = {"tools/xnu_host/" + name: digest(tools / name) for name in TOOL_FILES}
    for path in sorted(board.rglob("*")):
        if path.is_file():
            check(path.resolve() == path, "unexpected linked input")
            values["boards/jinghu/host-26C62/" + path.relative_to(board).as_posix()] = digest(path)
    return values


def fingerprint(value):
    check(isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value), "bad SHA-256")


def scope(record):
    check(record["example"] is True and record["real_memory_bytes"] is None,
          "unverified memory or missing guard")
    for k in ("prelinked", "bootable", "target_executed", "device_accessed", "device_verified",
              "userspace_abi_verified"):
        check(record[k] is False, "host scope violated: " + k)
    check(record["os_profile"] == "macos-27.3-26C62" and record["board"] == "jinghu",
          "profile mismatch")
    check(record["triple"] == "arm64e-apple-ios27.0" and record["target_define"] == "XNU_TARGET_OS_OSX"
          and record["xnu_source"] == "12377.121.6" and record["darwin"] == "25.5.0",
          "inconsistent source or ABI")
    check(record["page_shift"] == 14, "page shift")


def verify(record, kernel=None):
    scope(record)
    check(record["result"] == "host-linked" and record["schema"] == 1, "incomplete link")
    check(record["source_commits"] == {k: pin[1] for k, pin in load_pins().items()}, "source pins")
    check(record["build_inputs"] == identities(Path(__file__).resolve().parent, BOARD), "build recipe drift")
    files = {f.relative_to(ROOT / "drivers").as_posix(): digest(f)
             for f in (ROOT / "drivers").glob("*/*") if f.suffix in (".c", ".h")}
    check(len(files) == 48 and files == record["board_sources"], "driver input drift")
    check(record["patch_count"] == 65 and record["patched_tree"] == SERIES_TREE, "patch series")
    check(record["prepared_tree"] == "7fcc8847977f82c1544c902df73962f0e37d61b5", "Linux tree")
    check(record["kernel_objects"] == 1088 and record["extra_objects"] == 4
          and record["languages"] == {"c": 931, "c++": 129, "assembler-with-cpp": 28}, "object coverage")
    check({name: item["members"] for name, item in record["libraries"].items()} == LIBS, "archive count")
    for archive in record["libraries"].values():
        fingerprint(archive["sha256"])
    for field in ("bootstrap_sha256", "link_map_sha256", "compiler_sha256"):
        fingerprint(record[field])
    image = record["kernel"]
    fingerprint(image["sha256"])
    check(image["sha256"] != record["bootstrap_sha256"], "stale first pass")
    check(type(image["undefined"]) is int and type(record["llvm_undefined"]) is int and
          image["flags_noundefs"] is True and image["undefined"] == record["llvm_undefined"] == 0,
          "unresolved symbols")
    check(image["arch"] == "arm64e" and image["kind"] == "MH_EXECUTE" and image["platform"] == "iOS"
          and image["minimum"] == "27.0" and image["sdk_field"] == 27 << 16, "Mach-O ABI")
    check(image["entry_symbol"] == "__start" and image["entry_section"] == "__TEXT_EXEC,__text"
          and int(image["entry"], 16) > 0 and image["thread_starts_bytes"] >= 4, "entry point")
    check(image["api_symbols"] == record["board_symbols_in_link_map"] == 46, "board API incomplete")
    check(record["rejection_tests"] == NEGATIVE, "negative controls")
    iig = record["interfaces"]
    check(iig["reference_matches"] == iig["input_control_matches"] == 213
          and iig["target_matches"] == 210 and iig["target_xcode_equivalence"] is None
          and iig["target_contract"] == "checked" and iig["changed_outputs"] ==
          ["IOUserServer.h", "IOUserServer.iig.cpp", "IOUserServer.edits"], "interface baseline")
    replay = record["host_replay"]
    check(replay["synthetic"] is True and replay["target_execution"] is False
          and replay["called"] == 46 and replay["calls_per_build"] == 127767
          and replay["mismatches"] == 0 and replay["compilers"] == ["gcc", "clang-18"], "Linux replay")
    windows = json.loads((ROOT / "reports/host-board/matrix.json").read_bytes())
    comparison = {"calls": windows["calls_by_name"], "comparisons": windows["checks_per_build"]}
    check(hashlib.sha256(json.dumps(comparison, sort_keys=True).encode()).hexdigest()
          == replay["result_sha256"], "cross-host result mismatch")
    if kernel is not None:
        check(kernel.is_file() and kernel.stat().st_size == image["bytes"] <= 128 * 1024 * 1024,
              "unexpected image size")
        api = (BOARD / "exports.txt").read_text("ascii").splitlines()
        check(audit_kernel(kernel.read_bytes(), api) == image, "different kernel")
    return image["sha256"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=REPORT)
    parser.add_argument("--kernel", type=Path)
    parser.add_argument("--require-boot", action="store_true")
    args = parser.parse_args()
    try:
        identity = verify(json.loads(args.report.read_bytes()), args.kernel)
        print("Verified", "local image and" if args.kernel else "published", "host evidence", identity)
        print("Kernel execution, prelink, device boot and hardware remain unverified.")
        return 2 if args.require_boot else 0
    except (KeyError, TypeError, ValueError, OSError, AttributeError) as exc:
        print("Evidence rejected:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
