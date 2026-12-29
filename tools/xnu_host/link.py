"""Linux source kernel link only. No prelink, system image, boot or device commands."""
import json
import os
from pathlib import Path
import sys

from stage import command, result, SDK, XNU
from target import BOARD, CORE, JOBS, TARGET, digest, kernel, require, resolve

OUT = Path("build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837")
IMAGE = OUT / "mach.development.bcm2837.unstripped"
ARCHIVES = ("armdt-platform/libArmDTPlatform.a", "armcpu/libArmCpu.a",
            "libpthread-kernel/libpthread_kernel.a", "jinghu-board/libJinghuBoard.a")
FLAGS = ("-DXNU_ARM64_16K_PAGES=1 -DXNU_NATIVE_PAN=1 -DXNU_BOOT_PROGRESS=0 "
         "-Wno-reserved-identifier -Wno-pre-c11-compat -Wno-missing-designated-field-initializers "
         "-Wno-suggest-override -Wno-unnecessary-virtual-specifier "
         "-Wno-suggest-destructor-override -Wno-ms-bitfield-padding")


def configure(stage):
    ctx, config, selected = resolve(stage)
    inputs = json.loads((stage / "inputs.json").read_bytes())
    require(inputs["patches"] == [{"name": p.name, "sha256": digest(p)} for p in selected],
            "patches changed after staging")
    os.chdir(ctx.tree)
    require(result("git", "write-tree", cwd=XNU) == (stage / "linux.tree").read_text().strip(),
            "staged source differs")
    command("git", "diff-files", "--quiet", cwd=XNU)
    env = kernel.linux_env(ctx)
    env.update(config)
    # The stock Linux helper defaults to arm64 iOS 17 even for a format 2 arm64e board.
    env.update(DARWIN_TRIPLE=TARGET, UNIXNU_SDK_VERSION=config["UNIXNU_IOS_VERSION"],
               CROSS_EXTRA_FLAGS="-fptrauth-function-pointer-type-discrimination "
                                 "-mllvm -disable-atexit-based-global-dtor-lowering",
               SOURCE_DATE_EPOCH="1798512541", KERNEL_BUILD_DATE="2026-12-29 02:49:01 UTC",
               KERNEL_BUILD_OBJROOT="UniXNU-jinghu/26C62-host", ZERO_AR_DATE="1", JOBS=str(JOBS), GIT_OPTIONAL_LOCKS="0",
               HOST_CC=env["CLT_PREFIX"] + "/bin/xnu-host-cc", PLATFORM="iPhoneOS",
               MIGCOM=env["CLT_PREFIX"] + "/libexec/migcom", UNIXNU_DEVICE=str(BOARD),
               KERNEL_SDKROOT=str(SDK.resolve()),
               XNU_AVAILABILITY_PL=str(SDK.resolve() / "usr/local/libexec/availability.pl"))
    os.environ.update(env)
    return env


def make_kernel(env, stage, phase):
    headers = phase == "headers"
    base = Path("build/xnu").resolve()
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    opts = {
        "SDKROOT": "macosx" if headers else "iphoneos", "ARCH_CONFIGS": "ARM64",
        "MACHINE_CONFIGS": "BCM2837", "KERNEL_CONFIGS": "DEVELOPMENT",
        "RC_DARWIN_KERNEL_VERSION": env["UNIXNU_XNU_DARWIN"],
        "RC_ProjectSourceVersion": env["UNIXNU_XNU_VERSION"],
        "MAKEJOBS": f"-j{JOBS}", "TIGHTBEAMC": "tightbeamc-not-supported", "BUILD_DSYM": 0,
        "SYSCTL_HW_PHYSICALCPU": JOBS, "SYSCTL_HW_LOGICALCPU": JOBS, "MEMORY_SIZE": memory,
        "LD_KERNEL_LIBS": SDK.resolve() / "usr/local/lib/kernel/libcc_kext.a",
        "HOST_CODESIGN": "python3 -B /local/elf_host.py", "HOST_OS_VERSION": "",
        "OBJROOT": base / ("obj" if headers else "ios-obj"),
        "SYMROOT": base / ("sym" if headers else "ios-sym"),
        "DSTROOT": SDK.resolve() if headers else base / "ios-dst"
    }
    if not headers:
        deploy = env["UNIXNU_IOS_VERSION"]
        opts.update(ARCH_STRING_FOR_CURRENT_MACHINE_CONFIG="arm64e",
                    LARGE_MEMORY_DEFINE="-UARM_LARGE_MEMORY",
                    ARM64_LINK_ADDR="0xfffffff007004000", ARM64_PLKSEG_ADDR="0xfffffff004004000",
                    DEPLOYMENT_TARGET_FLAGS=f"-miphoneos-version-min={deploy} -DXNU_TARGET_OS_OSX",
                    DEPLOYMENT_LINKER_FLAGS=f"-Wl,-ios_version_min,{deploy}",
                    BUILD_LTO=0, BOUND_CHECKS=0, BUILD_WERROR=0, UBSAN_MINIMAL_RUNTIME="DEBUG",
                    XNU_KERNEL_CHAINED_FIXUPS=0, CFLAGS_EXTRA=FLAGS)
        opts["start.o_SFLAGS_ADD"] = "-DXNU_NATIVE_ARCH_TIMER=1"
        opts["pe_init.o_CFLAGS_ADD"] = "-DXNU_DT_PANIC_REGION=0"
        for unit in ("copyio", "pcb", "platform_tests"):
            opts[unit + ".o_CFLAGS_ADD"] = "-march=armv8.1-a"
    if phase == "link":
        files = [Path("build", p).resolve() for p in ARCHIVES]
        for archive in files:
            require(archive.is_file(), f"missing {archive.name}")
        args = [f"-L{SDK.resolve()}/usr/local/lib/kernel", "-lfirehose_kernel", f"-Wl,-map,{stage}/link.map"]
        args.extend(f"-Wl,-force_load,{p}" for p in files)
        opts["LD_KERNEL_ARCHIVES"] = " ".join(args)
        opts["XNU_EXTERNAL_KERNEL_ARCHIVES"] = " ".join(str(p) for p in files)
        # Never accept the output of an earlier pass as a final link.
        require(IMAGE.exists() and not (stage / "bootstrap.macho").exists(), "expected one first pass")
        IMAGE.rename(stage / "bootstrap.macho")
    command("make", "-C", XNU, "installhdrs" if headers else "build",
            *(f"{key}={val}" for key, val in opts.items()))


def main(stage, phase):
    env = configure(stage)
    if phase in ("headers", "kernel", "link"):
        make_kernel(env, stage, phase)
    elif phase == "support":
        command("bash", "scripts/build-firehose.sh")
        command("python3", "-B", "scripts/linux/prepare-xnu.py", "libs")
    elif phase == "archives":
        for driver in ("ArmDTPlatform", "ArmCpu"):
            command("python3", "-B", "scripts/build-arm-driver.py", driver)
        command("python3", "-B", "scripts/build-libpthread-kernel.py")
        from board_objects import compile_board
        compile_board()
    else:
        raise ValueError("unknown phase")
    print(phase, "completed")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
