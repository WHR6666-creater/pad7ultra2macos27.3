"""Read just version and ABI metadata from pinned Format 2 TOML layers.

No upstream script is imported. This tool does not resolve hardware configuration,
write a board file, download any Apple asset or run a build.
"""
from __future__ import annotations

import argparse
import re
import tomllib
from pathlib import Path

if __package__:
    from . import os_gate as gate
    from .os_records import digest, parse_json, publish, read_bytes
else:
    import os_gate as gate
    from os_records import digest, parse_json, publish, read_bytes

MAIN = "UniXNU/UniXNU"
SOC = "liang1228/UniXNU-xring-o1-common"
VIOLIN = "liang1228/UniXNU-violin"
ONE = "yzddmr6/onepluspad-2pro-macos"
PIN = re.compile("[a-f0-9]{40}")
LABEL = re.compile(r"macos-[0-9][A-Za-z0-9.-]*")
ROOT = Path(__file__).resolve().parents[1]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def select(wanted, names):
    require(isinstance(wanted, str) and LABEL.fullmatch(wanted), "unsupported.os_selector")
    if wanted in names:
        return wanted
    matches = [name for name in names if name.startswith((wanted + ".", wanted + "-"))]
    require(len(matches) == 1, "profile.absent_or_ambiguous")
    return matches[0]


def indexed_profiles(index):
    return set(re.findall(r"\tprofiles/os/(macos-[A-Za-z0-9.-]+)/profile\.toml\r?$", index, re.MULTILINE))


def resolve(profile, layers):
    """Read individual values using Format 2 precedence and dotted removals."""
    require(len(layers) == 4 and layers[-1].get("schema_version") == 2, "invalid.format")
    selected = [doc.get("os_overrides", {}).get(profile, {}) for doc in layers]
    removals = next((s["remove"] for s in reversed(selected) if "remove" in s), [])
    require(isinstance(removals, list) and all(type(r) is str for r in removals), "invalid.remove")

    def get(dotted):
        if any(dotted == r or dotted.startswith(r + ".") for r in removals):
            return None
        for layer in reversed([*layers, *selected]):
            node = layer
            for key in dotted.split("."):
                require(isinstance(node, dict), "invalid.layer")
                if key not in node:
                    break
                node = node[key]
            else:
                return node
        return None

    value = {field: get(field) for field in (
        "arch.page_size", "os.arch", "os.name", "os.target", "os.darwin",
        "os.xnu_version", "os.xnu_revision", "ipsw.version", "ipsw.build",
        "payload.runtime.build", "kernel.prelink.kernelcache_sha256", "components.include",
        "board.name", "board.example", "kernel.defconfig",
    )}
    value["selected_profile"] = profile
    value["base_profile_build"] = layers[2].get("ipsw", {}).get("build")
    value["default_profile"] = layers[3]["board"]["os_profile"]
    value["os.abi_entries"] = len(get("os.abi")) if isinstance(get("os.abi"), list) else None
    value["profile_name_preserved_after_build_change"] = value["base_profile_build"] != value["ipsw.build"]
    issues = []
    if (value["ipsw.version"], value["ipsw.build"]) != gate.TARGET:
        issues.append("ipsw.target_not_confirmed")
    if value["payload.runtime.build"] not in (None, value["ipsw.build"]):
        issues.append("payload.runtime.build_conflict")
    if value["profile_name_preserved_after_build_change"]:
        # Changing build text alone cannot requalify the prelink or user-space assets.
        if value["kernel.prelink.kernelcache_sha256"] == layers[2].get("kernel", {}).get("prelink", {}).get("kernelcache_sha256"):
            issues.append("kernel.prelink.inherited_digest_or_missing")
        if get("ipsw.url") == layers[2].get("ipsw", {}).get("url"):
            issues.append("ipsw.inherited_locator_or_missing")
    if not value["os.abi_entries"]:
        issues.append("profile.abi_evidence_missing")
    if value["os.arch"] != get("arch.name") or value["os.arch"] not in ("arm64", "arm64e"):
        issues.append("profile.arch_conflict")
    if value["os.target"] != "macosx":
        issues.append("profile.wrong_os")
    if value["board.example"] is not False:
        issues.append("board.inspection_only")
    value["blocked"] = sorted(issues)
    return value


def oneplus(source, kernel):
    """Narrow comparison, unrelated board resources are intentionally not read."""
    require(len(source["source"]) == 1, "oneplus.source_ambiguous")
    build, record = next(iter(source["source"].items()))
    require(record["build"] == build and all(row["source"] == build for row in source["member"]),
            "oneplus.inconsistent_build")
    require(PIN.fullmatch(kernel["xnu"]["commit"]), "oneplus.invalid_kernel_pin")
    return {
        "product": record["product"], "build": build, "xnu_version": kernel["xnu"]["version"],
        "xnu_revision": kernel["xnu"]["commit"], "role": "comparison-only",
    }


def inspect(root=ROOT, selector="macos-27"):
    lock = parse_json(b'{"rows":' + read_bytes(root / "repo-lock.json") + b"}")["rows"]
    sources, pins = {}, {}

    def row(slug, ref="HEAD"):
        found = [item for item in lock if item["slug"] == slug and item["expected_ref"] == ref]
        require(len(found) == 1, "lock.missing_or_ambiguous")
        item = found[0]
        require(item["remote_resolved"] is True and item["source_obtained"] is True and
                item["local_modifications"] is False and PIN.fullmatch(item["resolved_sha"]), "lock.not_clean")
        pins[slug + "@" + ref] = item["resolved_sha"]
        return item

    def base(item):
        return root / "refs" / item["slug"] / item["resolved_sha"]

    def doc(item, name):
        path = base(item) / name if item else root / "boards/jinghu" / name
        raw = read_bytes(path)
        sha = digest(raw)
        if item:
            require(sha == item["files"].get(name), "lock.file_digest_mismatch")
        sources[path.relative_to(root).as_posix()] = sha
        return tomllib.loads(raw.decode("utf8"))

    main, soc, violin = row(MAIN), row(SOC, "parent:feeds.toml"), row(VIOLIN)
    index = read_bytes(base(main) / ".index").decode("utf8")
    names = indexed_profiles(index)
    profile = select(selector, names)
    os_doc = doc(main, f"profiles/os/{profile}/profile.toml")
    arch = os_doc["os"]["arch"]
    require(arch in ("arm64", "arm64e"), "invalid.arch")
    layers = [doc(main, f"profiles/arch/{arch}/profile.toml"), doc(soc, "soc.toml"), os_doc]
    results = {}
    for owner, expected in ((None, "jinghu"), (violin, "violin")):
        board = doc(owner, "board.toml")
        require(board["board"]["name"] == expected, "board.name_conflict")
        feeds = [item for item in doc(owner, "feeds.toml")["source"]
                 if item["kind"] == "soc" and item["name"] == board["board"]["soc_source"]]
        require(len(feeds) == 1 and feeds[0]["commit"] == soc["resolved_sha"] and
                feeds[0]["git"] == f"https://github.com/{SOC}.git" and
                feeds[0]["name"] == layers[1]["soc"]["name"], "soc.feed_conflict")
        selected = resolve(profile, [*layers, board])
        components = selected["components.include"]
        require(isinstance(components, list) and all(gate._id(name) for name in components), "invalid.components")
        selected["component_source_pins"] = {
            name: next((v for k, v in main["gitlinks"].items() if k.split("/")[-1] == name), None)
            for name in components
        }
        if not all(isinstance(pin, str) and PIN.fullmatch(pin)
                   for pin in selected["component_source_pins"].values()):
            selected["blocked"].append("component.source_pin_missing")
        results[expected] = selected

    for tag in ("v0.15.0", "v0.17.0"):
        item = row(ONE, "refs/tags/" + tag)
        results[tag] = oneplus(doc(item, "pins/apple.lock.toml"), doc(item, "pins/kernel.lock.toml"))
    return {
        "schema_version": 1, "status": "blocked", "selector": selector,
        "macos_profiles": sorted(names), "source_pins": pins, "inputs_sha256": sources,
        "versions": results, "device_verified": False,
        "blocked": sorted([*results["jinghu"]["blocked"], "artifact.not_supplied", "abi.review_required"]),
    }


def render(result):
    if "versions" not in result:
        return (f"# 系统版本静态核对\n\n指定选择器 {result.get('selector') or '无效'} 的核对已阻断，"
                f"原因是 {', '.join(result['blocked'])}。未回退到其他构建。\n")
    versions = result["versions"]
    j = versions["jinghu"]
    lines = [
        "# 系统版本静态核对", "",
        f"主线选择器 {result['selector']} 在所锁目录中命中 {j['selected_profile']}。"
        "当前状态为 **blocked**。以下值取自本地源文件，未执行上游脚本或读取系统镜像。", "",
        "| 配置来源 | 最终配置版本 | 构建号 | XNU 源码 |", "| --- | --- | --- | --- |",
    ]
    for board in ("jinghu", "violin"):
        item = versions[board]
        lines.append(f"| {board} | {item['ipsw.version']} | {item['ipsw.build']} | {item['os.xnu_version']} |")
    for tag in ("v0.15.0", "v0.17.0"):
        item = versions[tag]
        lines.append(f"| 一加 {tag} | {item['product']} | {item['build']} | {item['xnu_version']} |")
    lines += [
        "", f"jinghu 按 {j['os.arch']} 层读取，arch.page_size 为 {j['arch.page_size']} 字节。"
        "该字段只代表当前配置，正式版的页大小仍待产物和运行记录确认。",
        f"violin 默认选择 {versions['violin']['default_profile']}，表中仅列显式选择 macOS 后的结果。", "",
        f"主线的 os.xnu_revision 为 {j['os.xnu_revision']}，os.abi 列表共 {j['os.abi_entries']} 项。"
        "相同的源码提交无法证明补丁、导出符号、组件接口与目标用户空间匹配。"
        "各组件 gitlink 见 JSON，仍缺独立的二进制 ABI 核对与实际系统版本记录。",
        "", "一加两版只读 pins/apple.lock.toml 与 pins/kernel.lock.toml 的版本字段。"
        "它们不参与目标板的配置解析。", "", "## 当前阻断项", "",
        *["- " + issue for issue in result["blocked"]], "", "## 源码锁定", "",
        *[f"- {key} · {sha}" for key, sha in result["source_pins"].items()],
    ]
    return "\n".join(lines) + "\n"


def run(selector, out):
    try:
        result = inspect(selector=selector)
    except (OSError, KeyError, ValueError, IndexError, AttributeError, TypeError, RecursionError) as exc:
        detail = str(exc)
        if not re.fullmatch("[a-z_]+[.][a-z_]+", detail):
            detail = "input.unreadable"
        result = {"selector": gate._id(selector), "status": "blocked", "device_verified": False,
                  "blocked": [detail]}
    publish(out, "profiles", result, render(result))
    item = result.get("versions", {}).get("jinghu", {})
    manifest = {
        "schema_version": 1, "kind": "candidate", "board": "O80", "device": "jinghu",
        "arch": item.get("os.arch"), "profile": item.get("selected_profile"),
        "resolved": dict(zip(gate.FIELDS, (item.get("ipsw.version"), item.get("ipsw.build")))),
        "required_components": item.get("components.include"), "abi": None,
        "requested_os": result.get("selector"), "source_blocked": result["blocked"],
    }
    folder = out / gate.slot(gate.check(manifest))
    publish(folder, "source-manifest", manifest, render(result))
    checked = gate.run(folder / "source-manifest.json", out=out)
    print(checked["status"], gate.slot(checked).as_posix(), *result["blocked"])
    return 2 if "versions" in result else 3


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--os", default="macos-27")
    parser.add_argument("--out", type=Path, default=ROOT / "reports/os")
    args = parser.parse_args()
    raise SystemExit(run(args.os, args.out))
