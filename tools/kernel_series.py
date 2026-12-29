"""Read-only inspection of layered XNU inputs. Never runs a build, applies a patch or emits a kernel."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import posixpath
import re
import runpy
import sys
from types import SimpleNamespace
import tomllib

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))
from tools import release_dry as dry, osdelta
from tools.os_profile import require
from tools.os_records import parse_json, encode, publish, read_bytes, digest

BOARD = ROOT / "boards/jinghu/inspection-26C62-series"
OUTPUT = ROOT / "reports/kernel-series"
FINAL = osdelta.FINAL
CONFIGS = ["arch:configs/common.config", "soc:configs/xring-o1.config", "os:configs/macos.config"]
SERIES = ["arch:patches/xnu/series", "device:patches/xnu/series", "os:patches/xnu/series"]
SELECTED_SOC = "soc:patches/xnu/05-xring-o1-pmap-wc-and-sh-inner.patch"
PRIMARY = "jinghu_26C62_series_defconfig"
XNU = ("apple-oss-distributions/xnu", "ac9718fb1af618d5ce8678d0dc6e8a58f252216f")
ARCH_DIR = "profiles/arch/arm64e"
OS_DIR = "profiles/os/" + FINAL
ROOTS = {"arch": ("candidate", ARCH_DIR), "os": ("candidate", OS_DIR), "soc": ("soc", "")}
CPU_FILES = ("pexpert/pexpert/arm64/board_config.h", "osfmk/arm64/start.s",
             "osfmk/arm64/machine_routines.c", "pexpert/arm/pe_identify_machine.c")
CORE = "patches/xnu-12377/"
SOC = "patches/xnu/"
OS_PATCH = OS_DIR + "/" + CORE
HUNK = re.compile(r"^@@ -([0-9]+)(?:,([0-9]+))? \+([0-9]+)(?:,([0-9]+))? @@")
PATCHES = {
    "base": ("candidate", CORE + "bcm2837-machine-config.patch"),
    "page": ("candidate", CORE + "arm64-bcm2837-16k-option.patch"),
    "affinity": ("candidate", CORE + "arm64-aff2-mpidr-and-16cpus.patch"),
    "soc01": ("soc", SOC + "01-xring-o1-smp-mpidr-mask.patch"),
    "soc02": ("soc", SOC + "02-xring-o1-max-cpus-10.patch"),
    "soc04": ("soc", SOC + "04-xring-o1-timebase-24mhz.patch"),
    "clock": ("candidate", OS_PATCH + "macos-droidvm-k27-parity.patch"),
    "ratio": ("candidate", OS_PATCH + "kperf-timebase-scale-no-division.patch"),
    "user_clock": ("candidate", OS_PATCH + "timebase-user-scaled-read.patch"),
}


def listing(text):
    return [s.strip() for s in text.splitlines() if s.strip() and not s.lstrip().startswith("#")]


def check_board(doc):
    require(set(doc) == {"schema_version", "board", "kernel", "device_tree", "components", "package"},
            "board.scope")
    require(type(doc["schema_version"]) is int and doc["schema_version"] == 2, "board.schema")
    board = doc["board"]
    require(board["example"] is True and set(board) == {"name", "kit", "soc", "soc_source",
            "description", "os_profile", "example"}, "board.example")
    require((board["name"], board["kit"], board["soc"], board["soc_source"], board["os_profile"])
            == ("jinghu", "jinghu", "XRING O1", "xring-o1", FINAL), "board.target")
    require(doc["kernel"] == {"config_fragments": CONFIGS, "patch_series": SERIES}, "board.order")
    require(doc["device_tree"] == {"source": "device:dts/jinghu.dts"} and
            doc["components"] == {"include": dry.COMPONENTS} and
            doc["package"] == {"defconfig": {FINAL: PRIMARY}}, "board.input")


def read_board():
    files = {"board.toml", "feeds.toml", "porting.toml", "dts/jinghu.dts", "configs/" + PRIMARY,
             "patches/xnu/series"}
    require({p.relative_to(BOARD).as_posix() for p in BOARD.rglob("*") if p.is_file()} == files,
            "board.files")
    require(all((BOARD / k).resolve() == (BOARD / k).absolute() for k in files), "board.path")
    raws = {k: read_bytes(BOARD / k).replace(b"\r\n", b"\n") for k in files}
    doc, porting = [tomllib.loads(raws[k + ".toml"].decode("utf8")) for k in ("board", "porting")]
    check_board(doc)
    original = dry.read_sample(dry.DEVICE)
    for key in ("feeds.toml", "dts/jinghu.dts"):
        require(digest(raws[key]) == original[2][key], "board.shared_drift")
    require(digest(raws["configs/" + PRIMARY]) == original[2]["configs/" + dry.PRIMARY], "board.config")
    require(listing(raws["patches/xnu/series"].decode("ascii")) == [SELECTED_SOC], "board.soc_subset")
    require(porting["device"]["os_profile"] == FINAL and len(porting["area"]) == 13 and
            all(a["status"] in {"planned", "implemented"} for a in porting["area"]), "board.porting")
    return doc, porting, {k: digest(raws[k]) for k in sorted(files)}


def entry(item, owner, directory):
    """Resolve only a Git index key. Never open a filename read out of a patch list."""
    if ":" in item:
        key, item = item.split(":", 1)
        require(key in ROOTS, "series.owner")
        owner, directory = ROOTS[key]
    require(re.fullmatch(r"[A-Za-z0-9_.+-][A-Za-z0-9_./+-]*\.patch", item)
            and owner in ("candidate", "soc"), "series.path")
    path = posixpath.normpath(posixpath.join(directory, item))
    require(not path.startswith(("../", "/")) and "/../" not in path, "series.escape")
    return owner, path


def ordered(layers, indexes):
    seen, plan = set(), []
    for layer, owner, location, text in layers:
        for item in listing(text):
            source, path = entry(item, owner, location)
            require((source, path) not in seen, "series.duplicate")
            oid = indexes[source].get(path)
            require(oid is not None and oid[0] == "100644" and oid[1] == "blob" and
                    re.fullmatch("[0-9a-f]{40}", oid[2]), "series.missing_blob")
            seen.add((source, path))
            plan.append((layer, source, path, oid[2]))
    return plan


def fragments(layers):
    """Compare enabled declarations without executing CLI code or writing .config."""
    require([name for name, _ in layers] == CONFIGS + [PRIMARY], "fragments.order")
    merged, repeated = {}, []
    for _, doc in layers:
        for key, value in doc.items():
            if key in merged:
                require(type(value) is type(merged[key]) and value == merged[key], "fragments.conflict")
                repeated.append(key)
            merged[key] = value
    require("XNU_ARM64_16K_PAGES" not in merged, "fragments.page_override")
    return {"unique_options": len(merged), "repeated_same_value": sorted(repeated),
            "explicit_page_switch": False}


def sections(patch):
    """Parse exact CPU-file unified diff context only. Other files are out of scope."""
    current = None
    lines = patch.splitlines()
    pos = 0
    while pos < len(lines):
        line = lines[pos]
        pos += 1
        if line.startswith(("diff --git ", "--- ")):
            current = None
        if line.startswith("+++ b/"):
            path = line[6:].split("\t")[0]
            current = path if path in CPU_FILES else None
            continue
        match = HUNK.match(line)
        if current is None or not match:
            continue
        left, right = int(match[2] or "1"), int(match[4] or "1")
        require(0 < left < 8192 and 0 < right < 8192, "hunk.size")
        old, new = [], []
        while len(old) < left or len(new) < right:
            require(pos < len(lines) and lines[pos][:1] in {" ", "-", "+"}, "hunk.truncated")
            row = lines[pos]
            pos += 1
            if row[0] != "+":
                old.append(row[1:])
            if row[0] != "-":
                new.append(row[1:])
        require(len(old) == left and len(new) == right, "hunk.count")
        yield current, old, new


def context_check(texts, patch):
    """Pure in-memory comparison. No fuzz, execution, files or partial success on a mismatch."""
    result = texts.copy()
    matched = 0
    for name, before, after in sections(patch):
        body = result[name]
        positions = [i for i, text in enumerate(body) if text == before[0] and
                     body[i:i + len(before)] == before]
        if len(positions) != 1:
            return texts, {"compatible": False, "matched_before_conflict": matched,
                           "file": name, "reason": "ambiguous" if positions else "context_missing"}
        i = positions[0]
        result[name] = body[:i] + after + body[i + len(before):]
        matched += 1
    require(matched, "hunk.no_cpu_evidence")
    return result, {"compatible": True, "matched": matched}


def projections(sources, patches):
    start = {path: sources[path].splitlines() for path in CPU_FILES}
    arch, checks = start, {}
    for key in ("base", "page", "affinity"):
        arch, checks[key] = context_check(arch, patches[key])
    legacy, checks["soc01_after_arch"] = context_check(arch, patches["soc01"])
    _, checks["soc02_after_arch"] = context_check(legacy, patches["soc02"])
    soc_time, checks["soc04_after_arch"] = context_check(arch, patches["soc04"])
    _, checks["macos_after_soc04"] = context_check(soc_time, patches["clock"])
    chosen = arch
    for key in ("clock", "ratio", "user_clock"):
        chosen, checks[key] = context_check(chosen, patches[key])
    return chosen, checks


def rehearsal(role, path):
    slug, commit = XNU if role == "xnu" else osdelta.PINS[role]
    file = ROOT / "reports/rehearsal" / (slug.replace("/", "--") + ".json")
    lock = parse_json(read_bytes(file))
    require(lock["slug"] == slug and lock["resolved_sha"] == commit and
            lock["remote_resolved"] is True and lock["local_modifications"] is False, "pin.revision")
    raw = read_bytes(ROOT / "refs" / slug / commit / path)
    require(digest(raw) == lock["files"][path] and
            hashlib.sha1(b"blob %d\0" % len(raw) + raw, usedforsecurity=False).hexdigest()
            == lock["git_blob_ids"][path], "pin.file")
    return raw.decode("utf8")


def cpu_inputs():
    return ({path: rehearsal("xnu", path) for path in CPU_FILES},
            {key: rehearsal(*pair) for key, pair in PATCHES.items()})

def contexts():
    sources, patches = cpu_inputs()
    selected, checks = projections(sources, patches)
    chosen = ("base", "page", "affinity", "clock", "ratio", "user_clock")
    require(all(checks[k]["compatible"] for k in chosen), "cpu.selected_conflict")
    require(checks["soc01_after_arch"]["compatible"] and checks["soc04_after_arch"]["compatible"]
            and not checks["soc02_after_arch"]["compatible"] and not checks["macos_after_soc04"]["compatible"],
            "cpu.alternative_drift")
    config = "\n".join(selected[CPU_FILES[0]]).split("#ifdef ARM64_BOARD_CONFIG_BCM2837\n", 1)[1].split("#endif", 1)[0]
    start, machine, early = ["\n".join(selected[f]) for f in CPU_FILES[1:]]
    require(re.search(r"#define MAX_CPUS\s+16\b", config) and re.search(r"#define MAX_CPU_CLUSTERS\s+2\b", config)
            and "#0xFFFFFF" in start and "MPIDR_AFF2_MASK | MPIDR_AFF1_MASK | MPIDR_AFF0_MASK" in machine,
            "cpu.affinity")
    arm = rehearsal("soc", "drivers/ArmCpu/ArmCpu.cpp")
    require("#define ARMCPU_SMP_SLOTS 16" in arm and "ml_get_cluster_number" in arm and
            "phys_cluster_id = (cpu->cluster_type == CLUSTER_TYPE_P)" in machine, "cpu.slot_contract")
    require('!PE_parse_boot_argn("timebase-hz"' in early and "ml_timebase_scale_num = num;" in early and
            "ml_timebase_scale_den = den;" in early and "ml_timebase_scale_den == 4" in machine and
            "hardware == 38400000ULL" in patches["soc04"], "cpu.clock")
    # Do not construct or output architecture headers, especially those changing platform protections.
    require("+++ b/pexpert/pexpert/arm64/BCM2837.h" in patches["base"] and
            "+#define NO_MONITOR 1" in patches["base"] and
            "+++ b/osfmk/arm64/proc_reg.h" in patches["base"] and
            "#define CPMU_PMC_COUNT 10" in patches["page"], "header.scope_drift")
    return {
        "exact_hunk_checks": checks, "selected_cpu_hunks": sum(checks[k]["matched"] for k in chosen),
        "examined_files_only": list(CPU_FILES), "max_cpus_in_projection": 16, "driver_slots": 16,
        "platform_max_cpu_clusters_in_projection": 2, "physical_clusters_in_source": 4,
        "logical_cluster_layout_verified": False, "early_affinity_bits_in_projection": 24,
        "candidate_clock_requires_explicit_input_for_scaling": True,
        "soc04_auto_scale_on_38_4_mhz": True,
        "conditional_ratio_for_38_4_to_24": [5, 8], "userspace_fast_path_ratio": [5, 4],
        "fast_path_matches_o80_assumption": False, "observed_o80_counter_hz": None,
        "generated_architecture_headers": False, "header_set_approved_for_compilation": False,
        "full_series_applied": False,
    }


def layer_plan(snaps):
    original = parse_json(b'{"rows":' + read_bytes(ROOT / "repo-lock.json") + b"}")["rows"]
    soc = [r for r in original if (r["slug"], r["resolved_sha"]) == osdelta.PINS["soc"]]
    require(len(soc) == 1, "soc.lock")
    soc_files = {}
    for key in ("configs/xring-o1.config", "patches/xnu/series", SELECTED_SOC.split(":", 1)[1]):
        value = snaps["soc"].source(key)
        require(digest(value.encode("utf8")) == soc[0]["files"][key], "soc.file")
        soc_files[key] = value
    selected_soc_body = soc_files[SELECTED_SOC.split(":", 1)[1]]
    files = re.split(r"^\+\+\+ b/([^\n\t]+).*$", selected_soc_body, flags=re.M)
    soc_hunks = {name: len(re.findall(r"^@@ ", text, re.M)) for name, text in zip(files[1::2], files[2::2])}
    require(soc_hunks == {"osfmk/arm/pmap/pmap.c": 3, "osfmk/arm64/proc_reg.h": 2}, "soc05.scope")
    fragments_text = [
        rehearsal("candidate", ARCH_DIR + "/configs/common.config"), soc_files["configs/xring-o1.config"],
        rehearsal("candidate", OS_DIR + "/configs/macos.config"), read_bytes(BOARD / "configs" / PRIMARY).decode("utf8")]
    local = read_bytes(BOARD / "patches/xnu/series").decode("utf8")
    require(listing(local) == listing(rehearsal("jinghu", "patches/xnu/series")) == [SELECTED_SOC],
            "soc.subset_drift")
    os_path = OS_DIR + "/patches/xnu/series"
    os_text = snaps["candidate"].source(os_path)
    evidence = osdelta.load_evidence()
    require(digest(os_text.encode("utf8")) == evidence["selected_text"]["candidate"][os_path]["sha256"],
            "os.series_drift")
    arch = ("arch", "candidate", ARCH_DIR + "/patches/xnu",
            rehearsal("candidate", ARCH_DIR + "/patches/xnu/series"))
    mac = ("os", "candidate", OS_DIR + "/patches/xnu", os_text)
    adapted = ("soc", "device", "patches/xnu", local)
    full = ("soc", "soc", "patches/xnu", soc_files["patches/xnu/series"])
    indexes = {k: v.index for k, v in snaps.items()}
    plan = ordered([arch, adapted, mac], indexes)
    alternative = ordered([arch, full, mac], indexes)
    counts = {k: sum(row[0] == k for row in plan) for k in ("arch", "soc", "os")}
    require(counts == {"arch": 90, "soc": 1, "os": 81} and len(alternative) == 181, "series.count")
    paths = [(owner, path) for _, owner, path, _ in plan]
    keys = ("base", "page", "affinity", "clock", "ratio", "user_clock")
    positions = {k: paths.index(PATCHES[k]) + 1 for k in keys}
    require(list(positions.values()) == sorted(positions.values()) and
            all(PATCHES[k] not in paths for k in ("soc01", "soc02", "soc04")) and
            paths[90] == ("soc", SELECTED_SOC.split(":", 1)[1]) and
            ("candidate", OS_PATCH + "macos-machine-config.patch") in paths, "series.cpu_positions")
    index_hash = digest(encode(plan).encode("utf8"))
    require(index_hash == "fb180cec44d833875c19d16a0fafa91ee55bf9e84b9aaef12c7464a3f382a28c", "series.digest")
    present = 0
    for _, role, path, _ in plan:
        src = snaps[role].base / path
        if src.is_file():
            require(src.resolve() == src.absolute(), "series.external_path")
            snaps[role].source(path)
            present += 1
    return {"counts": counts, "unique_index_entries": len(plan), "cached_bodies": present,
            "missing_bodies": len(plan) - present, "order_sha256": index_hash,
            "cpu_positions_one_based": positions, "unfiltered_soc_total": len(alternative),
            "subset_matches_public_jinghu": True, "soc05_touched_files": soc_hunks,
            "full_plan_verified": False}, fragments_text


def family(snaps, board):
    cli = rehearsal("candidate", "scripts/unixnu/cli.py")
    kernel = rehearsal("candidate", "scripts/unixnu/kernel.py")
    patches = rehearsal("candidate", "scripts/unixnu/patches.py")
    shell = rehearsal("candidate", "scripts/build-xnu-4k-baseline.sh")
    machine = rehearsal("candidate", OS_PATCH + "macos-machine-config.patch")
    require("ctx.board.get('kernel', {}).get('config_fragments', [])" in cli and
            "ctx.board.get('kernel', {}).get('patch_series', [])" in patches and
            "inputs.append(source)" in cli and "ctx.refuse_example()" in cli, "parser.route")
    require("script = ctx.tree / 'scripts/build-xnu-4k-baseline.sh'" in kernel and
            "env.setdefault('XNU_ARM64_16K_PAGES', '1' if page_size == 16384 else '0')" in kernel and
            'ARM64_16K_PAGES=$' + '{XNU_ARM64_16K_PAGES:-0}' in shell and
            "-DXNU_ARM64_16K_PAGES=1" in shell and ".page-size-mode" in shell, "page.route")
    require("env['UNIXNU_IOS_VERSION'] = profile['ios_version']" in kernel and
            "env['UNIXNU_XNU_TARGET'] = profile.get('target', 'ios')" in kernel and
            "UNIXNU_XNU_ARCH" in kernel and "macosx) XNU_TARGET_DEFINE=-DXNU_TARGET_OS_OSX" in shell and
            'SDKROOT="$' + '{XNU_SDKROOT:-iphoneos}"' in shell and
            "installhdrs SDKROOT=macosx" in shell and "-miphoneos-version-min=$IOS_VERSION" in shell and
            "MACHINE_CONFIGS=BCM2837" in shell and "+++ b/config/MASTER.arm64.bcm2837" in machine,
            "platform.route")
    doc = snaps["candidate"].doc(OS_DIR + "/profile.toml")
    require(doc["os"]["name"] == board["board"]["os_profile"] == FINAL and
            doc["os"]["arch"] == "arm64e" and doc["os"]["target"] == "macosx" and
            doc["os"]["xnu_version"] == "12377.121.6" and doc["os"]["xnu_revision"] == XNU[1] and
            doc["os"]["ios_version"] == "27.0" and doc["ipsw"]["build"] == "26C62" and
            doc["ipsw"]["version"] == "27.3", "platform.identity")
    return {"os_target": "macosx", "target_macro": "XNU_TARGET_OS_OSX", "userspace_version": "27.3",
            "userspace_build": "26C62", "kernel_architecture": "arm64e",
            "kernel_deployment": "27.0", "kernel_sdk_default": "iphoneos", "installhdrs_sdk": "macosx",
            "machine_configuration": "BCM2837", "xnu_version": doc["os"]["xnu_version"],
            "xnu_revision": doc["os"]["xnu_revision"], "darwin_source": doc["os"]["darwin"],
            "entrypoint": "scripts/build-xnu-4k-baseline.sh", "supports_page_modes": [4096, 16384],
            "selected_hardware_page_size": None, "runtime_abi_verified": False}


def reviewed(snaps, board, porting, raw_layers):
    """Use the reviewed baseline status parser, never the candidate's build or patch modules."""
    require(sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.utf8_mode,
            "parser.use_isolated_python")
    root = snaps["candidate"].base
    soc = snaps["soc"].base
    scripts = snaps["baseline"].base / "scripts"
    dormant = OUTPUT / "never-written"
    require(not dormant.exists() and not (scripts / "unixnu/__pycache__").exists() and
            not any(k == "unixnu" or k.startswith("unixnu.") for k in sys.modules), "parser.state")
    active = True

    def guard(event, args):
        if not active:
            return
        if event.startswith(("socket.", "subprocess.", "os.system", "os.spawn", "os.exec")) or event in {
                "os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.link", "os.symlink", "os.truncate"}:
            raise PermissionError(event)
        if event == "open":
            _, mode, flags = args
            if (mode and any(x in mode for x in "wax+")) or flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
                raise PermissionError("parser.write")

    sys.addaudithook(guard)
    sys.path.insert(0, str(scripts))
    try:
        from unixnu import config, profiles, util
        config.ROOT = root

        def status(device):
            args = SimpleNamespace(device=str(device), command="status", out=str(dormant),
                                   local_module=["soc:xring-o1=" + str(soc)], local=None,
                                   jobs=1, target=None, os=FINAL)
            context = config.Context(args)
            require(context.example and context.schema_version == 2 and context.name == "jinghu"
                    and context.soc.path == soc and context.board["board"]["os_profile"] == FINAL
                    and context.board["ipsw"]["build"] == "26C62", "parser.identity")
            try:
                context.refuse_example()
            except util.Error as exc:
                require("EXAMPLE" in str(exc), "parser.refusal")
            else:
                raise ValueError("parser.guard")
            return context

        prior = status(dry.DEVICE)
        ctx = status(BOARD)
        require(ctx.raw_board == board and ctx.config_name == PRIMARY, "parser.profile")
        old = prior.board["kernel"]
        new = ctx.board["kernel"]
        require(old["config_fragments"] == [CONFIGS[1]] and old["patch_series"] == ["soc:patches/xnu/series"],
                "parser.previous_changed")
        require(new["config_fragments"] == CONFIGS and new["patch_series"] == SERIES, "parser.order")
        runpy.run_path(str(scripts / "porting-record.py"))["validate"](porting, ctx.raw_board, "jinghu")
        for ref in CONFIGS + SERIES:
            path = profiles.resolve_path(ctx, ref)
            require(path.is_file() and path.resolve() == path.absolute(), "parser.paths")
        parsed = [(label, config.parse_config(text)) for label, text in zip(CONFIGS + [PRIMARY], raw_layers)]
        summary = fragments(parsed)
        merged = config.parse_config("\n".join(raw_layers))
        require(merged == {k: v for _, layer in parsed for k, v in layer.items()}, "parser.merged_options")
        require(config.active_page_size(ctx) == 4096 and
                config.active_page_size(SimpleNamespace(board=ctx.board, config={"XNU_ARM64_16K_PAGES": True}))
                == 16384, "parser.page_options")
        require(ctx.board["os"]["xnu_revision"] == XNU[1] and
                ctx.board["os"]["target"] == "macosx" and ctx.board["os"]["ios_version"] == "27.0",
                "parser.profile_drift")
        return {**summary, "profile": FINAL, "defconfig": ctx.config_name, "status_only": True,
                "prior_fragments": old["config_fragments"], "prior_series": old["patch_series"],
                "resolved_fragments": new["config_fragments"], "resolved_series": new["patch_series"],
                "guard_refused_example": True, "default_page_bytes": 4096, "probe_page_bytes": 16384}
    except Exception as exc:
        if type(exc).__module__ == "unixnu.util":
            raise ValueError("parser.status_error") from None
        raise
    finally:
        active = False
        sys.path.remove(str(scripts))
        for key in list(sys.modules):
            if key == "unixnu" or key.startswith("unixnu."):
                del sys.modules[key]


def inspect(sources=False, parser=False):
    board, porting, hashes = read_board()
    evidence = osdelta.load_evidence()
    osdelta.compare(evidence)
    report = {"status": "local-inspection", "source_checked": False, "parser_replayed": False,
              "candidate": osdelta.PINS["candidate"][1], "soc": osdelta.PINS["soc"][1],
              "xnu": XNU[1], "sample_sha256": hashes, "example": True, "native_target": "blocked",
              "bootable": False, "device_verified": False, "build_scripts_executed": False,
              "patches_written": 0, "blocked": ["example_only", "full_patch_plan_not_applied",
                "header_set_not_approved", "cluster_mapping_unverified", "timebase_ownership_unverified",
                "unverified_26C62_components", "no_target_boot"]}
    if sources or parser:
        snaps = dry.verify_inputs()
        plan, raw = layer_plan(snaps)
        report.update(status="host-verified", source_checked=True, series=plan, cpu=contexts(),
                      platform=family(snaps, board))
        if parser:
            report.update(parser_replayed=True, parser=reviewed(snaps, board, porting, raw))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", action="store_true", help="Verify local pinned texts and Git indexes")
    parser.add_argument("--reviewed", action="store_true", help="Also replay reviewed Format 2 status parsing")
    parser.add_argument("--require-target", action="store_true")
    args = parser.parse_args(argv)
    name = "format2" if args.reviewed else "sources" if args.sources else "offline"
    try:
        result = inspect(args.sources, args.reviewed)
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, RuntimeError, ImportError,
            RecursionError) as exc:
        reason = str(exc) if type(exc) is ValueError and re.fullmatch("[a-zA-Z0-9_.]+", str(exc)) else "invalid_input"
        result = {"status": "invalid", "blocked": [reason], "bootable": False, "native_target": "blocked"}
    note = (f"# XNU 输入顺序核对\n\n当前结果为 {result['status']}。未构建内核，未生成设备包。"
            f"详见 [复核范围](../../docs/kernel-series.md) 与 [JSON]({name}.json)。\n")
    publish(OUTPUT, name, result, note)
    print(name, result["status"], "native target blocked", result["blocked"])
    return 2 if result["status"] == "invalid" or args.require_target else 0


if __name__ == "__main__":
    raise SystemExit(main())
