"""Assemble a new disposable, offline ARM64e source tree for the named profile."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from target import CORE, SOC, digest, require, resolve

SOURCES = Path("/sources")
CACHE = Path(".cache")
XNU = CACHE / "xnu-work"
SDK = CACHE / "fakeroot"


def command(*args, cwd=None, **options):
    subprocess.run(list(map(str, args)), cwd=cwd, check=True, **options)


def result(*args, cwd=None):
    return subprocess.check_output(list(map(str, args)), cwd=cwd, text=True).strip()


def apply_file(where, patch):
    for check in (["--check"], []):
        command("git", "apply", "--whitespace=nowarn", *check, patch, cwd=where)


def install_headers():
    # The selected tag already includes DriverKit, but not the five public TrustCache headers.
    src = SOURCES / "trust-xnu"
    dst = XNU / "EXTERNAL_HEADERS/TrustCache"
    dst.mkdir(parents=True, exist_ok=True)
    headers = sorted((src / "EXTERNAL_HEADERS/TrustCache").glob("*.h"))
    require(len(headers) == 5, "public header count")
    for header in headers:
        obj = result("git", "rev-parse", "HEAD:EXTERNAL_HEADERS/TrustCache/" + header.name, cwd=src)
        require(result("git", "hash-object", header) == obj, "header not pinned")
        target = dst / header.name
        require(not target.exists(), "existing public header")
        shutil.copyfile(header, target)
    for sub in ("include", "private"):
        shutil.copytree(SOURCES / "libplatform" / sub, SDK / "usr/local/include", dirs_exist_ok=True)
    shutil.copytree(SOURCES / "libplatform/private/platform",
                    SDK / "System/Library/Frameworks/Kernel.framework/Versions/A/PrivateHeaders/platform")
    (SDK / "usr/local/include/kernel").mkdir(parents=True, exist_ok=True)
    Path("build/xnu/obj/EXPORT_HDRS/libsa").mkdir(parents=True, exist_ok=True)
    out = SDK / "usr/local/include/os"
    out.mkdir(parents=True, exist_ok=True)
    for hdr in (SOURCES / "libdispatch/os").glob("*.h"):
        proc = subprocess.run(["unifdef", "-DKERNEL=1", "-DOS_FIREHOSE_SPI=1",
                               "-DOS_VOUCHER_ACTIVITY_SPI_TYPES=1", "-UOS_VOUCHER_ACTIVITY_SPI",
                               hdr], stdout=subprocess.PIPE)
        require(proc.returncode in (0, 1), f"unifdef failed for {hdr.name}")
        (out / hdr.name).write_bytes(proc.stdout)


def prepare(stage):
    require(stage.parent == Path("/work") and not stage.exists() and not stage.is_symlink(),
            "use a fresh build directory")
    stage.mkdir()
    ctx, config, selected = resolve(stage)
    tree = stage / "tree"
    tree.mkdir()
    os.chdir(tree)
    shutil.copytree(CORE / "scripts", "scripts", symlinks=True)
    for name in ("profiles", "components.toml", "feeds.toml", "patches/libpthread"):
        p = Path(name)
        p.parent.mkdir(exist_ok=True)
        p.symlink_to(CORE / name)
    Path("refer").mkdir()
    for name in ("xnu", "libplatform", "libdispatch", "libpthread", "AvailabilityVersions"):
        repo = SOURCES / name
        commit = config["UNIXNU_" + name.upper() + "_COMMIT"]
        require(result("git", "-C", repo, "rev-parse", "HEAD") == commit, "mismatched " + name)
        (Path("refer") / name).symlink_to(repo)
    for name in ("xnu", "libpthread", "libdispatch"):
        worktree = CACHE / (name + "-work")
        shutil.copytree(SOURCES / name, worktree, symlinks=True)
        command("git", "config", "--local", "core.filemode", "true", cwd=worktree)
        command("git", "config", "--local", "core.ignorecase", "false", cwd=worktree)
    linux = CACHE / "linux"
    linux.mkdir()
    (linux / "Libc").symlink_to(SOURCES / "Libc")
    (linux / "llvm-project").symlink_to("/work/llvm-project")
    Path("drivers").mkdir()
    Path("drivers/ArmDTPlatform").symlink_to(SOURCES / "ArmDTPlatform")
    shutil.copytree(SOC / "drivers/ArmCpu", "drivers/ArmCpu")
    apply_file(tree, Path("/patches/xring-o1/01-optional-sleep.patch"))
    apply_file(tree, Path("/patches/unixnu/02-cc-kext.patch"))
    for patch in selected:
        apply_file(XNU, patch)
    command("git", "add", "-A", cwd=XNU)
    patched = result("git", "write-tree", cwd=XNU)
    require(patched == "91600fb34371b8b7648327698bae9dd6c099b181", "unexpected patched tree")
    print("patched tree", patched)
    (stage / "inputs.json").write_text(json.dumps({
        "patch_tree": patched,
        "patches": [{"name": path.name, "sha256": digest(path)} for path in selected]
    }, indent=2) + "\n")
    # PAN is independent of the CPU key setup on this board.
    header = XNU / "pexpert/pexpert/arm64/BCM2837.h"
    old = header.read_text()
    mark = "#define ARM_ARCH_TIMER\n"
    require(old.count(mark) == 1, "board timer definition")
    # Compile the unmodified upstream PAC interfaces. Hardware register support is unverified.
    port_flags = ("#if XNU_NATIVE_PAN\n#define __ARM_PAN_AVAILABLE__ 1\n#endif\n"
                  "#if defined(__arm64e__)\n#define HAS_APPLE_PAC 1\n#endif\n")
    header.write_text(old.replace(mark, mark + port_flags))
    # The profile's 16K rule forwards the page option, but not PAN, to the assembly units.
    makeinc = XNU / "makedefs/MakeInc.def"
    text = makeinc.read_text()
    mask = "$(filter -DXNU_ARM64_16K_PAGES=1,$(CFLAGS_EXTRA))"
    require(text.count(mask) == 1, "unexpected assembler flags")
    makeinc.write_text(text.replace(mask, mask.replace(",$", " -DXNU_NATIVE_PAN=1,$")))
    # Use the explicit Linux resource limits supplied by make_kernel, without probing Darwin sysctls.
    for filename, fields in (("Makefile", ("hw.physicalcpu", "hw.logicalcpu")),
                             ("makedefs/MakeInc.top", ("hw.memsize",))):
        path = XNU / filename
        content = path.read_text()
        for field in fields:
            query = f"= $(shell /usr/sbin/sysctl -n {field})"
            require((":" + query) in content, f"host query drift: {field}")
            content = content.replace(":" + query, "?" + query)
        path.write_text(content)
    install_headers()
    command("python3", "-B", "scripts/linux/prepare-xnu.py", "source")
    command("git", "add", "-A", cwd=XNU)
    prepared = result("git", "write-tree", cwd=XNU)
    print("Linux source", prepared)
    (stage / "linux.tree").write_text(prepared + "\n")
    ninja = stage / "ninja"
    ninja.write_text('#!/bin/sh\nexec /usr/bin/ninja -j3 "$@"\n')
    ninja.chmod(0o755)
    obj = tree / "build/availability"
    env = dict(os.environ, PATH="/opt/unixnu-linux/CommandLineTools/usr/bin:" + os.environ["PATH"])
    command("make", "-C", SOURCES / "AvailabilityVersions", "install", "-j3",
            f"OBJROOT={obj}", f"SYMROOT={obj}", f"DSTROOT={tree/SDK}",
            "CMAKE=/usr/bin/cmake", f"NINJA={ninja}", env=env)
    require((SDK / "usr/local/libexec/availability.pl").is_file(), "availability generator")
    print("offline sources and headers ready")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
