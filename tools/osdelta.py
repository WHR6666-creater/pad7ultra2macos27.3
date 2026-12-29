"""Read-only projection of pinned macOS profiles and gitlinks. Never imports vendor code."""
from __future__ import annotations

import argparse
import configparser
import hashlib
import re
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .os_profile import require, resolve, select
    from .os_records import digest, encode, parse_json, publish, read_bytes
else:
    from os_profile import require, resolve, select
    from os_records import digest, encode, parse_json, publish, read_bytes

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures/osdelta/github-20261229.json"
BETA = "macos-27.3-26C5035r"
FINAL = "macos-27.3-26C62"
PINS = {
    "upstream": ("UniXNU/UniXNU", "71222d64edd2abc26488368adf49898a08c5b0ed"),
    "candidate": ("myendless1/UniXNU", "bc32834191fd5708b6c8b925cc5646bff9af4aaf"),
    "sheng": ("myendless1/UniXNU-sheng", "d826b1de9a32c31aec90f060b6983eaa5e3aa622"),
    "prelink": ("myendless1/XnuPrelink", "a16e1e59edf494ceb82bf96279b5aa942d7d89e2"),
    "bluetooth": ("myendless1/QcaBluetooth", "c5d4b3061b930b7a04be6116d2bb34b3e5844249"),
    "jinghu": ("yanghoalin/UniXNU-jinghu", "8fd49e15ecb4f781c9b8ce299a19310d1e54d314"),
    "baseline": ("UniXNU/UniXNU", "988d8affbe863b62a4101cef5164b8acfd1e555e"),
    "soc": ("liang1228/UniXNU-xring-o1-common", "42939304126d8d211d0a5f234c2f0ec7cd6487be"),
}
LINKS = ("drivers/ArmDTPlatform", "drivers/ArmCpu", "drivers/DarwinBoot",
         "drivers/GopFramebuffer", "kits/XnuPrelink")
OUTSIDE = "window-outside-memory-adoption.patch"
EXCLUDED = "window-memory-excluded-ranges.patch"
WIRED = "memwired-booter-size-accounting.patch"
ROOT_IMAGES = ("os_image_sha256", "systemos_image_sha256", "app_image_sha256")
PROFILE = re.compile(r"profiles/os/(macos-27(?:[.-][a-zA-Z0-9]+)+)/profile\.toml")
PINNED_PROJECTION = "d40a41fa4c839b787410c28eb2463d6cfdd4cfda448fa290844cd7b859f32062"


class Snapshot:
    """The pre-existing .index is git ls-tree -r output, never a list of paths to execute."""

    def __init__(self, root, role):
        slug, rev = PINS[role]
        self.base = root / "refs" / slug / rev
        self.index = {}
        self.selected = {}
        for line in read_bytes(self.base / ".index").decode("utf8").splitlines():
            meta, path = line.split("\t", 1)
            mode, kind, sha = meta.split()
            require(path not in self.index and re.fullmatch("[a-f0-9]{40}", sha), "index.invalid")
            self.index[path] = (mode, kind, sha)

    def gitlinks(self):
        return {path: self.oid(path, link=True) for path, (mode, _, _) in self.index.items()
                if mode == "160000"}

    def oid(self, path, link=False):
        mode, kind, sha = self.index[path]
        require((mode, kind) in ([("160000", "commit")] if link else
                                [("100644", "blob"), ("100755", "blob")]), "index.type")
        return sha

    def source(self, path):
        # Callers supply fixed paths, never path strings from remote input.
        raw = read_bytes(self.base / path)
        git_id = hashlib.sha1(b"blob %d\0" % len(raw) + raw, usedforsecurity=False).hexdigest()
        require(self.oid(path) == git_id, "index.blob_mismatch")
        self.selected[path] = {"blob": git_id, "sha256": digest(raw)}
        return raw.decode("utf8")

    def doc(self, path):
        return tomllib.loads(self.source(path))

    def profiles(self):
        return sorted(m[1] for path in self.index if (m := PROFILE.fullmatch(path)))

    def module(self, path):
        config = configparser.ConfigParser(interpolation=None)
        config.read_string(self.source(".gitmodules"))
        row = config[f'submodule "{path}"']
        require(row["path"] == path, "module.path")
        return {"url": row["url"], "gitlink": self.oid(path, link=True)}


def profile_fields(doc):
    """Only public identifiers, expected digests and version tags; no image retrieval."""
    ipsw, os_doc, root = doc["ipsw"], doc["os"], doc["root"]
    url = urlsplit(ipsw["url"])
    require(url.scheme == "https" and url.netloc == "updates.cdn-apple.com"
            and not url.query and not url.fragment, "profile.unexpected_locator")
    return {
        "name": os_doc["name"], "arch": os_doc["arch"], "target": os_doc["target"],
        "darwin": os_doc["darwin"], "xnu_version": os_doc["xnu_version"],
        "xnu_revision": os_doc["xnu_revision"], "abi_entries": len(os_doc["abi"]),
        "version": ipsw["version"], "build": ipsw["build"], "product": ipsw["product"],
        "locator_basename": url.path.rsplit("/", 1)[-1],
        "digests": {"kernelcache_sha256": doc["kernel"]["prelink"]["kernelcache_sha256"],
                    **{key: root[key] for key in ROOT_IMAGES}},
    }


def series(snapshot, profile):
    base = f"profiles/os/{profile}/patches"
    lines = snapshot.source(base + "/xnu/series").splitlines()
    paths = [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]
    require(len(paths) == len(set(paths)), "series.duplicate")
    return paths


def board_fields(board):
    meta = board["board"]
    return {"name": meta["name"], "soc": meta["soc"], "default": meta["os_profile"],
            "example": meta.get("example"), "page_size": board.get("arch", {}).get("page_size"),
            "defconfig_26C62": board["package"]["defconfig"].get(FINAL)}


def project(root=ROOT):
    """Rebuild the privacy-limited fixture from locked source trees, entirely offline."""
    snaps = {role: Snapshot(root, role) for role in PINS}
    old, main, fork = [snaps[key] for key in ("baseline", "upstream", "candidate")]
    jinghu, sheng = snaps["jinghu"], snaps["sheng"]
    soc = snaps["soc"].doc("soc.toml")
    local = tomllib.loads(read_bytes(root / "boards/jinghu/board.toml").decode("utf8"))
    local_feed = tomllib.loads(read_bytes(root / "boards/jinghu/feeds.toml").decode("utf8"))
    arch_path = "profiles/arch/arm64e/profile.toml"
    arch = main.doc(arch_path)
    require(fork.oid(arch_path) == main.oid(arch_path), "arch.blob_drift")
    beta_path = f"profiles/os/{BETA}/profile.toml"
    official = main.doc(beta_path)
    candidate = fork.doc(f"profiles/os/{FINAL}/profile.toml")
    upstream_series, fork_series = series(main, BETA), series(fork, FINAL)
    added = [x for x in fork_series if x not in upstream_series]
    extra = {}
    for item in added:
        require(re.fullmatch(r"\.\./xnu-12377/[a-z0-9-]+\.patch", item), "series.unknown_path")
        extra[item.split("/")[-1]] = fork.oid(f"profiles/os/{FINAL}/patches/" + item[3:])
    patch_base = f"profiles/os/{FINAL}/patches/xnu-12377/"
    outside = fork.source(patch_base + OUTSIDE)
    for filename in ("macos-shared-region-size.patch", "macos-swapin-io-priority.patch",
                     "host-vm-stats-count-ratelimit.patch"):
        fork.source(patch_base + filename)
    wired = fork.source(patch_base + WIRED)
    require("end > gPhysBase" in outside and "high - low > ((pmap_paddr_t)4 << 30)" in outside
            and "#define ARM_VM_OUTSIDE_RANGES 64" in outside, "memory.adoption_changed")
    require("BootArgs->memSizeActual != 0 && size < BootArgs->memSize" in wired
            and "return 0;" in wired, "memory.accounting_changed")
    memory = {}
    for role, snap, profile in (("baseline", old, BETA), ("upstream", main, BETA),
                                ("candidate", fork, FINAL)):
        memory[role] = {k: snap.oid(f"profiles/os/{profile}/patches/xnu-12377/{k}")
                        for k in (OUTSIDE, EXCLUDED)}
    directory = [d for d in main.doc("devices.toml")["device"] if d["name"] == "jinghu"]
    require(len(directory) == 1, "directory.jinghu")
    device = main.doc("docs/.vitepress/device-records/jinghu.toml")["device"]
    target = jinghu.doc("target.toml")
    public_board, sheng_board = jinghu.doc("board.toml"), sheng.doc("board.toml")
    for feed in (local_feed, jinghu.doc("feeds.toml")):
        source = [s for s in feed["source"] if s["kind"] == "soc" and s["name"] == soc["soc"]["name"]]
        require(len(source) == 1 and source[0]["git"] == f"https://github.com/{PINS['soc'][0]}.git"
                and source[0]["commit"] == PINS["soc"][1], "soc.pin")
    old_links, new_links = old.gitlinks(), main.gitlinks()
    sources = parse_json(jinghu.source("sources.json").encode("utf8"))
    records = {
        "main_changed_paths": sum(old.index.get(k) != main.index.get(k)
                                  for k in old.index.keys() | main.index.keys()),
        "pins": {role: {"repository": pair[0], "commit": pair[1]} for role, pair in PINS.items()},
        "profile_names": {k: snaps[k].profiles() for k in ("baseline", "upstream", "candidate")},
        "beta_profile_blobs": {k: snaps[k].oid(beta_path) for k in ("baseline", "upstream", "candidate")},
        "resolver_blobs": {k: snaps[k].oid("scripts/unixnu/profiles.py") for k in ("upstream", "candidate")},
        "profiles": {"upstream": profile_fields(official), "candidate": profile_fields(candidate)},
        "local_board": board_fields(local),
        "local_dry_run": {key: resolve(name, [arch, soc, doc, local])
                          for key, name, doc in (("upstream", BETA, official), ("candidate", FINAL, candidate))},
        "changed_main_gitlinks": sorted(k for k in old_links.keys() | new_links.keys()
                                        if old_links.get(k) != new_links.get(k)),
        "components": {k: {p: snaps[k].oid(p, link=True) for p in LINKS}
                       for k in ("baseline", "upstream", "candidate")},
        "modules": {"prelink": fork.module("kits/XnuPrelink"),
                    "bluetooth": sheng.module("drivers/QcaBluetooth")},
        "indexed_support": {k: {p: snaps[k].oid(p) for p in snaps[k].index if "26c62" in p.lower()
                                and not p.startswith("profiles/")}
                            for k in ("candidate", "sheng", "prelink", "bluetooth")},
        "memory_patches": memory, "added_patches": extra,
        "series_preserves_order": [p for p in fork_series if p not in added] == upstream_series,
        "adoption_after_exclusion": all(
            seq.index("../xnu-12377/" + EXCLUDED) < seq.index("../xnu-12377/" + OUTSIDE)
            for seq in (upstream_series, fork_series)),
        "issue_board": {**board_fields(sheng_board),
                        "runtime_build": sheng_board["os_overrides"][FINAL]["payload"]["runtime"]["build"]},
        "public_jinghu": {
            "directory": {k: directory[0][k] for k in ("name", "repository", "revision", "soc", "os_profile")},
            "record_profile": device["os_profile"], "board": board_fields(public_board),
            "pinned_main": sources["UniXNU"]["commit"],
            "device": {k: target["device"][k] for k in ("codename", "ram_gib", "storage_gb")},
            "firmware": target["firmware"]["build"],
            "reported_android_memtotal_kib": target["observed"]["memtotal_kib"],
            "verification": {k: target["verification"][k]
                             for k in ("live_memory_map_checked", "partition_layout_checked", "boot_tested")},
        },
        "selected_text": {role: snap.selected for role, snap in snaps.items() if snap.selected},
    }
    return records

def booter_counter(span_bytes, actual_bytes):
    """Non-SPTM reporting arithmetic only. Zero/missing actual is outside this model."""
    require(type(span_bytes) is int and 0 < span_bytes < 2**64, "span.invalid")
    if actual_bytes is None:
        return None
    require(type(actual_bytes) is int and 0 <= actual_bytes < 2**64, "actual.invalid")
    if actual_bytes == 0:
        return None
    return max(0, actual_bytes - span_bytes)


def load_evidence():
    data = parse_json(read_bytes(FIXTURE))
    # These ten public declarations are separate from, and checked against, git ls-tree output.
    require("abi_declarations" not in data, "abi.duplicate_source")
    data["abi_declarations"] = parse_json(read_bytes(FIXTURE.with_name("github-abi-claims.json")))
    return data


def compare(data):
    """Evaluate the frozen observations. A passed audit cannot authorize a native build."""
    for key, (slug, rev) in PINS.items():
        require(data["pins"][key] == {"repository": slug, "commit": rev}, "snapshot.pin")
    names = data["profile_names"]
    require(names["baseline"] == names["upstream"] == [BETA] and
            names["candidate"] == [BETA, FINAL], "profile.catalog_changed")
    require(len(set(data["beta_profile_blobs"].values())) == 1, "profile.beta_drift")
    require(len(set(data["resolver_blobs"].values())) == 1, "profile.resolver_drift")
    official, candidate = [data["profiles"][role] for role in ("upstream", "candidate")]
    for role, profile, name in (("upstream", official, BETA), ("candidate", candidate, FINAL)):
        build = name.rsplit("-", 1)[1]
        require(profile["name"] == name and (profile["version"], profile["build"]) ==
                ("27.3", build), "profile.build")
        require(profile["locator_basename"] == f"UniversalMac_27.3_{build}_Restore.ipsw",
                "profile.locator")
        require(profile["target"] == "macosx" and profile["arch"] == "arm64e", "profile.target")
        require(set(profile["digests"]) == {"kernelcache_sha256", *ROOT_IMAGES} and
                all(re.fullmatch(r"[a-f0-9]{64}", v) for v in profile["digests"].values()),
                "profile.digest")
        local = data["local_dry_run"][role]
        require(local["board.name"] == "jinghu" and local["board.example"] is True and
                local["ipsw.build"] == build and local["ipsw.version"] == "27.3" and
                local["payload.runtime.build"] in (None, build) and
                local["kernel.prelink.kernelcache_sha256"] == profile["digests"]["kernelcache_sha256"],
                "layers.conflict")
    require(all(v != official["digests"][k] for k, v in candidate["digests"].items()),
            "profile.inherited_beta_digest")
    for key in ("xnu_revision", "xnu_version", "darwin", "product"):
        require(candidate[key] == official[key], "profile.kernel_or_product_drift")
    declarations = data["abi_declarations"]
    require(set(declarations) == {"prelink", "candidate", "sheng"}, "abi.scope")
    for role, group in declarations.items():
        support = data["indexed_support"][role]
        expected = "inputs.kernelcache_sha256" if role == "prelink" else "kernelcache_sha256"
        require(set(group) == set(support) and len(group) == (8 if role == "sheng" else 1),
                "abi.coverage")
        for path, source in group.items():
            require(source["git_blob"] == support[path] and source["field"] == expected,
                    "abi.origin")
            require(source["declared_kernelcache_sha256"] == candidate["digests"]["kernelcache_sha256"],
                    "abi.kernelcache_conflict")
    for role in ("prelink", "bluetooth"):
        module = data["modules"][role]
        require(module["gitlink"] == PINS[role][1] and
                module["url"] == "https://github.com/UniXNU/" + PINS[role][0].split("/")[1] + ".git",
                "module.drift")
    links = data["components"]
    require(links["candidate"]["kits/XnuPrelink"] == data["modules"]["prelink"]["gitlink"],
            "module.prelink_conflict")
    public, sheng = data["public_jinghu"], data["issue_board"]
    directory = public["directory"]
    require((directory["repository"], directory["revision"]) == PINS["jinghu"] and
            public["board"]["name"] == directory["name"] == "jinghu" and
            public["board"]["soc"] == directory["soc"] == "XRING O1" and
            directory["os_profile"] == public["record_profile"] == public["board"]["default"] == BETA,
            "directory.mismatch")
    require(public["board"]["example"] is True and all(v is False for v in public["verification"].values()),
            "directory.unsubstantiated_promotion")
    require((sheng["name"], sheng["soc"], sheng["runtime_build"]) == ("sheng", "SM8550", "26C62"),
            "issue.wrong_board")
    patches = data["memory_patches"]
    require(patches["baseline"] == patches["upstream"] == patches["candidate"]
            and data["series_preserves_order"] is True and data["adoption_after_exclusion"] is True
            and WIRED in data["added_patches"], "memory.patch_drift")
    projection = digest(encode(data).encode("utf8"))
    require(projection == PINNED_PROJECTION, "evidence.projection_drift")
    aliases = {}
    for role, options in names.items():
        aliases[role] = {}
        for selector in ("macos-27", "macos-27.3", FINAL):
            try:
                selected = select(selector, options)
            except ValueError:
                selected = "ambiguous" if selector != FINAL else "absent"
            aliases[role][selector] = selected
    # Accounting demonstrates the effect of a hole, without estimating O80 RAM.
    example_span, hole = 8 << 30, 16 << 20
    return {
        "evidence": "host-verified", "projection_sha256": projection,
        "native_26C62": "blocked", "target": "jinghu O80 XRING O1 12+512 macOS 27.3 26C62",
        "blocked": ["upstream.release_profile_absent", "candidate.o80_abi_unverified",
                    "candidate.component_integration_unverified", "candidate.runtime_build_unverified",
                    "local_board.inspection_only", "local_board.release_defconfig_missing",
                    "target.artifacts_unverified", "target.live_memory_map_missing",
                    "target.boot_unverified"],
        "profile_selection": aliases, "profiles": data["profiles"],
        "main_changed_paths": data["main_changed_paths"],
        "abi_declarations": {"matching_claims": sum(len(g) for g in declarations.values()),
                             "full_abi_tables_cached": False, "kernelcache_binary_examined": False,
                             "userland_abi_verified_for_o80": False,
                             "component_abi_verified_for_o80": False},
        "local_dry_run": data["local_dry_run"], "public_jinghu": public,
        "changed_main_gitlinks": data["changed_main_gitlinks"],
        "candidate_differences": {k: {"upstream": links["upstream"][k], "candidate": links["candidate"][k]}
                                  for k in LINKS if links["upstream"][k] != links["candidate"][k]},
        "issue_430": {"board": sheng, "gitlinks_match_fork_commits": True,
                      "gitmodules_point_to_official_repositories": True,
                      "official_remote_fetchability_of_fork_objects": None,
                      "support_path_counts_only": {k: len(v) for k, v in data["indexed_support"].items()}},
        "memory": {"unchanged_patch_blobs": patches["candidate"],
                   "added_to_series": data["added_patches"], "outside_requires_end_le_physbase": True,
                   "outside_aperture_limit_gib": 4, "outside_range_limit": 64,
                   "bank0_ownership_established": False, "bank2_supported_by_outside_patch": False,
                   "xnu_adopted_bytes": None, "runtime_available_bytes": None,
                   "synthetic_non_sptm": {"span_bytes": example_span, "excluded_bytes": hole,
                                          "booter_counter_bytes": booter_counter(example_span, example_span - hole),
                                          "new_ram_bytes_from_counter_fix": 0}},
    }


def render(result):
    if result["evidence"] != "host-verified":
        return "# OS 公开配置复核\n\n证据无效。实机目标继续阻断。原因见 summary.json。\n"
    refs = result["profile_selection"]
    candidate = result["profiles"]["candidate"]
    memory = result["memory"]
    return f"""# OS 公开配置复核

这份结果只适用于 2026-12-29 锁定的元数据。26C62 的原生构建和启动仍然阻断。

| 项目 | 结果 |
| --- | --- |
| 主线 macos-27.3 | {refs['upstream']['macos-27.3']} |
| 候选分支 macos-27.3 | {refs['candidate']['macos-27.3']} |
| 候选分支明确选择完整名称 | {candidate['name']} |
| 候选版本及构建号 | {candidate['version']} / {candidate['build']} |
| XNU 基线 | {candidate['xnu_version']} |
| 与候选 KernelCache 摘要一致的公开声明 | {result['abi_declarations']['matching_claims']} 项 |
| O80 组件 ABI 与用户空间 | 尚未验证 |
| 相对主线有差异的组件指针 | {len(result['candidate_differences'])} / {len(LINKS)} |
| 物理内存采用补丁 | 主线与候选相同 |
| 额外补丁 | {len(memory['added_to_series'])} 项 |
| XNU 接管量和运行时可用量 | 均未知 |

候选配置的内核与用户空间摘要只代表文本声明。未核对映像、运行期 ABI 或板级启动。
详细证据和范围见 [复核说明](../../docs/osdelta.md) 与 [JSON](summary.json)。
"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-cache", action="store_true", help="Re-extract pinned text and compare to fixture")
    parser.add_argument("--require-target", action="store_true", help="Exit 2 when the native target is blocked")
    parser.add_argument("--report", action="store_true", help="Write reports/osdelta/summary.{json,md}")
    args = parser.parse_args(argv)
    try:
        data = load_evidence()
        result = compare(data)
        if args.check_cache:
            extracted = project()
            require(encode(extracted) == encode({k: v for k, v in data.items() if k != "abi_declarations"}),
                    "cache.projection_mismatch")
        result["cache_rechecked"] = args.check_cache
    except (OSError, KeyError, ValueError, TypeError, AttributeError, configparser.Error, RecursionError) as exc:
        reason = str(exc) if type(exc) is ValueError and re.fullmatch(r"[a-z0-9_.]+", str(exc)) else "invalid_input"
        result = {"evidence": "invalid", "native_26C62": "blocked", "blocked": [reason]}
    if args.report:
        publish(ROOT / "reports/osdelta", "summary", result, render(result))
    print(f"evidence={result['evidence']} native_26C62={result['native_26C62']} "
          f"cache_rechecked={result.get('cache_rechecked', False)} blocked={','.join(result['blocked'])}")
    return 2 if result["evidence"] == "invalid" or args.require_target else 0


if __name__ == "__main__":
    raise SystemExit(main())
