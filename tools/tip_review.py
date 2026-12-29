"""Pinned follow-up for two tip changes. No checkout, no submodule update, no script execution."""

from pathlib import Path
import argparse, json, hashlib, tomllib

if __package__:
    from . import upstream as up, os_records as r
else:
    import upstream as up, os_records as r
ROOT = up.ROOT
OUT = ROOT / "reports/tip-20261229"
MAIN = up.MAIN
FORK = "myendless1/UniXNU"
HEADS = {
    MAIN: "c06ca3c49d1a3e18144421c80aa4386181f73b8c",
    FORK: "324387f44c2f580043a719cf342329ec154811bc",
    "UniXNU/ArmSmmu4K": "1ed0093b003d6f90cbd2f93f01f2c27cb4afeaec",
    "UniXNU/NativeMetal": "53e5a785e897978dbbd2f6cfc839520ea3b910ad",
    "UniXNU/GopFramebuffer": "bef225b7055784c64dfe45be32a65a6fa9a50c04",
}
OLD = {
    MAIN: "71222d64edd2abc26488368adf49898a08c5b0ed",
    FORK: "bc32834191fd5708b6c8b925cc5646bff9af4aaf",
}
PROFILE = "profiles/os/macos-27.3-26C62/profile.toml"
BETA = "profiles/os/macos-27.3-26C5035r/profile.toml"
YANG = "8fd49e15ecb4f781c9b8ce299a19310d1e54d314"
FILES = {
    "UniXNU/ArmSmmu4K": ["LICENSE", "ArmSmmu4KLive.c", "ArmSmmu4KLive.h"],
    "UniXNU/GopFramebuffer": ["LICENSE", "NativeLegacyDisplay.cpp"],
    "UniXNU/NativeMetal": ["LICENSE", "README.md"],
    MAIN: ["LICENSE", "devices.toml", "docs/zh/devices/jinghu.md", BETA],
    FORK: ["LICENSE", ".gitmodules", PROFILE],
}
SUBS = ("drivers/GopFramebuffer", "drivers/NativeMetal", "kits/ArmSmmu4K")
need = up.require


def base(slug, sha):
    return dict(slug=slug, resolved_sha=sha, url="https://github.com/" + slug)


def text_index(slug, sha, fetch=False):
    job = base(slug, sha)
    directory = up.snapshot(job)
    need(fetch or (directory / ".index").is_file(), "missing index")
    data = up.tree(job)
    need((directory / ".index").read_text("utf8") == data, "tree drift")
    return {line.split("\t")[1]: line.split("\t")[0] for line in data.splitlines()}


def selection(slug, fetch=False):
    sha = HEADS[slug]
    job = base(slug, sha)
    ids = text_index(slug, sha, fetch)
    record = OUT / (slug.replace("/", "--") + ".json")
    folder = up.snapshot(job)
    if fetch:
        row = dict(
            **job,
            checked_utc=up.utc(),
            method="selected HTTPS text with git tree IDs",
            files={},
            git_blob_ids={},
            compiled=False,
            local_modifications=False,
        )
    else:
        row = r.parse_json(record.read_bytes())
        need(
            set(row["files"]) == set(FILES[slug])
            and set(row["git_blob_ids"]) == set(FILES[slug])
            and all(row[k] == v for k, v in job.items()),
            "tip lock",
        )
    for path in FILES[slug]:
        up.cleanpath(path)
        need(ids[path].startswith("100644 blob "), "tip path")
        if fetch:
            row["files"][path] = up.raw(job, path)
            row["git_blob_ids"][path] = ids[path].split()[2]
        data = (folder / path).read_bytes()
        oid = hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()
        need(
            r.digest(data) == row["files"][path]
            and oid == row["git_blob_ids"][path] == ids[path].split()[2],
            "tip content",
        )
        print(slug, path, len(data), flush=True)
    if fetch:
        row["license_file"] = "LICENSE"
        up.output(record, row)
    return folder, ids


def audit(fetch=False):
    table = r.parse_json((OUT / "heads.json").read_bytes())
    diffs = r.parse_json((OUT / "submodules.json").read_bytes())
    earlier = r.parse_json((ROOT / "reports/refresh-20261229/index.json").read_bytes())
    refs = {k: v["sha"] for k, v in earlier["p0"].items()}
    refs.update({FORK: OLD[FORK], "yanghoalin/UniXNU-jinghu": YANG})
    need(
        table["primary"] == len(earlier["p0"]) == 9 and len(table["rows"]) == len(refs) == 11,
        "scope",
    )
    need({x["repo"] for x in table["rows"]} == set(refs), "coverage")
    for item in table["rows"]:
        name = item["repo"]
        current = HEADS.get(name, refs[name])
        branch = {FORK: "feat/macos-27.3-26C62", up.MI: "dijun-v-oss"}.get(name, "main")
        need(
            item["branch"] == branch
            and item["current"] == current
            and item["comparison"] == refs[name]
            and item["match"] == (current == refs[name])
            and item["link"] == "https://github.com/" + name + "/commit/" + current,
            "tip evidence",
        )
    selected = {k: selection(k, fetch) for k in FILES}
    changes = {}
    before = {}
    for slug in (MAIN, FORK):
        a = text_index(slug, OLD[slug])
        before[slug] = a
        b = selected[slug][1]
        changes[slug] = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
    need(
        len(changes[MAIN]) == 67
        and [k for k in changes[MAIN] if not k.startswith("docs/")] == ["devices.toml"],
        "main changes",
    )
    need(
        set(changes[FORK])
        == {*SUBS, "scripts/build-native-metal-plugin.py", "scripts/build-boot-runtime.py"},
        "candidate changes",
    )
    need(
        PROFILE not in selected[MAIN][1]
        and selected[FORK][1][PROFILE] == before[FORK][PROFILE]
        and selected[MAIN][1][BETA] == before[MAIN][BETA],
        "build drift",
    )
    main_root = selected[MAIN][0]
    fork_root = selected[FORK][0]

    def device(folder):
        obj = tomllib.loads((folder / "devices.toml").read_text("utf8"))
        matches = [d for d in obj["device"] if d["name"] == "jinghu"]
        need(len(matches) == 1, "registry")
        return matches[0]

    dev = device(main_root)
    need(
        dev == device(up.snapshot(base(MAIN, OLD[MAIN])))
        and dev["revision"] == YANG
        and dev["os_profile"] == "macos-27.3-26C5035r"
        and "host validation only" in dev["title"],
        "registry update",
    )
    profile = tomllib.loads((fork_root / PROFILE).read_text("utf8"))
    need(
        profile["os"]["arch"] == "arm64e"
        and profile["ipsw"]["build"] == "26C62"
        and profile["ipsw"]["version"] == "27.3"
        and profile["os"]["target"] == "macosx",
        "candidate mismatch",
    )
    note = (main_root / "docs/zh/devices/jinghu.md").read_text("utf8")
    need("未启动平板" in note and "16 KiB" in note, "note")
    modules = (fork_root / ".gitmodules").read_text("utf8")
    components = {}
    for path in SUBS:
        name = path.split("/")[-1]
        repo = "UniXNU/" + name
        diff = diffs[name]["compare"]
        new = HEADS[repo]
        old = before[FORK][path].split()[-1]
        need(
            selected[FORK][1][path] == "160000 commit " + new
            and "https://github.com/" + repo + ".git" in modules
            and (diff["base"], diff["head"], diff["status"], diff["repository_full_name"])
            == (old, new, "ahead", repo)
            and not diff["too_large"],
            "component",
        )
        files = [x["filename"] for x in diff["files"]]
        need(files and set(files) <= set(selected[repo][1]), "component paths")
        components[name] = dict(
            old=old,
            new=new,
            changes=files,
            selected_texts=FILES[repo],
            comparison="https://github.com/" + repo + "/compare/" + old + "..." + new,
        )
    need(
        all(k.startswith("cpp/pm4-a740/") for k in components["NativeMetal"]["changes"])
        and "Adreno 740/750" in (selected["UniXNU/NativeMetal"][0] / "README.md").read_text("utf8"),
        "gpu target",
    )
    display = (selected["UniXNU/GopFramebuffer"][0] / "NativeLegacyDisplay.cpp").read_text("utf8")
    need(
        "struct DisplayMmioGuard" in display and "sheng_display_standby_mmio_enter" in display,
        "gop guard",
    )
    return dict(
        status="host-verified",
        device_verified=False,
        bootable=False,
        primary_count=9,
        tip_time=table["checked_utc"],
        changes=changes,
        commits=HEADS,
        components=components,
        jinghu_unchanged=True,
        main_profile=dev["os_profile"],
        candidate_build=profile["ipsw"]["build"],
        original_locks_modified=False,
        selected_texts=sum(map(len, FILES.values())),
        new_sources_executed=False,
        index_sha256={
            f: r.digest((OUT / f).read_bytes()) for f in ("heads.json", "submodules.json")
        },
    )


def render(data):
    lines = [
        "# 新增提交对照",
        "",
        "本次从 GitHub 逐个读取 9 个 P0 和两个关联项目的目标分支。"
        "核对时刻 "
        + data["tip_time"]
        + "。MiCode 采用 dijun-v-oss，正式版候选采用 feat/macos-27.3-26C62。"
        "相对当日较早的增量锁，9 个 P0 中只有主线前进。",
        "",
        "- [UniXNU 主线](https://github.com/UniXNU/UniXNU/commit/"
        + HEADS[MAIN]
        + ") 的 67 处差异均为设备登记与文档。"
        "jinghu 登记逐字段相同，仍指定 26C5035r。"
        "[同名设备的记录](https://github.com/UniXNU/UniXNU/blob/"
        + HEADS[MAIN]
        + "/docs/zh/devices/jinghu.md)"
        "提到 16 KiB 和 ARM64e，仅有主机工作。",
        "",
        "- [26C62 候选分支](https://github.com/myendless1/UniXNU/commit/" + HEADS[FORK] + ")"
        "变更 3 个组件指针和两个构建脚本。构建号、配置、内存补丁及解析器树对象未改。"
        "原候选检查仍指向 bc328341，未切换工程或运行两个新脚本。",
        "",
        "| 组件 | 变化 | 对 O80 的含义 |",
        "|---|---|---|",
    ]
    notes = {
        "GopFramebuffer": (
            "NativeLegacyDisplay 的显示寄存器访问条件",
            "涉及 sheng 待机时序，无法确认 O80 退出固件后的扫描输出",
        ),
        "NativeMetal": ("pm4-a740 渲染实现", "对应 Adreno 740/750，不能填补 G925 Metal 的空缺"),
        "ArmSmmu4K": (
            "4 KiB 实时映射代码与测试",
            "只能参考记录粒度和边界，不能据此假设 O80 有可用的 DMA 映射",
        ),
    }
    for k, row in data["components"].items():
        lines.append(f'| [{k}]({row["comparison"]}) | {notes[k][0]} | {notes[k][1]} |')
    return "\n".join(
        lines
        + [
            "",
            "按路径核对 Git 树、GitHub 子模块比较记录及 14 份本地文本。"
            "部分文件只比对象与变更路径，未逐一阅读全部正文。未获取发行包或系统文件。",
            "",
            "[各分支](heads.json) · [差异与哈希](summary.json) · [此前的 P0 记录](../refresh-20261229/index.md)",
            "",
        ]
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    r.publish(
        OUT, "summary", dict(status="incomplete", device_verified=False), "# 新增提交核对未完成\n"
    )
    result = audit(args.fetch)
    r.publish(OUT, "summary", result, render(result))
    print(
        "GitHub branches",
        result["primary_count"],
        result["main_profile"],
        result["candidate_build"],
    )
