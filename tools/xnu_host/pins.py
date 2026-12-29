"""Prepare isolated worktrees at reviewed commits. No submodules, tags, credentials or releases."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess

LOCK = Path(__file__).with_name("sources.lock")
LAYOUT = ("llvm", "clang", "cmake", "third-party", "runtimes", "libc", "compiler-rt", "clang-tools-extra")


def load_pins(path=LOCK):
    pins = {}
    for row in path.read_text("ascii").splitlines():
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]* [\w-]+/[\w.-]+ [0-9a-f]{40}", row) or ".." in row:
            raise ValueError("malformed pin")
        name, repo, commit = row.split()
        if name in pins:
            raise ValueError("duplicate pin")
        pins[name] = (repo, commit)
    if len(pins) != 18:
        raise ValueError("incomplete pin set")
    return pins


def git(directory, *args, protocol="file"):
    env = dict(PATH="/usr/bin:/bin", HOME="/nonexistent", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CONFIG_NOSYSTEM="1", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0",
               GIT_LFS_SKIP_SMUDGE="1", GIT_ALLOW_PROTOCOL=protocol, LANG="C.UTF-8")
    cmd = ["git", "-c", "credential.helper=", "-c", "core.hooksPath=/dev/null", "-c",
           "core.fsmonitor=false", "-c", "submodule.recurse=false", "-c", "http.lowSpeedLimit=100",
           "-c", "http.lowSpeedTime=90", "-C", str(directory), *args]
    return subprocess.check_output(cmd, env=env, text=True, timeout=2400).strip()


def verify(tree, sha):
    if not (tree / ".git").is_dir() or tree.resolve() != tree or (tree / ".git").is_symlink():
        raise ValueError(f"invalid source tree {tree.name}")
    if git(tree, "rev-parse", "HEAD") != sha:
        raise ValueError(f"unexpected revision {tree.name}")
    if git(tree, "status", "--porcelain", "--untracked-files=all", "--ignored"):
        raise ValueError(f"source tree not clean: {tree.name}")
    git(tree, "fsck", "--connectivity-only", "--no-reflogs")
    return git(tree, "rev-parse", "HEAD^{tree}")


def prepare_sources(lab, mirror=None, download=False):
    """Use only a local directory of name.git mirrors unless explicitly asked to fetch."""
    if (mirror is None) == (not download):
        raise ValueError("select a local mirror or explicit HTTPS download")
    src = lab / "src"
    src.mkdir(exist_ok=True)
    for name, (repo, sha) in load_pins().items():
        dest = src / name
        if not dest.exists():
            dest.mkdir()
            git(dest, "init", "--quiet", "--initial-branch=staging")
        if not (dest / ".git").is_dir() or dest.resolve() != dest or (dest / ".git").is_symlink():
            raise ValueError("invalid source path")
        heads = git(dest, "rev-parse", "--revs-only", "HEAD")
        if not heads:
            url = f"https://github.com/{repo}.git" if download else (mirror / (name + ".git")).as_uri()
            print("checkout", name, sha, flush=True)
            git(dest, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--depth=1",
                url, sha, protocol="https" if download else "file")
            if name == "llvm-project":
                git(dest, "sparse-checkout", "set", *LAYOUT)
            git(dest, "checkout", "--quiet", "--detach", sha)
        print("verified", name, verify(dest, sha), flush=True)
