"""Build Linux-only host utilities from previously pinned, offline worktrees."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess

BASE = Path("/opt/unixnu-linux")
WORK = Path("/work/host")
LINUX = Path("/core/scripts/linux")
CLT = BASE / "CommandLineTools/usr"
HEADERS = CLT.parent / "SDKs/MacOSX.sdk/usr/include"
XCT = BASE / "XcodeDefault.xctoolchain/usr"
ALLOWED = {"cctools-port", "swift-corelibs-libdispatch", "bootstrap_cmds", "iig-port", "lzfse"}


def revision(tree):
    return subprocess.check_output(["git", "-C", tree, "rev-parse", "HEAD"], text=True).strip()


def offline(tree, url, ref):
    if tree.parent != WORK or tree.name not in ALLOWED or tree.is_symlink():
        raise RuntimeError(f"unapproved checkout: {tree}")
    src = Path("/sources", tree.name)
    if not tree.exists():
        shutil.copytree(src, tree, symlinks=True)
    if revision(tree) != revision(src):
        raise RuntimeError(f"checkout differs: {tree}")


def main():
    if os.getuid() == 0 or Path("/mnt/c").exists():
        raise RuntimeError("use the unprivileged Linux build namespace")
    WORK.mkdir(parents=True, exist_ok=True)
    recipe = runpy.run_path(str(LINUX / "setup-toolchain.py"))
    # Use upstream functions only. Never run its package installation or network entrypoint.
    for key in ("cctools", "mig", "iig", "lzfse"):
        recipe[key].__globals__["git_checkout"] = offline
    host = recipe["host_tools"]()
    recipe["cctools"](CLT, HEADERS, WORK, 3, host)
    recipe["mig"](CLT, HEADERS, WORK, host)
    recipe["host_cc"](CLT, HEADERS, host)
    if not (XCT / "bin/iig").is_file():
        recipe["iig"](XCT, WORK, host)
    recipe["lzfse"](BASE, WORK)
    for name in ("clang", "clang++", "cc", "gm4", "install"):
        shutil.copyfile(LINUX / name, CLT / "bin" / name)
        (CLT / "bin" / name).chmod(0o755)
    for exe in (CLT / "bin/ld", CLT / "bin/lipo", CLT / "bin/libtool",
                CLT / "bin/mig", CLT / "libexec/migcom", CLT / "bin/xnu-host-cc", XCT / "bin/iig"):
        if not os.access(exe, os.X_OK):
            raise RuntimeError(f"missing {exe}")
        print("ready", exe.name)


if __name__ == "__main__":
    main()
