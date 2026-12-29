"""Unprivileged Linux build runner. Only 'sources --download' uses HTTPS."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from pins import load_pins, prepare_sources, verify

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
BOARD = PROJECT / "boards/jinghu/host-26C62"
BASE = "/work/26C62"
STEPS = ("headers", "support", "kernel", "archives", "link")


def directory(path):
    path.mkdir(exist_ok=True)
    if not path.is_dir() or path != path.resolve() or path.stat().st_uid != os.getuid():
        raise ValueError("use a non-symlink private project directory")
    return path


def osbin(lab):
    # Keep /usr/bin unchanged on the host. Only xcrun and plutil are added in this namespace.
    target = directory(lab / "bin")
    for p in Path("/usr/bin").iterdir():
        if p.name in ("codesign", "xcrun", "plutil"):
            continue
        dest = target / p.name
        if not dest.is_symlink():
            dest.symlink_to("/base/bin/" + p.name)
    for name in ("xcrun", "plutil"):
        p = target / name
        if not p.is_symlink():
            p.symlink_to("/core/scripts/linux/" + name)
    return target


def isolate(lab, out, tool_build, matrix=False):
    src = lab / "src"
    tools = directory(lab / "toolchain")
    work = directory(lab / "tool-work")
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--hostname", "jinghu",
           "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--dir", "/tmp/home",
           "--dir", "/run", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
           "--symlink", "usr/lib64", "/lib64"]
    mounts = {
        "/usr": "/usr", "/etc": "/etc", "/sources": src, "/core": src / "UniXNU",
        "/patches": src / "ref/patches", "/local": HERE, "/board": BOARD,
        "/drivers": PROJECT / "drivers",
    }
    if not tool_build:
        mounts.update({"/base": "/usr", "/usr/bin": osbin(lab)})
    if matrix:
        for rel in ("tools", "fixtures", "drivers", "tests/native/power_consumer.cpp",
                    "repo-lock.json", "reports/platform.json", "reports/memory/source-delta.json"):
            mounts["/project/" + rel] = PROJECT / rel
    for inside, local in mounts.items():
        cmd.extend(["--ro-bind", str(local), inside])
    cmd += ["--bind", str(out), "/work",
            "--bind" if tool_build else "--ro-bind", str(tools), "/opt/unixnu-linux"]
    if not tool_build:
        cmd += ["--ro-bind", str(work / "llvm-project"), "/work/llvm-project"]
    return cmd + ["--chdir", "/work"]


def run(command, logfile):
    env = dict(PATH="/usr/lib/llvm-18/bin:/usr/local/bin:/usr/bin:/bin", HOME="/tmp/home",
               LANG="C.UTF-8", PYTHONDONTWRITEBYTECODE="1", TZ="UTC", USER="jbuild",
               GIT_OPTIONAL_LOCKS="0", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="file")
    print("running", logfile.name, flush=True)
    with logfile.open("wb") as stream:
        rc = subprocess.call(command, env=env, stdin=subprocess.DEVNULL, stdout=stream,
                             stderr=subprocess.STDOUT)
    if rc:
        raise SystemExit(f"failed with code {rc}, inspect {logfile}")
    print("passed", logfile.name, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("sources", "compiler", "tools", "check", "build", "audit"))
    parser.add_argument("--lab", required=True, type=Path)
    parser.add_argument("--name", default="first")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--mirror", type=Path)
    group.add_argument("--download", action="store_true")
    args = parser.parse_args()
    if not sys.platform.startswith("linux") or os.getuid() == 0 or os.uname().machine != "x86_64":
        parser.error("use unprivileged x86_64 Linux")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,40}", args.name):
        parser.error("invalid run name")
    lab = directory(args.lab.absolute())
    if args.action == "sources":
        prepare_sources(lab, args.mirror.absolute() if args.mirror else None, args.download)
        return
    if args.download or args.mirror:
        parser.error("source acquisition is a separate step")
    if not shutil.which("bwrap"):
        parser.error("bubblewrap is required for every build")
    for key, (_, commit) in load_pins().items():
        verify(lab / "src" / key, commit)
    tool = args.action in ("compiler", "tools")
    out = directory(lab / "tool-work") if tool else directory(directory(lab / "runs") / args.name)
    logs = directory(out / "logs")
    jail = isolate(lab, out, tool)

    def step(log, module, *argv):
        run([*jail, "python3", "-Bu", f"/local/{module}.py", *argv], logs / (log + ".log"))

    def checks():
        step("compiler-check", "compiler_check")
        step("iig", "iig_audit")
        replay = isolate(lab, out, False, matrix=True)
        run([*replay, "python3", "-Bu", "/local/linux_matrix.py"], logs / "matrix.log")

    if args.action == "compiler":
        step("compiler", "compiler")
    elif args.action == "tools":
        step("tools", "host_tools")
    elif args.action == "check":
        checks()
    else:
        if args.action == "build":
            if (out / "26C62").exists():
                parser.error("use a fresh --name for an independent build")
            checks()
            step("stage", "stage", BASE)
            for phase in STEPS:
                step(phase, "link", BASE, phase)
        step("audit", "audit", BASE)


if __name__ == "__main__":
    main()
