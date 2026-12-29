"""Build the pinned clang from a local LLVM tree. Only the AArch64 backend is selected."""
from pathlib import Path
import shutil
import subprocess

SOURCE = Path("/work/llvm-project")
DEST = Path("/opt/unixnu-linux/llvm")
BUILD = Path("/work/llvm-build")


def execute(*argv):
    subprocess.run(argv, check=True)


def main():
    if SOURCE.exists() or BUILD.exists() or DEST.exists():
        raise SystemExit("clang build must start clean")
    shutil.copytree("/sources/llvm-project", SOURCE, symlinks=True)
    for patch in ("/core/scripts/linux/llvm-xnu-builtin-type.patch",
                  "/patches/llvm/llvm-ptrauth-authenticates-null-values.patch"):
        cmd = ("git", "-C", SOURCE, "apply")
        execute(*cmd, "--check", patch)
        execute(*cmd, patch)
        execute(*cmd, "--check", "--reverse", patch)
    settings = {
        "CMAKE_BUILD_TYPE": "Release", "CMAKE_INSTALL_PREFIX": DEST,
        "CMAKE_C_COMPILER": "/usr/bin/clang-18", "CMAKE_CXX_COMPILER": "/usr/bin/clang++-18",
        "CMAKE_C_FLAGS_RELEASE": "-O2 -DNDEBUG", "CMAKE_CXX_FLAGS_RELEASE": "-O2 -DNDEBUG",
        "LLVM_ENABLE_PROJECTS": "clang", "LLVM_TARGETS_TO_BUILD": "AArch64",
        "LLVM_USE_LINKER": "lld", "LLVM_PARALLEL_LINK_JOBS": "1",
    }
    for key in ("LLVM_ENABLE_ASSERTIONS", "LLVM_INCLUDE_TESTS", "LLVM_INCLUDE_EXAMPLES",
                "LLVM_INCLUDE_BENCHMARKS", "CLANG_ENABLE_STATIC_ANALYZER", "CLANG_ENABLE_ARCMT"):
        settings[key] = "OFF"
    execute("cmake", "-S", SOURCE / "llvm", "-B", BUILD, "-G", "Ninja",
            *(f"-D{k}={v}" for k, v in settings.items()))
    execute("ninja", "-C", BUILD, "-j6", "install-clang", "install-clang-resource-headers")
    execute(DEST / "bin/clang", "-target", "arm64e-apple-ios27.0", "--version")


if __name__ == "__main__":
    main()
