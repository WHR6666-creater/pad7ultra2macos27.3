"""2026-12-29 public metadata refresh. Frozen P0 baseline remains untouched.
Run --fetch to materialize pinned text and trees, otherwise verify local copies only.
"""

import json, hashlib, sys, tomllib, re, time, argparse

if __package__:
    from .os_records import parse_json, publish
else:
    from os_records import parse_json, publish
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if __package__:
    from .upstream import (
        ROOT,
        REF,
        LOCK,
        MAIN,
        MU,
        MI,
        COMMON,
        ONE,
        VIOLIN,
        LINUX,
        WIN,
        DARWIN,
        git,
        raw,
        tree,
        utc,
        resolve,
        require,
        output,
        snapshot,
        catalog,
        SHA,
        run,
    )
else:
    from upstream import (
        ROOT,
        REF,
        LOCK,
        MAIN,
        MU,
        MI,
        COMMON,
        ONE,
        VIOLIN,
        LINUX,
        WIN,
        DARWIN,
        git,
        raw,
        tree,
        utc,
        resolve,
        require,
        output,
        snapshot,
        catalog,
        SHA,
        run,
    )

YH = "yanghoalin/UniXNU-jinghu"
OUT = ROOT / "reports/refresh-20261229"
PIN = {
    MU: "d2056215c99dee6fc2facd9a0a2dd2490889603b",
    MAIN: "71222d64edd2abc26488368adf49898a08c5b0ed",
    YH: "8fd49e15ecb4f781c9b8ce299a19310d1e54d314",
}
MUFILES = [
    "LICENSE",
    "README.md",
    "Silicon/Xring/O1Pkg/Include/O1DynamicRam.h",
    "Platforms/Xiaomi/jinghuPkg/Library/MemoryMapLib/MemoryMapLib.c",
    "Platforms/Xiaomi/jinghuPkg/Library/SmBiosTableLib/SmBiosTableLib.c",
    "Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.c",
    "Platforms/Xiaomi/jinghuPkg/Include/DXE.inc",
    "Platforms/Xiaomi/jinghuPkg/jinghu.dsc",
]
FILES = {
    MU: MUFILES,
    MAIN: [
        "LICENSE",
        ".gitmodules",
        "components.toml",
        "devices.toml",
        "docs/.vitepress/device-records/jinghu.toml",
        "profiles/os/macos-27.3-26C5035r/profile.toml",
        "profiles/os/macos-27.3-26C5035r/patches/xnu/series",
        "scripts/unixnu/profiles.py",
        "scripts/unixnu/config.py",
        "profiles/arch/arm64e/profile.toml",
        "package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.c",
        "package/UniXNUPkg/Library/UniXNULib/Config.c",
    ],
    YH: [
        "LICENSE",
        "README.md",
        "docs/inspection.md",
        "board.toml",
        "target.toml",
        "feeds.toml",
        "sources.json",
        "porting.toml",
        "unixnu.lock",
        "firmware/window.c",
        "fixtures/firmware.json",
        "tools/ram.py",
        "fixtures/o80.json",
    ],
    COMMON: [
        "drivers/XringPower/" + p
        for p in [
            "XringBatteryFastChargeV22.cpp",
            "XringBatteryV2FixCore.h",
            "XringFastChargeCore.h",
            "XringPdSinkCore.h",
            "XringChargePumpCore.h",
        ]
    ]
    + [
        "drivers/XringPerf/include/" + p
        for p in ["XringPowerSnapshot.h", "XringThermalLevelCore.h", "PlanCDvfsPolicyV95Core.h"]
    ]
    + ["drivers/XringPerf/XringPmControllerPerf120V95.cpp"],
    WIN: [
        "drivers/battery/o1batt.c",
        "drivers/battery/o1batt_core.h",
        "drivers/rtc_thermal/o1rtctherm_core.h",
    ],
    ONE: [
        "LICENSE",
        "boot/darwin/ErhaiMemoryFdt.c",
        "boot/darwin/ErhaiMemoryFdt.h",
        "boot/darwin/MemoryHandoff.inc",
        "boot/darwin/DarwinLoader.c",
        "tests/boot/test_dynamic_memory.py",
        "tools/erhai-memory.py",
        "pins/apple.lock.toml",
        "pins/kernel.lock.toml",
        "CHANGELOG.md",
    ],
}
FORKS = {
    "myendless1/UniXNU": "bc32834191fd5708b6c8b925cc5646bff9af4aaf",
    "myendless1/UniXNU-sheng": "d826b1de9a32c31aec90f060b6983eaa5e3aa622",
    "myendless1/XnuPrelink": "a16e1e59edf494ceb82bf96279b5aa942d7d89e2",
    "myendless1/QcaBluetooth": "c5d4b3061b930b7a04be6116d2bb34b3e5844249",
}
TAGS = {
    "v1.0.0": (
        "54b89aafbf1b1caea909db38ba2e88a7b48cdd01",
        "4c19514fc7847b5dd0d81e6828c0347e28923fb3",
    ),
    "v1.0.1": (
        "840bd1e0487a1dee9d44a90cd804c6bda0d5cf9f",
        "c19de4b5e850b762a1ce3d471b4d2b8133ddfad8",
    ),
}
FILES.update(
    {
        "myendless1/UniXNU": [
            ".gitmodules",
            "LICENSE",
            "scripts/unixnu/profiles.py",
            "profiles/os/macos-27.3-26C62/profile.toml",
            "profiles/os/macos-27.3-26C62/patches/xnu/series",
            "profiles/os/macos-27.3-26C62/patches/xnu-12377/window-outside-memory-adoption.patch",
            "profiles/os/macos-27.3-26C5035r/profile.toml",
        ],
        "myendless1/UniXNU-sheng": ["board.toml", ".gitmodules", "LICENSE"],
        "myendless1/XnuPrelink": ["LICENSE"],
        "myendless1/QcaBluetooth": ["LICENSE"],
    }
)
FILES["myendless1/UniXNU"].extend(
    "profiles/os/macos-27.3-26C62/patches/xnu-12377/" + p + ".patch"
    for p in (
        "macos-shared-region-size",
        "memwired-booter-size-accounting",
        "macos-swapin-io-priority",
        "host-vm-stats-count-ratelimit",
    )
)
FILES[ONE].extend(
    [
        "tests/boot/memory_oracle.py",
        "tests/boot/test_dynamic_memory.c",
        "tests/boot/test_memory_map.py",
        "boards/erhai/board.toml",
        "README.md",
        "docs/ARCHITECTURE.md",
    ]
)
FILES[WIN].extend(["drivers/audio/o1audio_portcls.h", "drivers/audio/o1audio_smartpa.h"])
FILES[LINUX] = [
    "rootfs-overlay/etc/pipewire/pipewire.conf.d/50-jinghu-speaker.conf",
    "rootfs-overlay/usr/local/bin/jinghu-audio-init.sh",
    "rootfs-overlay/etc/systemd/system/jinghu-audio-init.service",
]
FILES["myendless1/UniXNU"].append("profiles/arch/arm64e/profile.toml")


def parsed_tree(data):
    return {x.split("\t")[1]: x.split("\t")[0].split()[2] for x in data.splitlines() if "\t" in x}


def get_file(r, p, expected):
    require(p in FILES[r["slug"]], "unselected path")
    d = snapshot(r) / p
    if not d.exists():
        if p in ("unixnu.lock", FILES[LINUX][-1]):
            url = f"https://raw.githubusercontent.com/{r['slug']}/{r['resolved_sha']}/{p}"
            b = run(
                "curl.exe",
                "--silent",
                "--show-error",
                "--fail",
                "--proto",
                "=https",
                "--connect-timeout",
                "7",
                "--max-time",
                "20",
                "--max-filesize",
                "350000",
                url,
            )
            txt = b.decode("utf8")
            require(0 < len(b) <= 350000 and "\x00" not in txt, "invalid text")
            if p == "unixnu.lock":
                tomllib.loads(txt)
            else:
                require("[Unit]" in txt and "[Service]" in txt, "service metadata")
            require(
                hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest() == expected,
                "selected text mismatch",
            )
            d.parent.mkdir(parents=True, exist_ok=True)
            d.write_bytes(b)
        else:
            raw(r, p)
    b = d.read_bytes()
    require(
        hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest() == expected, "content mismatch " + p
    )
    return hashlib.sha256(b).hexdigest()


def pull(slug, sha, ref):
    row = dict(
        slug=slug,
        url="https://github.com/" + slug,
        expected_ref=ref,
        resolved_sha=sha,
        checked_utc=utc(),
        files={},
        blob_ids={},
        errors={},
        license="unknown",
        local_modifications=False,
        compiled=False,
        method="anonymous HTTPS blobless tree, git ls-tree, raw text, Git blob + SHA-256",
    )
    require(SHA.fullmatch(sha), "bad SHA")
    for attempt in range(2):
        try:
            data = tree(row)
            break
        except (ValueError, OSError) as e:
            if attempt:
                raise
            time.sleep(1)
    treeids = parsed_tree(data)
    row["gitlinks"] = {
        line.split("\t")[1]: line.split("\t")[0].split()[2]
        for line in data.splitlines()
        if line.startswith("160000 commit ")
    }
    if slug == ONE:
        row["annotated_tag_sha"] = TAGS[ref][0]
    if slug in (MAIN, "myendless1/UniXNU"):
        row["macos_profiles"] = sorted(
            p for p in treeids if re.fullmatch(r"profiles/os/macos-[^/]+/profile.toml", p)
        )

    def one(p):
        if p not in treeids:
            return p, None, "path absent in tree"
        for attempt in range(2):
            try:
                return p, get_file(row, p, treeids[p]), None
            except (OSError, ValueError) as exc:
                if attempt:
                    return p, None, str(exc)[:240]
                time.sleep(1)

    with ThreadPoolExecutor(3) as ex:
        for p, digest, error in ex.map(one, FILES[slug]):
            if error:
                row["errors"][p] = error
            else:
                row["files"][p] = digest
                row["blob_ids"][p] = treeids[p]
    lic = snapshot(row) / "LICENSE"
    if slug in (WIN, COMMON, LINUX):
        row["license"] = next(
            a["license"] for a in json.loads(LOCK.read_text("utf8")) if a["slug"] == slug
        )
    if lic.is_file():
        s = lic.read_text("utf8")
        if "BSD-2-Clause-Patent" in s or "BSD-2-Clause Plus Patent" in s:
            row["license"] = "BSD-2-Clause-Patent"
        elif "MIT License" in s:
            row["license"] = "MIT"
        elif "Valid-License-Identifier: GPL-2.0" in s:
            row["license"] = "GPL-2.0 (license file, per-path terms not inferred)"
    row["source_obtained"] = bool(row["files"])
    row["remote_resolved"] = True
    row["availability"] = "partial" if row["errors"] else "selected-source"
    dest = OUT / (slug.replace("/", "--") + "--" + sha[:12] + ".json")
    output(dest, row)
    print(slug, sha, len(row["files"]), row["errors"], flush=True)
    return row


TIPS = {
    "UniXNU/UniXNU": {
        "ref": "HEAD",
        "sha": "71222d64edd2abc26488368adf49898a08c5b0ed",
        "commit_utc": "2026-12-28T22:18:15Z",
    },
    "ayyy7128/Mu-XringO1": {
        "ref": "HEAD",
        "sha": "d2056215c99dee6fc2facd9a0a2dd2490889603b",
        "commit_utc": "2026-12-27T14:11:28Z",
    },
    "ayyy7128/jinghu-linux": {
        "ref": "HEAD",
        "sha": "592599bcb171bcc1840cb4dfe0aa0816c29fdad2",
        "commit_utc": "2026-12-26T10:26:02Z",
    },
    "ayyy7128/O1-WoA-Drivers": {
        "ref": "HEAD",
        "sha": "b3fec281e2fbdb24ae8d24b7b5734ba7933235fc",
        "commit_utc": "2026-12-26T11:10:33Z",
    },
    "MiCode/Xiaomi_Kernel_OpenSource": {
        "ref": "refs/heads/dijun-v-oss",
        "sha": "0b426219a9a24b56c1593ebc84edb8a3f3b897b0",
        "commit_utc": "2025-08-16T11:00:47Z",
    },
    "liang1228/UniXNU-violin": {
        "ref": "HEAD",
        "sha": "a098e1f93b9424e20e7449a4d91c9d0248af3c5b",
        "commit_utc": "2026-12-23T16:05:27Z",
    },
    "liang1228/UniXNU-xring-o1-common": {
        "ref": "HEAD",
        "sha": "42939304126d8d211d0a5f234c2f0ec7cd6487be",
        "commit_utc": "2026-12-23T16:04:09Z",
    },
    "UniXNU/DarwinBoot": {
        "ref": "HEAD",
        "sha": "e27fa7b0708023282b7bc9850e2b913efe96b51c",
        "commit_utc": "2026-12-26T20:34:09Z",
    },
    "yzddmr6/onepluspad-2pro-macos": {
        "ref": "HEAD",
        "sha": "c19de4b5e850b762a1ce3d471b4d2b8133ddfad8",
        "commit_utc": "2026-12-28T17:29:50Z",
    },
}
MI_BLOBS = {
    "xring-dts/O1/soc/O1.dtsi": "6eaa87be9d7fd6ef82657ca3d76e2dc66f2ea01d",
    "xring-dts/O1/soc/O1_basic.dts": "934f298b4bae891fab8c0c06e69b914813cc2c07",
    "xring-dts/O1/soc/O1_cpu.dtsi": "0b400ddd1f17ebbacd08483410e3b0e62d90aaa9",
    "xring-dts/O1/soc/O1_dvfs_gov.dtsi": "cf54f42d9a9032ba0164f6ae675e1898fa6f1af0",
    "xring-dts/O1/soc/O1_thermal.dtsi": "c877ad33d6bf2a4f02d1b151bd618a63f462b135",
}
FILES[MI] = list(MI_BLOBS)


def more_mi():
    sha = TIPS[MI]["sha"]
    row = dict(
        slug=MI,
        url="https://github.com/" + MI,
        expected_ref="refs/heads/dijun-v-oss",
        resolved_sha=sha,
        checked_utc=utc(),
        files={},
        blob_ids=MI_BLOBS,
        errors={},
        license="unknown",
        local_modifications=False,
        compiled=False,
        method="GitHub contents API O1/soc only, selected raw text, Git blob + SHA-256",
    )

    for p, d in MI_BLOBS.items():
        try:
            row["files"][p] = get_file(row, p, d)
        except (ValueError, OSError) as e:
            row["errors"][p] = str(e)[:240]
    row.update(
        remote_resolved=True,
        source_obtained=bool(row["files"]),
        availability="partial" if row["errors"] else "selected-source",
    )
    output(OUT / (MI.replace("/", "--") + "--" + sha[:12] + ".json"), row)
    print(MI, sha, len(row["files"]), row["errors"], flush=True)


def first():
    catalog()
    more_mi()
    old = {r["slug"]: r for r in json.loads(LOCK.read_text("utf8"))}
    queue = [(s, v, "HEAD @ 2026-12-29T03:39Z") for s, v in PIN.items()]
    queue += [(s, old[s]["resolved_sha"], "P0 fixed 2026-12-27") for s in (WIN, COMMON, LINUX)]
    queue += [(s, sha, "refs/heads/feat/macos-27.3-26C62") for s, sha in FORKS.items()] + [
        (ONE, pair[1], tag) for tag, pair in TAGS.items()
    ]
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(lambda x: pull(*x), queue))


def manifest(slug, sha):
    return OUT / (slug.replace("/", "--") + "--" + sha[:12] + ".json")


def blob(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def expected():
    # All mutable upstream refs were resolved on 29 December, not followed offline.
    return [
        *PIN.items(),
        *((s, TIPS[s]["sha"]) for s in (WIN, COMMON, LINUX, MI)),
        *FORKS.items(),
        *((ONE, x[1]) for x in TAGS.values()),
    ]


def validate_row(r, slug, sha, ids):
    require(
        r["url"] == "https://github.com/" + slug and r["slug"] == slug and r["resolved_sha"] == sha,
        "unexpected provenance",
    )
    require(
        r["availability"] == "selected-source"
        and not r["errors"]
        and not r["local_modifications"]
        and r["remote_resolved"]
        and r["source_obtained"],
        "partial or unverified selection",
    )
    require(set(r["files"]) == set(r["blob_ids"]) == set(FILES[slug]), "missing or extra path")
    if slug == ONE:
        require(
            TAGS.get(r["expected_ref"]) == (r.get("annotated_tag_sha"), sha),
            "unexpected tag/peeled commit",
        )
    for name in FILES[slug]:
        require(
            r["blob_ids"][name] == ids[name]
            and SHA.fullmatch(ids[name])
            and re.fullmatch("[0-9a-f]{64}", r["files"][name]),
            "file digest " + name,
        )


def verify_selection(slug, sha):
    r = parse_json(manifest(slug, sha).read_bytes())
    base = REF / slug / sha
    if slug == MI:
        ids = MI_BLOBS
    else:
        data = git("ls-tree", "-r", sha, cwd=base / ".trees")
        require((base / ".index").read_text("utf8") == data, "cached tree index differs")
        ids = parsed_tree(data)
        links = {
            l.split("\t")[1]: l.split("\t")[0].split()[2]
            for l in data.splitlines()
            if l.startswith("160000 commit ")
        }
        require(links == r["gitlinks"], "gitlinks differ")
    validate_row(r, slug, sha, ids)
    for path, d in r["files"].items():
        b = (base / path).read_bytes()
        require(
            hashlib.sha256(b).hexdigest() == d and blob(b) == ids[path],
            "local hash mismatch " + path,
        )
    return r


def delta_one(old, new):
    prev = next(x for x in old if x["slug"] == ONE and x["expected_ref"] == "refs/tags/v0.17.0")
    ids = parsed_tree(git("ls-tree", "-r", new["resolved_sha"], cwd=snapshot(new) / ".trees"))
    comparison = {}
    for p, h in sorted(prev["files"].items()):
        b = (snapshot(prev) / p).read_bytes()
        require(hashlib.sha256(b).hexdigest() == h, "old reference changed")
        comparison[p] = {
            "v017_blob": blob(b),
            "new_blob": ids.get(p),
            "same": ids.get(p) == blob(b),
        }
    names = [
        p
        for p in comparison
        if p.startswith(("tests/boot/", "kernel/patches/", "boot/darwin/"))
        or p == "tools/erhai-memory.py"
    ]
    require(
        len(names) == 12 and all(comparison[p]["same"] for p in names),
        "memory code or tests changed, review required",
    )
    sources = tomllib.loads((snapshot(new) / "pins/apple.lock.toml").read_text("utf8"))["source"]
    require(set(sources) == {"26C91"}, "OnePlus build changed")
    return dict(
        tag=new["expected_ref"],
        annotated_tag_sha=new["annotated_tag_sha"],
        commit=new["resolved_sha"],
        same_memory_paths=names,
        apple_builds=sorted(sources),
        comparison=comparison,
        comparison_method="v0.17.0 SHA-256 and Git blobs vs pinned git ls-tree; no installer or image",
    )


def refresh():
    catalog()
    old = json.loads(LOCK.read_text("utf8"))
    base = {
        r["slug"]: r["resolved_sha"]
        for r in old
        if r["slug"] != ONE or r["expected_ref"] == "refs/tags/v0.17.0"
    }
    require(set(TIPS) == set(base) and len(base) == 9, "P0 scope")
    require(all(TIPS[s]["sha"] == PIN[s] for s in [MU, MAIN]), "tip mismatch")
    require(TIPS[ONE]["sha"] == TAGS["v1.0.1"][1], "tip/tag mismatch")
    rows = [verify_selection(s, v) for s, v in expected()]
    main = next(r for r in rows if r["slug"] == MAIN)
    rec = [
        d
        for d in tomllib.loads((snapshot(main) / "devices.toml").read_text("utf8"))["device"]
        if d["name"] == "jinghu"
    ]
    require(
        len(rec) == 1
        and rec[0]["repository"] == YH
        and rec[0]["revision"] == PIN[YH]
        and rec[0]["os_profile"] == "macos-27.3-26C5035r",
        "registry mismatch",
    )
    p0 = {s: {**x, "baseline": base[s], "changed": x["sha"] != base[s]} for s, x in TIPS.items()}
    lock = [
        {
            "file": manifest(s, v).name,
            "sha256": hashlib.sha256(manifest(s, v).read_bytes()).hexdigest(),
        }
        for s, v in expected()
    ]
    return dict(
        kind="public-source-audit",
        device_verified=False,
        as_of_utc="2026-12-29T03:39:00Z",
        tip_method="GitHub commits API; OnePlus tags and supplemental branches cross-checked by git ls-remote",
        baseline_sha256=hashlib.sha256(LOCK.read_bytes()).hexdigest(),
        p0=p0,
        selections=lock,
        changed=sorted(s for s, x in p0.items() if x["changed"]),
        checked_texts=sum(len(r["files"]) for r in rows),
        registry=rec[0],
        oneplus=[delta_one(old, r) for r in rows if r["slug"] == ONE],
        blocked=[
            "No O80 device logs",
            "No local 26C62 artifact and matching ABI",
            "No physical device access",
        ],
    )


def render(r):
    rows = [
        "# 12 月 29 日 GitHub 增量核对",
        "",
        "2026 年 12 月 29 日复核原表 9 个 P0。对照 12 月 27 日的 10 个引用，一加取 v0.17.0 作为新旧分界。"
        "仅 MiCode 指定 dijun-v-oss，其余比较默认分支。原清单、原锁与本地板级配置保留。",
        "",
        "| 项目 | 原提交 | 12 月 29 日提交 | 比较 |",
        "|---|---|---|---|",
    ]
    for s, d in sorted(r["p0"].items()):
        rows.append(
            f'| {s} | {d["baseline"][:12]} | [{d["sha"][:12]}](https://github.com/{s}/tree/{d["sha"]}) | '
            + ("变化" if d["changed"] else "一致")
            + " |"
        )
    rows.extend(
        [
            "",
            "## 影响",
            "",
            "- Mu 的 LiveFDT 逻辑调整 Bank1 长度，不能凭此放行 Bank0 孔洞或高位 Bank2。",
            f"- 主线登记 [yanghoalin 的 O80 工程](https://github.com/{YH}/tree/{PIN[YH]})。登记说明仅在主机验证，目标仍为 26C5035r。与本地同名工程分开存放。",
            "- Issue #430 对应的四个分支另存。其 26C62 元数据来自 sheng 适配，不能代替目标板产物、ABI 或启动证据。",
            "- 一加两个新标签的内存交接源码、测试、工具与内存相关补丁共 12 个路径在每版均与 v0.17.0 逐一同 blob。苹果输入清单只列 26C91。",
            "",
            "| 一加版本 | 附注标签对象 | 解引用提交 |",
            "|---|---|---|",
        ]
    )
    for item in r["oneplus"]:
        rows.append(
            f'| [{item["tag"]}](https://github.com/{ONE}/releases/tag/{item["tag"]}) | {item["annotated_tag_sha"]} | {item["commit"]} |'
        )
    rows.extend(
        [
            "",
            "## 复算范围",
            "",
            f'本次单列 {len(r["selections"])} 个版本记录，共核对 {r["checked_texts"]} 个选读文件。相同内容跨版本分别核对。'
            "仅查看公开文本和树对象。树指针使用 git ls-tree，MiCode 仅核对必要设备树 include 的 GitHub API 对象编号。"
            "所有选读文件重算 Git blob 与 SHA-256。核验通过只表明与锁定内容一致。",
            "",
            "运行 `python tools/refresh_20261229.py` 利用本地缓存复核锁定快照。加 `--fetch` 仅补取指定版本，不能用于追随浮动分支。",
            "原始索引与基线锁仍可独立执行。详见 [逐项差异](index.json)。",
            "",
        ]
    )
    return "\n".join(rows)


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fetch", action="store_true")
    a = p.parse_args()
    try:
        if a.fetch:
            first()
        r = refresh()
        publish(OUT, "index", r, render(r))
        print(
            "P0",
            len(r["p0"]),
            "changed",
            len(r["changed"]),
            "secondary locks",
            len(r["selections"]),
            "texts",
            r["checked_texts"],
        )
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        print("offline refresh not verified:", type(exc).__name__, str(exc)[:120], file=sys.stderr)
        publish(
            OUT,
            "index",
            {"status": "blocked", "device_verified": False, "reason": type(exc).__name__},
            "# 增量核对受阻\n\n本次未通过。请检查公开文本、树对象与锁文件。\n",
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(cli())
