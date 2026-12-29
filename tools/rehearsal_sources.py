"""Supplemental, SHA-pinned public text for the board rehearsal. Never check out software."""

import argparse, json, hashlib

if __package__:
    from .upstream import (
        ROOT,
        LOCK,
        REF,
        snapshot,
        raw,
        git,
        output,
        cleanpath,
        require,
        utc,
        SHA,
        run,
    )
else:
    from upstream import (
        ROOT,
        LOCK,
        REF,
        snapshot,
        raw,
        git,
        output,
        cleanpath,
        require,
        utc,
        SHA,
        run,
    )

OUT = ROOT / "reports/rehearsal"
MALI = "liang1228/NativeMaliMetal"
XNU = "apple-oss-distributions/xnu"
OBJC = "objc/NativeMaliMetalV2/NativeMaliMetalV2.mm"
MU = "ayyy7128/Mu-XringO1"
COMMON = "liang1228/UniXNU-xring-o1-common"
OTHER_TEXT = {
    OBJC: (MALI, "f59e7dd2c7d9b0766bb79d1709beb89f6ca84c80"),
    "drivers/ArmCpu/LICENSE": (COMMON, "6110342d021ed71bc40e6ecbc098376de546cd9d"),
}
KERNEL_TEXT = {
    "osfmk/arm64/start.s": "6aa6fe46ae6c3df84140584311778edeab3c631b",
    "osfmk/arm64/Makefile": "60f422490dc685ff88fda119d52c60ef193ad2b4",
    "APPLE_LICENSE": "fe81a60cae982c042a69f97623b427666c455093",
    "osfmk/arm64/bcopy.s": "d94fb506aef16737d62613759925ec7ca1ab4f73",
    "osfmk/arm64/bzero.s": "0d3934bd8cfbc36cf8a1ff4d7671cb91cd966cc8",
    "osfmk/arm64/WKdmCompress_16k.s": "1653508fd89c46948dcd6fa012dada32c277014a",
    "osfmk/arm64/WKdmCompress_4k.s": "174fbfd8ee49b469d0dfa0e4514f3f0bc1acba3e",
    "osfmk/arm64/WKdmData.s": "2f2736bbed9ea1a02c6538dd858d4bc8b6d53890",
    "osfmk/arm64/WKdmDecompress_16k.s": "07b0b40b02a1db2e2870e6996d29d7db7dd390b2",
    "osfmk/arm64/WKdmDecompress_4k.s": "aeb166b84c9091c9c90fd95b6cd5475ec35dcae3",
    "osfmk/arm64/memcmp_zero.s": "7439146e5acb738ab166ef970479feade5f87c2c",
    "osfmk/arm64/strncmp.s": "7823b819d1d2ff3221d4b137f372a8685b5cec12",
}
OTHER_TEXT.update({k: (XNU, v) for k, v in KERNEL_TEXT.items()})
FORK = "myendless1/UniXNU"
YANG = "yanghoalin/UniXNU-jinghu"
MI = "MiCode/Xiaomi_Kernel_OpenSource"
MI_DIR = "xiaomi-modules/touch_driver/o80/"
LINUX = "torvalds/linux"
GIT_W = "git-for-windows/git"
GIT_FILES = {
    "COPYING": "536e55524db72bd2acf175208aef4f3dfc148d42",
    "apply.c": "93ca590b71af2cb59f781c1ca684edd17d442bae",
}
LNX_FILES = {
    "COPYING": "a635a38ef9405fdfcfe97f3a435393c1e9cae971",
    "drivers/usb/typec/tcpm/tcpm.c": "d839695f6f34927f5d6e2c2e794aaee4dd2fea88",
    "include/linux/usb/pd.h": "914e78f8acfdb49271b1fdbbaa63c5e756364f5c",
    "include/linux/usb/tcpm.h": "93079450bba01fbf978f80bc18d92ef1119d2e2e",
}
MI_FILES = {
    MI_DIR + "goodix_brl_hw.c": "e49526eaa25f6339924797b73077ce19d3d326ce",
    MI_DIR + "goodix_brl_spi.c": "b8cbf39fe4e8ac63dfe171b8cc820b380e49add0",
    MI_DIR + "Kbuild": "ddc6dd700e592154061ee96689449d215cada731",
    MI_DIR + "goodix_ts_core.c": "f85d681ab8106bdc16d2421cc3246dfa6f68a10a",
    MI_DIR + "goodix_ts_core.h": "08ecfc54deca2f336c1070686936166cb5ecf54a",
}
OTHER_TEXT.update({k: (MI, v) for k, v in MI_FILES.items()})
FILES = {
    GIT_W: [*GIT_FILES],
    LINUX: [*LNX_FILES],
    MI: [*MI_FILES],
    YANG: [
        "tests/info_test.c",
        "tests/touch_test.c",
        "THIRD_PARTY.md",
        "LICENSE",
        "drivers/Goodix/jh_frame.c",
        "drivers/Goodix/jh_info.c",
        "drivers/Goodix/jh_internal.h",
        "drivers/Goodix/jh_spi.c",
        "drivers/Goodix/jh_touch.h",
        "dts/jinghu.dts",
        "fixtures/goodix.json",
        "tools/goodix.py",
        "patches/xnu/series",
    ],
    FORK: [
        "patches/xnu-12377/arm64-memorystatus-idle-warn.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/host-vm-stats-count-ratelimit.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/memwired-booter-size-accounting.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/xnuconfig-macos-pageout-balance.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/xnuconfig-macos-memorystatus-policy.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/switch-memorystatus-clean-warn.patch",
        "patches/xnu-12377/native-4k-block-split.patch",
        "patches/xnu-12377/native-4k-bootstrap-capacity.patch",
        "patches/xnu-12377/arm64-pmap-remove-batch.patch",
        "patches/xnu-12377/zzz-boot-progress.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/macos-user-address-space.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/payload-addon-release.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/memwired-kc-segment-release.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/payload-radix-root-at-startup.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/platform-error-name-address.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/gpupool-device-pager-close.patch",
        "patches/xnu-12377/native-quiet-managed-page-report.patch",
        "patches/xnu-12377/zzx-pmap-sync-64bit-pa.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/window-memory-excluded-ranges.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/window-outside-memory-adoption.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/payload-boot-memory-report.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/macos-droidvm-k27-parity.patch",
        "patches/xnu-12377/arm64-bcm2837-16k-option.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/macos-machine-config.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/kperf-timebase-scale-no-division.patch",
        "profiles/os/macos-27.3-26C62/patches/xnu-12377/timebase-user-scaled-read.patch",
        "profiles/arch/arm64e/patches/xnu/series",
        "profiles/arch/arm64e/configs/common.config",
        "profiles/os/macos-27.3-26C62/configs/macos.config",
        "patches/xnu-12377/arm64-aff2-mpidr-and-16cpus.patch",
        "patches/xnu-12377/bcm2837-machine-config.patch",
        "scripts/unixnu/kernel.py",
        "scripts/unixnu/patches.py",
        "scripts/unixnu/util.py",
        "scripts/unixnu/cli.py",
        "scripts/build-xnu-4k-baseline.sh",
    ],
    MU: ["Silicon/Xring/O1Pkg/O1Pkg.dsc.inc"],
    "liang1228/UniXNU-violin": [
        "scripts/stage9d/build_mali_kmd.py",
        "scripts/stage9d/build_stage9d_kernel.py",
    ],
    COMMON: [
        "patches/xnu/05-xring-o1-pmap-wc-and-sh-inner.patch",
        "drivers/ArmCpu/ArmCpu.cpp",
        "drivers/ArmCpu/LICENSE",
        "patches/xnu/01-xring-o1-smp-mpidr-mask.patch",
        "patches/xnu/02-xring-o1-max-cpus-10.patch",
        "patches/xnu/04-xring-o1-timebase-24mhz.patch",
        "drivers/XringPerf/XringMaliCsfPerf120V26b.cpp",
        "drivers/XringPerf/include/P6MaliSeedSyncCore.h",
    ],
    "UniXNU/DarwinBoot": ["DarwinBootPkg/Driver/BootArgs.h", "DarwinBootPkg/Driver/BootVideo.h"],
    XNU: [
        *KERNEL_TEXT,
        "osfmk/mach/host_info.h",
        "osfmk/kern/host.c",
        "osfmk/mach/vm_statistics.h",
        "osfmk/arm/arm_init.c",
        "osfmk/mach/vm_param.h",
        "osfmk/mach/vm_types.h",
        "osfmk/mach/arm/vm_types.h",
        "osfmk/arm/pmap/pmap.c",
        "osfmk/arm/pmap/pmap.h",
        "osfmk/arm64/sleh.c",
        "osfmk/vm/pmap.h",
        "osfmk/mach/arm/thread_status.h",
        "bsd/vm/vm_unix.c",
        "bsd/kern/kern_sysctl.c",
        "osfmk/vm/vm_resident.c",
        "iokit/Kernel/IOMemoryDescriptor.cpp",
        "osfmk/arm64/sptm/pmap/pmap.c",
        "osfmk/device/subrs.c",
        "libkern/stack_protector.c",
        "bsd/libkern/memchr.c",
        "osfmk/arm64/machine_routines.c",
        "pexpert/arm/pe_identify_machine.c",
        "osfmk/mach/machine.h",
        "pexpert/pexpert/arm64/board_config.h",
        "osfmk/mach/arm/vm_param.h",
        "osfmk/machine/asm.h",
        "osfmk/arm64/asm.h",
        "osfmk/arm/arch.h",
        "pexpert/pexpert/arm/consistent_debug.h",
        "pexpert/pexpert/arm/protos.h",
        "pexpert/pexpert/device_tree.h",
        "pexpert/gen/device_tree.c",
        "osfmk/kern/kalloc.h",
        "pexpert/pexpert/arm/boot.h",
        "pexpert/pexpert/arm64/boot.h",
        "pexpert/pexpert/boot.h",
    ],
    MALI: [
        "runtime/include/nm_mali_runtime.hpp",
        "runtime/src/nm_mali_runtime.cpp",
        "runtime/tests/test_nm_mali_runtime.cpp",
        OBJC,
    ],
}


def base(slug):
    rows = json.loads(LOCK.read_text("utf8")) + json.loads(
        (ROOT / "reports/p1-lock.json").read_text("utf8")
    )
    if slug == MU:
        rows = [
            json.loads(
                (
                    ROOT / "reports/refresh-20261229/ayyy7128--Mu-XringO1--d2056215c99d.json"
                ).read_text("utf8")
            )
        ]
        require(rows[0]["resolved_sha"] == "d2056215c99dee6fc2facd9a0a2dd2490889603b", "mu pin")
    if slug == FORK:
        rows = [
            json.loads(
                (ROOT / "reports/refresh-20261229/myendless1--UniXNU--bc32834191fd.json").read_text(
                    "utf8"
                )
            )
        ]
        require(
            rows[0]["resolved_sha"] == "bc32834191fd5708b6c8b925cc5646bff9af4aaf", "profile pin"
        )
    if slug == YANG:
        rows = [
            json.loads(
                (
                    ROOT / "reports/refresh-20261229/yanghoalin--UniXNU-jinghu--8fd49e15ecb4.json"
                ).read_text("utf8")
            )
        ]
        require(rows[0]["resolved_sha"] == "8fd49e15ecb4f781c9b8ce299a19310d1e54d314", "jinghu pin")
    if slug == GIT_W:
        rows = [
            dict(
                slug=slug,
                resolved_sha="c8dff95af823bd04181a583c03f3fbb954551c30",
                expected_ref="git version --build-options",
                license="GPL-2.0 (see COPYING)",
                url="https://github.com/" + slug,
            )
        ]
    if slug == LINUX:
        rows = [
            dict(
                slug=slug,
                resolved_sha="ec4bfec84a86f7dc056c3d44d7bf27e394e2c2d7",
                expected_ref="refs/heads/master",
                license="GPL-2.0 WITH Linux-syscall-note (individual headers apply)",
                url="https://github.com/" + slug,
            )
        ]
    matches = [x for x in rows if x["slug"] == slug]
    require(len(matches) == 1 and slug in FILES, "unknown or ambiguous source")
    item = matches[0]
    require(
        SHA.fullmatch(item["resolved_sha"]) and item["url"] == "https://github.com/" + slug,
        "identity",
    )
    return item


def inventory(slug, fetch=False):
    r = base(slug)
    folder = snapshot(r)
    sha = r["resolved_sha"]
    if slug == GIT_W:
        ids = GIT_FILES
    elif slug == LINUX:
        ids = LNX_FILES
    elif slug == MI:
        require(sha == "0b426219a9a24b56c1593ebc84edb8a3f3b897b0", "MiCode sha")
        text = git("ls-tree", sha + ":" + MI_DIR, cwd=folder / ".metadata")
        ids = {
            MI_DIR + line.split("\t")[1]: line.split()[2]
            for line in text.splitlines()
            if line.startswith("100644 blob ")
        }
    else:
        text = git("ls-tree", "-r", sha, cwd=folder / ".trees")
        require(text == (folder / ".index").read_text("utf8"), "source index changed")
        ids = {
            line.split("\t")[1]: line.split()[2]
            for line in text.splitlines()
            if line.startswith("100644 blob ")
        }
    if slug == FORK:
        script = "scripts/build-xnu-4k-baseline.sh"
        oid = "e183de2e2050c651ac761e3e54fd0f4033ce29f1"
        require("100755 blob " + oid + "\t" + script in text.splitlines(), "script blob")
        ids[script] = oid  # inspected as text only, never executed
    anchor = OUT / (slug.replace("/", "--") + ".json")
    if fetch:
        row = {k: r[k] for k in ("slug", "resolved_sha", "url", "license", "expected_ref")}
        row.update(
            files={},
            git_blob_ids={},
            source_obtained=False,
            remote_resolved=True,
            local_modifications=False,
            checked_utc=utc(),
            compiled=False,
            method=(
                "GitHub connector commit, per-path blob IDs and HTTPS text"
                if slug in (LINUX, GIT_W)
                else "HTTPS public text and pinned git ls-tree"
            ),
            availability="partial",
        )
    else:
        row = json.loads(anchor.read_text("utf8"))
        require(
            all(row[k] == r[k] for k in ("slug", "resolved_sha", "url", "license", "expected_ref"))
            and set(row["files"]) == set(row["git_blob_ids"]) == set(FILES[slug])
            and row["availability"] == "selected-source",
            "unexpected selection",
        )
    for p in FILES[slug]:
        if p not in OTHER_TEXT:
            cleanpath(p)
        require(p in ids, "path absent " + p)
        if fetch:
            if p in OTHER_TEXT:
                require((slug, ids[p]) == OTHER_TEXT[p], "extra source drift")
                dest = folder / p
                if not dest.exists():
                    url = f"https://raw.githubusercontent.com/{slug}/{sha}/{p}"
                    data = run(
                        "curl.exe",
                        "--fail",
                        "--silent",
                        "--show-error",
                        "--proto",
                        "=https",
                        "--max-time",
                        "22",
                        "--max-filesize",
                        "1048576",
                        "--connect-timeout",
                        "7",
                        url,
                    )
                    require(
                        b"\x00" not in data
                        and data.decode("utf8")
                        and hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() == ids[p],
                        "extra text",
                    )
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
                row["files"][p] = hashlib.sha256(dest.read_bytes()).hexdigest()
            else:
                row["files"][p] = raw(r, p)
            row["git_blob_ids"][p] = ids[p]
        data = (folder / p).read_bytes()
        require(
            hashlib.sha256(data).hexdigest() == row["files"][p]
            and ids[p]
            == row["git_blob_ids"][p]
            == hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest(),
            "file drift",
        )
        print(slug, p, len(data), flush=True)
    if fetch:
        row.update(source_obtained=True, availability="selected-source")
        output(anchor, row)
    return row


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--fetch", action="store_true")
    args = a.parse_args()
    for slug in FILES:
        inventory(slug, args.fetch)
