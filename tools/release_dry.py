"""Host-only Format 2 profile check. No build, firmware, device or network operations."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import runpy
import sys
import tomllib
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))
from tools import osdelta
from tools.os_profile import require, select
from tools.os_records import digest, parse_json, publish, read_bytes

DEVICE = ROOT / "boards/jinghu/inspection-26C62"
OUT = ROOT / "reports/osdelta/dry"
FINAL = osdelta.FINAL
PRIMARY = "jinghu_26C62_inspection_defconfig"
ALT = "jinghu_26C62_16k_probe_defconfig"
COMPONENTS = ["ArmDTPlatform", "ArmCpu", "DarwinBoot", "GopFramebuffer", "XnuPrelink"]
# These are the same scripts previously reviewed for tools/check_format.py. Never execute fork code.
REVIEWED = {
    "scripts/unixnu/__init__.py": "c6ae444a32411f12494607894581cc27d6bfec49c2f5712fe47a26cece5d1007",
    "scripts/unixnu/config.py": "63ae3037d5bc38b491ee9eec278c9d8f932476b7a17ad52a74bbc1f9bdc94c7a",
    "scripts/unixnu/profiles.py": "76629cd86a26e199d38a6b982bda42bee80229bca5992484128adb2f85c3f028",
    "scripts/unixnu/feeds.py": "cbbb5ac1563a432764fe782560e668605c3a78920153f2e47c698508a18e5a97",
    "scripts/unixnu/util.py": "4ea3213a727fc52760791b48ea45699ce074b4f8dc8bc5c7131b54ef277a95c5",
    "scripts/porting-record.py": "c8f889b6cd1fdbc27339eb3f03bd5d7c8c5e7c0851d8fdb5f706e624baea7ce5",
    "components.toml": "a94763cf4bad6b3920648435aa7f508913e9f5f948cf0d4306580048ab6c7f82",
}


def check_sample(board, feeds, record):
    require(set(board) == {"schema_version", "board", "components", "device_tree", "package"}
            and type(board["schema_version"]) is int and board["schema_version"] == 2, "sample.scope")
    meta = board["board"]
    require(meta["example"] is True and set(meta) == {"name", "kit", "soc", "soc_source",
            "description", "os_profile", "example"}, "sample.example")
    require((meta["name"], meta["kit"], meta["soc"], meta["soc_source"]) ==
            ("jinghu", "jinghu", "XRING O1", "xring-o1"), "sample.identity")
    require(meta["os_profile"] == FINAL, "sample.default")
    require(board["package"] == {"defconfig": {FINAL: PRIMARY}}, "sample.defconfig")
    require(board["device_tree"] == {"source": "device:dts/jinghu.dts"} and
            board["components"] == {"include": COMPONENTS}, "sample.resources")
    slug, sha = osdelta.PINS["soc"]
    require(feeds == {"source": [{"kind": "soc", "name": "xring-o1",
            "git": f"https://github.com/{slug}.git", "commit": sha}]}, "sample.feed")
    require(record["schema_version"] == 1 and all(record["device"][k] == meta[k]
            for k in ("name", "soc", "os_profile")), "sample.porting_identity")
    areas = record["area"]
    require(len(areas) == len({a["id"] for a in areas}) == 13 and
            all(a["status"] in ("implemented", "planned") for a in areas) and
            {item for a in areas for item in a["components"]} == set(COMPONENTS), "sample.porting_scope")


def read_sample(folder):
    paths = {"board.toml", "feeds.toml", "porting.toml", "dts/jinghu.dts",
             "configs/" + PRIMARY, "configs/" + ALT}
    require(folder.is_dir() and folder.resolve() == folder.absolute(), "sample.directory")
    require({p.relative_to(folder).as_posix() for p in folder.rglob("*")} == paths | {"configs", "dts"},
            "sample.unexpected_file")
    raw = {}
    for path in paths:
        current = folder / path
        require(current.resolve() == current.absolute(), "sample.external_file")
        raw[path] = read_bytes(current).replace(b"\r\n", b"\n")
    board, feeds, record = [tomllib.loads(raw[k + ".toml"].decode("utf8"))
                            for k in ("board", "feeds", "porting")]
    check_sample(board, feeds, record)
    require(digest(raw["dts/jinghu.dts"]) ==
            "d80172c2abca0c5d0b9601c9d38c4fec90e75c22f3c9a895e8b397ed96069f5d", "sample.dts")
    for name, permitted in ((PRIMARY, []), (ALT, ["CONFIG_XNU_ARM64_16K_PAGES=y"])):
        # Even comment-shaped '# CONFIG_* is not set' alters upstream defaults.
        lines = [s.strip() for s in raw["configs/" + name].decode("utf8").splitlines() if s.strip()]
        require(all("CONFIG_" not in s for s in lines if s.startswith("#")) and
                [s for s in lines if not s.startswith("#")] == permitted, "sample.page_config")
    return board, record, {p: digest(raw[p]) for p in sorted(paths)}


def explicit_selection(options, requested):
    require(requested == FINAL, "selector.full_name_required")
    require(FINAL in options, "selector.profile_absent")
    return select(requested, options)


def check_resolved(values, expected):
    require(values["selected"] == values["os_name"] == FINAL, "resolved.profile")
    require((values["version"], values["build"]) == ("27.3", "26C62"), "resolved.build")
    require(values["runtime_build"] in (None, "26C62"), "resolved.runtime_conflict")
    require(values["arch"] == "arm64e" and values["target"] == "macosx", "resolved.arch")
    require(values["kernelcache_sha256"] == expected["digests"]["kernelcache_sha256"]
            and values["xnu_revision"] == expected["xnu_revision"], "resolved.kernel")
    require(values["config_name"] == PRIMARY and values["example_rejected"] is True,
            "resolved.defconfig_or_example")
    require(values["pages"] == {"inherited": 4096, "alternative": 16384, "explicit_off_over_16k": 4096},
            "resolved.page_drift")


def static_projection():
    data = osdelta.load_evidence()
    reference = osdelta.compare(data)
    board, record, hashes = read_sample(DEVICE)
    choice = explicit_selection(data["profile_names"]["candidate"], board["board"]["os_profile"])
    candidate = reference["profiles"]["candidate"]
    result = {
        "mode": "offline-metadata", "configuration": "checked", "schema_parser_executed": False,
        "board": "jinghu", "soc": "XRING O1", "storage_gb": 512, "ram_gib": 12,
        "example": True, "os_profile": choice,
        "package_mapping": board["package"]["defconfig"][choice],
        "os_version": candidate["version"], "os_build": candidate["build"],
        "artifact_product_version": None, "artifact_product_build_version": None,
        "source_commit": osdelta.PINS["candidate"][1], "sample_sha256": hashes,
        "profile_abi_entries": candidate["abi_entries"], "target_abi_verified": False,
        "matching_external_digest_declarations": reference["abi_declarations"]["matching_claims"],
        "native_target": "blocked", "device_verified": False, "bootable": False,
        "blocked": ["example.enabled", "board.mmio_and_live_handoff_absent",
                    "artifacts.product_version_unverified", "artifacts.product_build_version_unverified",
                    "runtime.o80_build_absent", "abi.o80_kernel_and_userland_unverified",
                    "components.unbuilt", "target.page_size_unverified", "target.boot_unverified"],
    }
    return result, board, record, candidate


def verify_inputs():
    """Check immutable baseline script bytes and provenance before entering the reviewed parser."""
    snapshots = {key: osdelta.Snapshot(ROOT, key) for key in ("baseline", "upstream", "candidate", "soc")}
    rows = parse_json(b'{"rows":' + read_bytes(ROOT / "repo-lock.json") + b"}")["rows"]
    for role in ("baseline", "soc", "candidate"):
        slug, sha = osdelta.PINS[role]
        snap = snapshots[role]
        if role == "candidate":
            lockfile = ROOT / "reports/refresh-20261229" / (slug.replace("/", "--") + "--" + sha[:12] + ".json")
            lock = parse_json(read_bytes(lockfile))
        else:
            matches = [r for r in rows if r["slug"] == slug and r["resolved_sha"] == sha]
            require(len(matches) == 1, "lock.missing")
            lock = matches[0]
        require(lock["slug"] == slug and lock["resolved_sha"] == sha and
                lock["remote_resolved"] is True and lock["local_modifications"] is False
                and lock["source_obtained"] is True, "lock.source")
        paths = {"baseline": REVIEWED, "soc": ["soc.toml"], "candidate": [
            "profiles/arch/arm64e/profile.toml", f"profiles/os/{FINAL}/profile.toml"]}[role]
        for name in paths:
            path = snap.base / name
            require(path.resolve() == path.absolute(), "lock.external_path")
            sha256 = digest(snap.source(name).encode("utf8"))
            require(sha256 == lock["files"][name], "lock.digest")
            if role == "baseline":
                require(sha256 == REVIEWED[name] and all(snap.oid(name) == snapshots[k].oid(name)
                        for k in ("candidate", "upstream")), "parser.review_required")
    candidate, upstream = snapshots["candidate"], snapshots["upstream"]
    data = osdelta.load_evidence()
    for key in ("candidate", "upstream"):
        base = snapshots[key].base / "profiles/os"
        actual = sorted(p.name for p in base.iterdir() if p.is_dir() and p.name.startswith("macos-27"))
        require(actual == data["profile_names"][key], "parser.catalog_drift")
    require(candidate.oid("profiles/arch/arm64e/profile.toml") ==
            data["selected_text"]["upstream"]["profiles/arch/arm64e/profile.toml"]["blob"] and
            candidate.oid(f"profiles/os/{FINAL}/profile.toml") ==
            data["selected_text"]["candidate"][f"profiles/os/{FINAL}/profile.toml"]["blob"] and
            snapshots["soc"].oid("soc.toml") == data["selected_text"]["soc"]["soc.toml"]["blob"],
            "parser.source_drift")
    require(not any((candidate.base / name).exists() for name in ("unixnu.local.toml", "feeds.toml"))
            and not (OUT / "unused-state").exists(), "parser.local_override")
    return snapshots

def reviewed_projection(board, record, candidate):
    require(sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.utf8_mode,
            "parser.use_isolated_python")
    snapshots = verify_inputs()
    baseline, fork, main, soc = [snapshots[k].base for k in ("baseline", "candidate", "upstream", "soc")]
    scripts = baseline / "scripts"
    require(not any(k == "unixnu" or k.startswith("unixnu.") for k in sys.modules)
            and not (scripts / "unixnu/__pycache__").exists(),
            "parser.module_cache")
    # Match tools/check_format.py's status-only boundary. Also refuse filesystem mutation while active.
    active = True

    def restrict(event, args):
        if not active:
            return
        if event.startswith(("subprocess.", "socket.", "os.system", "os.exec", "os.spawn")) or event in {
                "os.remove", "os.rmdir", "os.rename", "os.mkdir", "os.link", "os.symlink", "os.truncate"}:
            raise PermissionError(event)
        if event == "open":
            _, mode, flags = args
            if (mode and any(c in mode for c in "wax+")) or flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
                raise PermissionError("parser.write")

    sys.addaudithook(restrict)
    sys.path.insert(0, str(scripts))
    try:
        from unixnu import config, profiles, util
        # The reviewed scripts are byte-identical in all three Git trees. Only the data root changes.
        config.ROOT = fork
        args = SimpleNamespace(command="status", device=str(DEVICE), out=str(OUT / "unused-state"),
                               local_module=["soc:xring-o1=" + str(soc)], local=None,
                               target=None, os=FINAL, jobs=1)
        ctx = config.Context(args)
        require(ctx.schema_version == 2 and ctx.name == "jinghu" and ctx.raw_board == board
                and ctx.soc.path == soc and ctx.soc.name == "xring-o1" and ctx.example,
                "parser.identity")
        require(ctx.profile_files == [fork / "profiles/arch/arm64e/profile.toml", soc / "soc.toml",
                fork / f"profiles/os/{FINAL}/profile.toml", DEVICE / "board.toml"], "parser.layers")
        require(profiles.resolve_path(ctx, ctx.board["device_tree"]["source"]) == DEVICE / "dts/jinghu.dts"
                and ctx.board["components"]["include"] == COMPONENTS, "parser.board")
        require(osdelta.profile_fields(ctx.board) == candidate, "parser.profile_values")
        validate = runpy.run_path(str(scripts / "porting-record.py"))["validate"]
        validate(record, ctx.raw_board, "jinghu")
        try:
            ctx.refuse_example()
        except util.Error as exc:
            require("EXAMPLE" in str(exc), "parser.example_error")
        else:
            raise ValueError("parser.example_not_rejected")

        def choose(root, wanted):
            try:
                return profiles.resolve_os(SimpleNamespace(root=root, device=DEVICE), wanted)
            except util.Error:
                return None

        require(choose(main, FINAL) is None, "parser.main_has_release")
        for alias in ("macos-27", "macos-27.3"):
            require(choose(main, alias) == osdelta.BETA and choose(fork, alias) is None,
                    "parser.alias_changed")
        require(choose(fork, FINAL) == FINAL, "parser.explicit_release_missing")
        alt = SimpleNamespace(board=ctx.board, device=DEVICE, config_name=ALT)
        precedence = SimpleNamespace(board={"arch": {"page_size": 16384}}, config={"XNU_ARM64_16K_PAGES": False})
        require(config.parse_config((DEVICE / "configs" / PRIMARY).read_text()) == {} and
                config.parse_config((DEVICE / "configs" / ALT).read_text()) == {"XNU_ARM64_16K_PAGES": True},
                "parser.defconfig_content")
        values = {
            "parser_commit": osdelta.PINS["baseline"][1],
            "parser_blobs_match_main_and_candidate": True, "status_only": True,
            "selected": ctx.board["board"]["os_profile"], "os_name": ctx.board["os"]["name"],
            "version": ctx.board["ipsw"]["version"], "build": ctx.board["ipsw"]["build"],
            "runtime_build": ctx.board.get("payload", {}).get("runtime", {}).get("build"),
            "arch": ctx.board["os"]["arch"], "target": ctx.board["os"]["target"],
            "kernelcache_sha256": ctx.board["kernel"]["prelink"]["kernelcache_sha256"],
            "xnu_revision": ctx.board["os"]["xnu_revision"],
            "config_name": ctx.config_name, "fallback_defconfig_present": "defconfig" in ctx.board.get("kernel", {}),
            "example_rejected": True, "porting_areas": len(record["area"]),
            "pages": {"inherited": config.active_page_size(ctx), "alternative": config.active_page_size(alt),
                      "explicit_off_over_16k": config.active_page_size(precedence)},
            "negative_controls": {"main_explicit_release": "absent", "main_short_name": osdelta.BETA,
                                  "candidate_short_name": "ambiguous"},
        }
        require(not values["fallback_defconfig_present"], "parser.hidden_fallback")
        check_resolved(values, candidate)
        require(values["runtime_build"] is None, "parser.runtime_drift")
        return values
    except Exception as exc:
        if type(exc).__module__ == "unixnu.util" and type(exc).__name__ == "Error":
            raise ValueError("parser.status_error") from None
        raise
    finally:
        active = False
        sys.path.remove(str(scripts))
        for key in list(sys.modules):
            if key == "unixnu" or key.startswith("unixnu."):
                del sys.modules[key]


def inspect(reviewed=False):
    result, board, record, candidate = static_projection()
    if reviewed:
        result["resolved"] = reviewed_projection(board, record, candidate)
        result.update(mode="reviewed-format-2-status", configuration="host-verified", schema_parser_executed=True)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewed", action="store_true", help="Use pinned reviewed parser in isolated Python")
    parser.add_argument("--report", action="store_true", help="Write only reports/osdelta/dry")
    parser.add_argument("--require-target", action="store_true", help="Fail for a blocked native target")
    args = parser.parse_args(argv)
    try:
        result = inspect(args.reviewed)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, ImportError,
            RecursionError) as exc:
        raw = str(exc)
        safe = raw if type(exc) is ValueError and raw.replace("_", "").replace(".", "").isalnum() else "input_or_parser_error"
        result = {"configuration": "invalid", "native_target": "blocked", "bootable": False,
                  "device_verified": False, "blocked": [safe]}
    if args.report:
        name = "format2" if args.reviewed else "offline"
        text = (f"# 26C62 配置检查\n\n配置状态为 {result['configuration']}。设备构建仍然阻断。"
                f"详见 [检查记录]({name}.json) 与 [复核说明](../../../docs/release-dry.md)。\n")
        publish(OUT, name, result, text)
    print(f"configuration={result['configuration']} native_target=blocked "
          f"schema_parser_executed={result.get('schema_parser_executed', False)} "
          f"blocked={','.join(result['blocked'])}")
    return 2 if result["configuration"] == "invalid" or args.require_target else 0


if __name__ == "__main__":
    raise SystemExit(main())
