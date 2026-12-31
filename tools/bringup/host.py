"""Compare published host results in an unprivileged, disconnected Linux namespace.

No image, firmware or catalog download. Private reference inputs are optional
and are mounted only for the separate read-only ABI comparison.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import sys

from . import sources
from .restore import require, read_file
from .route import PRIOR, NEW_MENU, MENU

ROOT = sources.PROJECT
REPORT = ROOT / "reports/bringup"
IMAGE = ("tree/build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/"
         "mach.development.bcm2837.unstripped.noctf")
MUCORE = "e6a6ed8c952a8562f220365c5a45259b2b105657"


def rooted(path):
    path = Path(path).absolute()
    require(path == path.resolve() and path.exists(), "missing or linked input " + path.name)
    return path


def launch(mounts, module, *args, result=0):
    cmd = ["bwrap", "--die-with-parent", "--new-session", "--unshare-all", "--ro-bind", "/usr", "/usr",
           "--ro-bind", "/etc", "/etc", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
           "--symlink", "usr/lib64", "/lib64", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
           "--dir", "/tmp/home"]
    for target, local in mounts.items():
        cmd.extend(["--ro-bind", str(rooted(local)), target])
    cmd += ["--chdir", "/project", "python3", "-B", "-m", "tools.bringup." + module, *args]
    env = dict(HOME="/tmp/home", LANG="C.UTF-8", PATH="/usr/lib/llvm-18/bin:/usr/bin:/bin",
               PYTHONDONTWRITEBYTECODE="1", TZ="UTC")
    done = subprocess.run(cmd, env=env, timeout=300, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, text=True)
    require(done.returncode == result, f"{module} failed with {done.returncode}")
    return json.loads(done.stdout)


def compare(name, actual):
    ref = json.loads((REPORT / (name+".json")).read_bytes())
    require(json.dumps(actual, sort_keys=True) == json.dumps(ref, sort_keys=True),
            name+" differs from the published result")
    print("PASS", name, flush=True)


def repeated(first, second):
    """Check two byte-identical links, rejecting an alias or a hard link to the first file."""
    data = {}
    for path, kind in [(IMAGE, "kernel"), ("link.map", "map"), ("extended.json", "audit")]:
        a, b = rooted(first / path), rooted(second / path)
        require(not a.samefile(b) and 0 < a.stat().st_size == b.stat().st_size <= 64 << 20,
                "invalid repeated build inputs")
        content = a.read_bytes()
        require(content == b.read_bytes(), "outputs differ in " + kind)
        data[kind] = dict(size=len(content), sha256=hashlib.sha256(content).hexdigest())
    return dict(links=2, separate_outputs=True, matching=data, bootable=False, device_verified=False)


def headers():
    info = json.loads((ROOT / "reports/uefi-units/sources.json").read_bytes())["core"]
    require(info["slug"] == "microsoft/mu_basecore" and info["resolved_sha"] == MUCORE,
            "Mu base header identity")
    folder = ROOT / "refs/microsoft/mu_basecore" / MUCORE
    for key, pin in info["files"].items():
        if key.startswith("MdePkg/Include/"):
            sources.load(folder/key, pin)
    return folder/"MdePkg/Include"


def probe_mounts(lab, work, stage):
    """Only the official emulator, virtual firmware and their required libraries."""
    emu = work/"kernel-probe/extracted/usr"
    mounts = {"/project/tools": ROOT/"tools", "/project/tests/native": ROOT/"tests/native",
              "/project/boards/jinghu/bringup": ROOT/"boards/jinghu/bringup",
              "/headers": headers(), "/extra/kernel.macho": stage/IMAGE,
              "/probe/usr/bin/qemu-system-aarch64": emu/"bin/qemu-system-aarch64",
              "/probe/usr/lib/x86_64-linux-gnu": emu/"lib/x86_64-linux-gnu",
              "/aux": work/"deps/usr/lib/x86_64-linux-gnu",
              "/QEMU_EFI.fd": emu/"share/qemu-efi-aarch64/QEMU_EFI.fd",
              "/darwin": work/"src/darwin"}
    from .firstboot import HELPERS
    for name in HELPERS:
        mounts["/core/unixnu/"+name] = lab/"src/UniXNU/scripts/unixnu"/name
    return mounts


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lab", type=Path, required=True, help="prepared xnu_host lab")
    p.add_argument("--work", type=Path, required=True, help="local src/{darwin,prelink} and deps/")
    p.add_argument("--name", required=True)
    p.add_argument("--repeat")
    p.add_argument("--stage-records", action="store_true", help="private review only, never overwrite")
    for prop in ("cache", "members", "baseline"):
        p.add_argument("--"+prop, type=Path)
    args = p.parse_args()
    if not sys.platform.startswith("linux") or os.getuid() == 0 or os.uname().machine != "x86_64":
        p.error("use a non-root x86-64 Linux account")
    refs = [args.cache, args.members, args.baseline]
    if any(refs) and not all(refs):
        p.error("all three local inputs required for component comparison")
    if args.stage_records and (not args.repeat or not all(refs)):
        p.error("candidate receipts require repeated build and complete local comparison")
    for run in (args.name, args.repeat):
        require(run is None or re.fullmatch("o80-[a-z0-9][a-z0-9_-]{0,36}", run), "run name")
    lab, work = rooted(args.lab), rooted(args.work)
    stage = rooted(lab/"runs"/args.name/"26C62")
    read_file(stage/IMAGE, sources.EXTENDED_IMAGE)
    # Recompiling after a board change needs a reviewable set of new receipts.
    # Staging never changes the published evidence or labels the output verified.
    staged = {}

    def record(name, value):
        if args.stage_records and name in ("kernel", "repeat", "matrix", "extended-prelink", "firstboot"):
            staged[name] = value
        else:
            compare(name, value)

    record("kernel", json.loads((stage/"extended.json").read_bytes()))
    if args.repeat:
        record("repeat", repeated(stage, lab/"runs"/args.repeat/"26C62"))
    base = {"/project/tools": ROOT/"tools", "/core": lab/"src/UniXNU", "/extra/kernel.macho": stage/IMAGE}
    host = {**base, "/project/tests": ROOT/"tests", "/project/fixtures": ROOT/"fixtures",
            "/project/boards": ROOT/"boards", "/project/drivers": ROOT/"drivers",
            "/project/repo-lock.json": ROOT/"repo-lock.json",
            "/project/reports/platform.json": ROOT/"reports/platform.json",
            "/project/reports/memory/source-delta.json": ROOT/"reports/memory/source-delta.json",
            "/opt/unixnu-linux": lab/"toolchain", "/deps": work/"deps", "/src/darwin": work/"src/darwin",
            "/xnu": stage/"tree/.cache/xnu-work", "/sdk": stage/"tree/.cache/fakeroot",
            "/mu": headers(), "/mu80": sources.snapshot("mu"), "/prior": sources.snapshot("mu").parent/PRIOR}
    from .efficiency import CPU_COMMIT, CPU_PATH
    host["/cpu.dtsi"] = ROOT/"refs"/"MiCode/Xiaomi_Kernel_OpenSource"/CPU_COMMIT/CPU_PATH
    host["/menu.c"] = sources.snapshot("mu").parent/NEW_MENU/MENU
    from .direction import REFERENCE
    battery = ROOT / "refs" / REFERENCE["repo"] / REFERENCE["commit"] / REFERENCE["path"]
    record("direction", launch({**host, "/reference.h": battery}, "direction", "--reference", "/reference.h"))
    record("route", launch(host, "route"))
    record("matrix", launch(host, "linux"))
    record("firstboot", launch(probe_mounts(lab, work, stage), "firstboot"))
    if all(refs):
        # Do not mount an entire private folder. Bind the seven pinned member names only.
        from .restore import MEMBERS
        private = dict(base)
        private.update({"/prelink": work/"src/prelink", "/stock.kc": args.cache,
                        "/base.macho": args.baseline})
        names = ["BuildManifest.plist", "SystemVersion.plist"] + [
            part.replace(",", "-")+".im4p" for part in MEMBERS]
        private.update({"/input/"+key: args.members/key for key in names})
        params = ("--members", "/input", "--cache", "/stock.kc")
        record("restore", launch(private, "restore", *params))
        record("bundles", launch({**base, "/stock.kc": args.cache, "/prelink": work/"src/prelink",
                                   "/version.c": stage/"tree/.cache/xnu-work/libkern/OSKextVersion.c"}, "bundles"))
        common = (*params, "--core", "/core", "--prelink", "/prelink")
        record("provider", launch({**base, "/stock.kc": args.cache, "/prelink": work/"src/prelink"}, "provider"))
        record("prelink", launch(private, "prelink", *common, "--kernel", "/base.macho"))
        record("extended-prelink", launch(private, "prelink", *common, "--kernel",
                                            "/extra/kernel.macho", "--extended",
                                            "--require-prelinked", result=2))
    if args.stage_records:
        require(set(staged) == {"kernel", "repeat", "matrix", "extended-prelink", "firstboot"}, "missing records")
        require(staged["kernel"]["kernel"]["sha256"] == staged["matrix"]["kernel_sha256"] ==
                staged["extended-prelink"]["host_sha256"] == staged["firstboot"]["kernel_sha256"] ==
                staged["repeat"]["matching"]["kernel"]["sha256"] == sources.EXTENDED_IMAGE[1],
                "inconsistent new image")
        folder = ROOT/"build"/"bringup"/("review-"+args.name)
        require(folder == folder.resolve() and not folder.exists(), "use a fresh private review path")
        folder.mkdir(parents=True)
        for name, value in staged.items():
            raw = json.dumps(value, sort_keys=True, indent=2).encode("utf8")+b"\n"
            if name == "kernel":
                require(raw == (stage/"extended.json").read_bytes(), "audit encoding mismatch")
            with (folder/(name+".json")).open("xb") as f:
                f.write(raw)
        print("Staged for review. Published comparison still required.")
    else:
        print("Checked host receipts. Virtual UEFI and the source kernel ran in QEMU only. No target OS or device.")


if __name__ == "__main__":
    main()
