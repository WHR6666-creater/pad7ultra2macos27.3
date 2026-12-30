"""Verify the extended offline receipts. An explicit boot requirement always fails closed."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

from . import bundles, prelink, restore, route, sources, qualification
from .restore import require
from ..xnu_host.macho import audit_kernel

BASE = sources.PROJECT
REPORT = BASE / "reports/bringup"
NAMES = ("kernel", "repeat", "matrix", "restore", "route", "prelink", "extended-prelink", "bundles")
UNITS = ("O80PAuth", "O80Transfer", "O80Capacity", "O80Blit", "O80Demand", "O80Idle")


def equal(a, b):
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def sha(path):
    require(path.is_file() and path == path.resolve(), "invalid proof file")
    return restore.digest(path.read_bytes())


def read(name):
    require(name in NAMES, "unexpected report")
    return json.loads((REPORT / (name+".json")).read_bytes())


def validate_kernel(observed, base, repeat):
    image = observed["kernel"]
    require(observed["result"] == "host-linked" and observed["example"] is True and
            observed["registered_drivers_verified"] is False and observed["real_memory_bytes"] is None,
            "unsafe extension claim")
    for key in ("bootable", "prelinked", "device_accessed", "device_verified",
                "userspace_abi_verified", "target_executed"):
        require(observed[key] is False, "target status " + key)
    for key in ("prepared_tree", "patched_tree", "patch_count", "compiler_sha256", "page_shift",
                "darwin", "triple", "board", "source_commits", "target_define", "bootstrap_sha256", "kernel_objects", "extra_objects",
                "os_profile", "xnu_source", "rejection_tests", "llvm_undefined"):
        require(equal(observed[key], base[key]), "baseline mismatch: " + key)
    require((image["bytes"], image["sha256"]) == sources.EXTENDED_IMAGE and
            image["flags_noundefs"] is True and type(image["undefined"]) is int and
            image["undefined"] == observed["llvm_undefined"] == 0 and image["kind"] == "MH_EXECUTE" and
            image["arch"] == "arm64e" and image["entry_symbol"] == "__start" and
            image["api_symbols"] == 56 and observed["board_modules"] == 30 and
            observed["baseline_api"] == 46 and observed["extension_symbols_in_link_map"] == 10 and
            observed["additional_exports"] == ["o80_batch_wakes", "o80_capacity_review", "o80_copy_frame",
                                               "o80_idle_hint", "o80_pa_batch", "o80_pa_selftest",
                                               "o80_profile_replay", "o80_review_demand",
                                               "o80_transfer_layout", "o80_transfer_replay"],
            "wrong extended kernel")
    libs = observed["libraries"]
    require(set(libs) == set(base["libraries"]) | {"libO80Checks.a"} and
            libs["libO80Checks.a"]["members"] == len(UNITS) and
            all(equal(libs[k], v) for k, v in base["libraries"].items()),
            "baseline archives replaced")
    require(equal(observed["scripts"], {name: sha(sources.HERE/name)
            for name in ("kernel_build.py", "extra_link.py")}), "build script drift")
    inputs = {unit+s: sha(BASE/"boards/jinghu/bringup"/(unit+s)) for unit in UNITS for s in (".c", ".h")}
    require(equal(inputs, observed["extension_files"]), "board source drift")
    repeated = repeat["matching"]
    require(repeat["separate_outputs"] is True and repeat["links"] == 2 and repeat["bootable"] is False and
            repeat["device_verified"] is False and set(repeated) == {"kernel", "audit", "map"} and
            all(type(item["size"]) is int and item["size"] > 0 and
                re.fullmatch("[0-9a-f]{64}", item["sha256"]) for item in repeated.values()) and
            (repeated["kernel"]["size"], repeated["kernel"]["sha256"]) == sources.EXTENDED_IMAGE and
            repeated["map"]["sha256"] == observed["link_map_sha256"] and
            repeated["audit"]["sha256"] == sha(REPORT/"kernel.json") and
            repeated["audit"]["size"] == (REPORT/"kernel.json").stat().st_size, "repeated build mismatch")


def verify_restore(row):
    require((row["product"], row["build"]) == restore.PRODUCT and
            (row["reference_model"], row["reference_board"]) == restore.IDENTITY[:2] and
            row["identities"] == 198 and row["manifest_sha256"] == restore.MANIFEST[1] and
            row["version_sha256"] == restore.SYSTEM[1] and row["signature_validation_performed"] is False
            and row["installed"] is False and row["code_executed_from_inputs"] is False
            and row["device_verified"] is False, "restore input or scope")
    require(set(row["members"]) == set(restore.MEMBERS), "restore set")
    for name, (kind, n, pin) in restore.MEMBERS.items():
        entry = row["members"][name]
        require((entry["type"], entry["size"], entry["sha256"]) == (kind, n, pin) and
                entry["manifest_sha384_match"] is True and 0 < entry["payload_size"] < n, "member drift")
    cache = row["cache"]
    require((cache["size"], cache["sha256"]) == restore.CACHE and
            (cache["xnu"], cache["darwin"], cache["kind"], cache["arch"]) ==
            ("13432.61.2", "27.3.0", "MH_FILESET", "arm64e"), "cache drift")


def verify_dependencies(a, b, versions):
    for row, kernel in ((a, sources.HOST_IMAGE), (b, sources.EXTENDED_IMAGE)):
        require(row["host_sha256"] == kernel[1] and row["cache_sha256"] == restore.CACHE[1] and
                row["build"] == "26C62" and row["apple_xnu"] == "13432.61.2" and
                row["open_xnu"] == "12377.121.6" and row["status"] == "blocked" and
                row["output_image"] is False and row["comparison"] == "symbol-start-and-visibility",
                "prelink input")
        require((row["roots"], row["exclusions_in_profile"], row["difference"],
                 row["fileset_entries"]) == (73, 4, 8, 370), "dependency inventory")
    require(equal(dict(a, host_sha256=b["host_sha256"]), b), "kernel delta changes coverage")
    require(versions["cache_sha256"] == restore.CACHE[1] and
            versions["parser_sha256"] == bundles.VERSION_SOURCE and
            versions["bundles"] == 391 and versions["compared_versions"] == 225
            and versions["arm64e_kexts"] == 369 and versions["real_apple_payload_executed"] is False,
            "version probe")
    for report in (a, b, versions):
        for key in ("complete_abi_verified", "system_prelinked", "bootable", "device_verified"):
            require(report[key] is False, "unverified ABI or boot claim")
    expected = {
        "collection": (391, 369, 2903, 0, 685198, 3862, 3436, 287, 139, 8),
        "declared": (99, 90, 677, 0, 276613, 3202, 2944, 255, 3, 2),
        "upstream_profile": (91, 82, 606, 5, 245871, 3145, 2894, 249, 2, 2)
    }
    require(set(a["counts"]) == set(versions["groups"]) == set(expected), "selection keys")
    for key, totals in expected.items():
        r, v = a["counts"][key], versions["groups"][key]
        prelink.verify_totals(r)
        require(v["above_version"] == v["below_floor"] == 0 and
                (r["bundles"], r["with_image"], v["declarations"], v["outside_selection"],
                 r["reference_sites"], r["unique_targets"], r["code"], r["data"], r["strict_blockers"],
                 r["unnamed"]) == totals, "unaccounted interface gap")
    verify_links(versions["references"], a["counts"], versions["groups"])


def verify_links(refs, summaries, versions):
    """Reconcile disjoint site classes with both independent declaration and kernel totals."""
    expected = {
        # intra-image, cross-image sites, pairs, outside sites, pairs, providers, indirect pairs/sites, waves
        "collection": (213062, 47712, 787, 0, 0, 0, 17, 120, []),
        "declared": (98386, 7530, 148, 0, 0, 0, 0, 0, []),
        "upstream_profile": (94603, 6535, 124, 8, 5, 4, 0, 0, [4, 4]),
    }
    require(set(refs) == {"recorded_sites", "from_original_kernel", "groups", "beyond_declared",
                          "declared_not_reached", "same_members_as_declared"} and
            set(refs["groups"]) == set(expected), "reference groups")
    require(refs["same_members_as_declared"] is True and
            equal([refs["recorded_sites"], refs["from_original_kernel"], refs["beyond_declared"],
                   refs["declared_not_reached"]], [1017558, 71586, 0, 0]), "reference collection")
    for label, data in expected.items():
        own, cross, pairs, outside, outside_pairs, providers, indirect, sites, waves = data
        kernel = summaries[label]
        observed = refs["groups"][label]
        required = dict(self_sites=own, kernel_sites=kernel["reference_sites"], cross_sites=cross,
                        cross_pairs=pairs, outside_sites=outside, outside_pairs=outside_pairs,
                        outside_providers=providers, declared_outside_observed=outside_pairs,
                        declared_outside_unobserved=0, outside_without_direct_declaration=0,
                        pairs_without_direct_declaration=indirect, sites_without_direct_declaration=sites,
                        additional_per_wave=waves, reachable=kernel["bundles"] + sum(waves))
        require(equal(observed, required) and versions[label]["outside_selection"] == outside_pairs,
                "reference counts changed")
    all_rows = refs["groups"]["collection"]
    require(all_rows["self_sites"] + all_rows["kernel_sites"] + all_rows["cross_sites"] +
            refs["from_original_kernel"] == refs["recorded_sites"] and
            refs["groups"]["upstream_profile"]["reachable"] == summaries["declared"]["bundles"],
            "inconsistent reference accounting")


def verify_route(row):
    require(row["scope"] == "pinned-source-order" and row["references"] ==
            {k: x["commit"] for k, x in sources.pins().items()} and row["protocol_revision"] == 2
            and row["attempts"] == 3 and len(set(row["prior_map"]["identical"])) == 3, "route pins")
    require(row["prior_map"]["earlier"] == route.PRIOR and
            equal(row["subsequent_menu"], dict(commit=route.NEW_MENU, sha256=route.NEW_MENU_SHA,
                  same_contract_checks=True)), "new menu source drift")
    for key in ("app_identifier_match", "protocol_identifier_match", "optional_volume_includes_both",
                "ufs_release_before_route", "usb_teardown_on_success"):
        require(row[key] is True, "source path mismatch")
    for key in ("device_verified", "bootable", "default_macos_enabled", "firmware_executed",
                "payload_volume_verified", "ramdisk_published"):
        require(row[key] is False, "unverified firmware claim")


def verify_matrix(row):
    require(row["kernel_sha256"] == sources.EXTENDED_IMAGE[1] and all(row[x] is False for x in (
        "target_device_executed", "device_verified", "os_prelinked", "bootable")), "matrix scope")
    abi, proto, driver = row["abi"], row["protocol"], row["darwin"]
    require(abi["compiled_separately"] is True and (abi["boot_args"], abi["fields"], abi["alignment"],
            abi["efi_header_bytes"]) == (1152, 13, 8, 40) and abi["xnu_header_sha256"] == sources.XNU_HEADER,
            "boot arguments drift")
    require(proto["request"] == 72 and proto["production_run_xnu"] is True and
            proto["boot_services"] == "synthetic" and proto["test_cases"] == 9, "protocol status")
    require(driver["parser_accepted_link"] is True and driver["changed_production_files"] == 0 and
            len(set(driver["suites"])) == 6 and driver["random_maps"] == 2600 and
            driver["host_unaligned_prototypes"] == 8 and row["geometry"]["file_executed"] is False and
            row["geometry"]["real_kernel_metadata"] is True, "upstream scope")
    r = row["native"]["replay"]
    require(row["native"]["compilers"] == ["clang", "gcc"] and
            row["native"]["undefined_behavior_checks"] is True and r["synthetic"] is True and
            r["bank2_offered"] == 0 and r["real_memory_bytes"] is None and
            (r["trials"], r["maps"]) == (384, 768), "memory evidence")
    f = r["first"]
    require(all(type(x) is int and x >= 0 for x in f.values()) and
            f["main"] + f["bank0"] + f["bank1_lower"] == f["total"] == 9975562240 and
            f["window"] == f["main"] and f["bank0"] == 1605828608 and
            f["head"] >= f["used"] >= row["geometry"]["memory_span"] > row["geometry"]["entry_offset"] > 0,
            "candidate totals")
    qualification.profiles(row["native"], row["geometry"])
    qualification.power(row["native"]["efficiency"])
    arm = row["arm"]
    require(row["native"]["tests"] == ["pauth", "transfer", "energy"] and
            set(arm["assembler_objects"]) == set(UNITS), "missing native tests or target objects")
    for obj in arm["assembler_objects"].values():
        require(obj["coff_machine"] == "ARM64" and all(
            re.fullmatch("[0-9a-f]{64}", obj[k]) for k in ("apple_sha256", "linux_sha256")),
            "missing cross build")
    require(arm["executed"] == "own-linux-user-mode-test" and arm["emulated_valid_calls"] == 65536
            and arm["cpu_max_status"] == 0 and arm["cpu_a53_refused_before_call"] == 77 and
            arm["apple_code_executed"] is arm["kernel_executed"] is arm["pac_on_o80_verified"] is False,
            "PAC scope")
    for ops in (arm["operations"], row["linked_kernel_ops"],
                *(arm["assembler_objects"]["O80PAuth"][k] for k in ("elf_ops", "macho_ops"))):
        require(all(type(ops[name]) is int and ops[name] > 0
                    for name in ("blraa", "pacia", "pacibsp", "retab")), "missing arm64e instruction")
    require(arm["operations"]["blraa"] >= 3 and row["linked_kernel_ops"]["pacga"] > 0, "missing callbacks")


def verify(kernel=None):
    base = json.loads((BASE/"reports/xnu-host/link.json").read_bytes())
    extended = read("kernel")
    validate_kernel(extended, base, read("repeat"))
    verify_restore(read("restore"))
    verify_dependencies(read("prelink"), read("extended-prelink"), read("bundles"))
    verify_route(read("route"))
    verify_matrix(read("matrix"))
    heads = json.loads((REPORT/"heads.json").read_bytes())
    require(heads["primary"] == 9 and len(heads["rows"]) == 11 and
            len({x["repo"] for x in heads["rows"]}) == 11 and all(
                re.fullmatch("[0-9a-f]{40}", r["current"]) and
                r["updated"] is (r["previous"] != r["current"]) and
                r["link"] == "https://github.com/"+r["repo"]+"/commit/"+r["current"]
                for r in heads["rows"]), "inconsistent head comparison")
    mu = [r["current"] for r in heads["rows"][:9] if r["repo"] == "ayyy7128/Mu-XringO1"]
    require(mu == [route.NEW_MENU], "missing or inconsistent Mu head")
    if kernel is not None:
        buf = restore.read_file(kernel, sources.EXTENDED_IMAGE)
        api = (BASE/"boards/jinghu/host-26C62/exports.txt").read_text().splitlines()
        require(equal(audit_kernel(buf, api+extended["additional_exports"]), extended["kernel"]),
                "independent kernel audit mismatch")
    return extended["kernel"]["sha256"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kernel", type=Path)
    p.add_argument("--require-boot", action="store_true")
    args = p.parse_args()
    try:
        print("Verified host receipts", verify(args.kernel))
    except (AttributeError, ValueError, TypeError, OSError, KeyError) as exc:
        print("rejected:", str(exc)[:128], file=sys.stderr)
        return 1
    print("Blocked: full ABI, component prelink and hardware verification remain open.")
    return 2 if args.require_boot else 0


if __name__ == "__main__":
    sys.exit(main())
