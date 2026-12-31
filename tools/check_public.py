"""Verify an exported source snapshot. No network, device, Git or compiler access.

Expected hashes are a consistency check. Authenticate the Git commit separately.
--test runs the published Python test suite in a disposable subdirectory.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_DIRS = {"tools", "tests", "boards", "drivers", "fixtures", "docs", "reports"}
TOP = {
    "README.md",
    "LICENSE",
    "AI-POLICY.md",
    "THIRD_PARTY_NOTICES.md",
    "repo-lock.json",
    ".gitignore",
    ".gitattributes",
}
COPY = {"tools", "tests", "boards", "drivers", "fixtures"}
EXTRA = {"repo-lock.json", "reports/platform.json", "reports/memory/source-delta.json",
         "reports/xnu-host/link.json"}
EXTRA.update("reports/bringup/" + name + ".json" for name in
             ("kernel", "repeat", "matrix", "prelink", "extended-prelink", "restore", "bundles", "route",
              "direction", "heads", "firstboot", "dual", "provider"))


def exact_file(root: Path, name: str) -> Path:
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_./@+-]+", name):
        raise ValueError("invalid path")
    rel = PurePosixPath(name)
    if (
        rel.is_absolute()
        or rel.as_posix() != name
        or not rel.parts
        or any(segment.lower() in ("..", ".git", "private") for segment in rel.parts)
        or (rel.parts[0] not in PUBLIC_DIRS and name not in TOP)
    ):
        raise ValueError("outside public inputs")
    f = root.joinpath(*rel.parts)
    if f.resolve() != f or not f.is_file() or f.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("missing, linked or oversized input: " + name)
    return f


def inspect(root=ROOT):
    report = json.loads(exact_file(root, "reports/delivery.json").read_bytes())
    if report.get("status") != "host-verified" or any(
        report.get(key) is not False for key in ("bootable", "device_accessed", "device_verified")
    ):
        raise ValueError("expected the published offline snapshot")
    rows = {}
    for group in ("source_sha256", "evidence_sha256"):
        for name, expected in report[group].items():
            if name in rows or not re.fullmatch("[0-9a-f]{64}", expected):
                raise ValueError("invalid manifest entry")
            data = exact_file(root, name).read_bytes()
            if sha256(data).hexdigest() != expected:
                raise ValueError("different bytes: " + name)
            rows[name] = data
    required = (
        TOP
        | EXTRA
        | {
            "fixtures/repositories.json",
            "tools/check_public.py",
            "tests/test_catalog.py",
            "tools/xnu_host/evidence.py",
            "tools/xnu_host/sources.lock",
            "tests/test_xnu_linux.py",
            "reports/xnu-host/link.json",
            "reports/xnu-host/repeat.json",
            "tools/bringup/evidence.py",
            "tools/bringup/sources.lock.json",
            "tests/test_bringup.py",
            "tests/native/o80_transfer.c",
            "tests/native/o80_energy.c",
            "tests/native/o80_media.c",
            "tests/native/o80_dual.c",
            "tests/native/o80_efi.c",
            "tests/native/o80_virt.h",
            "tests/test_o80_system.py",
            "tools/bringup/o80.lock.json",
            "tools/bringup/firstboot.py",
            "tools/bringup/virtual_efi.py",
            "tools/bringup/experience.py",
            "tools/bringup/provider.py",
            "tools/bringup/dual.py",
            "boards/jinghu/bringup/O80Dual.c",
            "boards/jinghu/bringup/O80Startup.c",
            "boards/jinghu/bringup/O80Panel.c",
            "boards/jinghu/bringup/O80Color.c",
            "boards/jinghu/bringup/O80Light.c",
            "boards/jinghu/bringup/O80Speakers.c",
            "boards/jinghu/bringup/O80Quiet.c",
            "tests/test_o80_capacity.py",
            "tests/test_o80_efficiency.py",
            "tools/bringup/capacity.py",
            "tools/bringup/qualification.py",
            "tools/energy_compare.py",
            "tools/menubar/host.json",
            "tools/menubar/verify_meter.py",
            "tools/menubar/main_darwin.go",
            "tests/test_jinghu_meter.py",
            "boards/jinghu/bringup/O80Capacity.c",
            "boards/jinghu/bringup/O80Demand.c",
            "boards/jinghu/bringup/O80Idle.c",
            "boards/jinghu/bringup/O80Blit.c",
            "reports/host-board/matrix.json",
            "tests/test_fdt.py",
        }
    )
    if not required.issubset(rows):
        raise ValueError("incomplete source manifest")
    guest = json.loads(rows["reports/bringup/firstboot.json"])
    if (report.get("virtual_efi_executed") is not True or report.get("source_xnu_executed_in_qemu") is not True
            or report.get("target_executed") is not False or report.get("system_prelinked") is not False
            or report.get("macos_desktop") is not False or report.get("virtual_kernel_stop") != "kernel-panic"
            or guest.get("status") != report["virtual_kernel_stop"]
            or guest.get("kernel_sha256") != report.get("extended_kernel_sha256")):
        raise ValueError("wrong virtual or device execution scope")
    return rows, report["unittests"]["total"]


def replay(rows, total):
    build = ROOT / "build"
    if build.resolve() != build:
        raise ValueError("linked build directory")
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="public-check-", dir=build) as folder:
        tmp = Path(folder)
        for name, data in rows.items():
            if name.split("/")[0] not in COPY and name not in EXTRA:
                continue
            p = tmp / name
            p.parent.mkdir(exist_ok=True, parents=True)
            with p.open("xb") as out:
                out.write(data)
        # An external dtc is optional and deliberately not consulted by this command.
        env = dict(
            os.environ,
            PYTHONUTF8="1",
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONPATH="",
            PATH="",
            TMP=str(tmp),
            TEMP=str(tmp),
            TMPDIR=str(tmp),
        )
        proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "-m", "unittest", "discover", "-s", "tests", "-v"],
            cwd=tmp,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=300,
        )
        log = proc.stdout.decode("utf8", "replace")
        match = re.search(r"^Ran (\d+) tests? in ", log, re.M)
        skipped = [s for s in log.splitlines() if " ... skipped " in s]
        if (
            proc.returncode
            or not match
            or int(match[1]) != total
            or len(skipped) != 1
            or not skipped[0].startswith("test_compare_with_dtc_if_installed ")
        ):
            print(log[-3000:].replace(str(tmp), "<temporary>"), file=sys.stderr)
            raise ValueError("unexpected test or skip count")
        print(f"Portable suite: {total-1} passed, 0 failed, 1 optional dtc check skipped.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--test", action="store_true", help="run the standard-library suite on a copy"
    )
    opt = parser.parse_args()
    try:
        rows, total = inspect()
        print(f"Verified {len(rows)} files. Host tests only. No bootable image.", flush=True)
        if __package__:
            from .xnu_host import compare, evidence
        else:
            from xnu_host import compare, evidence
        link = json.loads(rows["reports/xnu-host/link.json"])
        evidence.verify(link)
        compare.validate_receipt(link, json.loads(rows["reports/xnu-host/repeat.json"]))
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from tools.bringup.evidence import verify as extension
        if extension() != json.loads((ROOT/"reports/delivery.json").read_bytes())["extended_kernel_sha256"]:
            raise ValueError("extended kernel receipt does not match the delivery manifest")
        print("Verified both O80 Linux link receipts and the offline bring-up records.")
        if opt.test:
            replay(rows, total)
    except (ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as e:
        print(f"Verification failed: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
