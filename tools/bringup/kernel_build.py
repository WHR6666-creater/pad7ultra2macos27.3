"""Experimental second link, separate from the 24-module published baseline.

Run on the x86-64 Ubuntu build host prepared with tools/xnu_host/run.py.
The build has read-only source mounts and no access to the Apple input directory.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def build():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lab", required=True, type=Path)
    p.add_argument("--name", required=True)
    p.add_argument("--stage", choices=("prepare", "link", "audit", "all"), default="all")
    a = p.parse_args()
    if not sys.platform.startswith("linux") or os.getuid() == 0 or os.uname().machine != "x86_64":
        p.error("use an unprivileged x86-64 Linux build host")
    if not re.fullmatch(r"o80-[a-z0-9][a-z0-9_-]{0,36}", a.name) or not shutil.which("bwrap"):
        p.error("expected a dedicated o80- run and bubblewrap")
    sys.path.insert(0, str(ROOT / "tools/xnu_host"))
    import run as runner
    lab = runner.directory(a.lab.absolute())
    for key, (_, commit) in runner.load_pins().items():
        runner.verify(lab / "src" / key, commit)
    out = runner.directory(runner.directory(lab / "runs") / a.name)
    logs = runner.directory(out / "logs")
    stage = out / "26C62"
    base = runner.BASE
    jail = runner.isolate(lab, out, False)
    extra = ["--ro-bind", str(ROOT / "boards/jinghu/bringup"), "/o80",
             "--ro-bind", str(HERE), "/checks"]

    def step(scope, name, script, *args):
        runner.run([*scope, "python3", "-Bu", script, *args], logs / (name + ".log"))

    if a.stage in ("prepare", "all"):
        if stage.exists():
            p.error("use a fresh run name")
        step(jail, "compiler-check", "/local/compiler_check.py")
        step(jail, "iig", "/local/iig_audit.py")
        matrix = runner.isolate(lab, out, False, matrix=True)
        step(matrix, "matrix", "/local/linux_matrix.py")
        step(jail, "stage", "/local/stage.py", base)
        for phase in ("headers", "support", "kernel", "archives"):
            step(jail, phase, "/local/link.py", base, phase)
    if a.stage in ("link", "all"):
        if not (stage / "inputs.json").is_file() or (stage / "bootstrap.macho").exists():
            p.error("prepare a fresh run first")
        step(jail + extra, "extended-link", "/checks/extra_link.py", "link")
    if a.stage in ("audit", "link", "all"):
        if not (stage / "bootstrap.macho").is_file():
            p.error("missing first pass")
        step(jail + extra, "extended-audit", "/checks/extra_link.py", "audit")


if __name__ == "__main__":
    build()
