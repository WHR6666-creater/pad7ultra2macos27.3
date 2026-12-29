"""Check the latest local milestones independently of how each was originally produced."""

from pathlib import Path
import hashlib, json

if __package__:
    from . import (
        arrival,
        fdt_policy,
        span_bounds,
        arm_replay,
        memory_lab,
        board,
        host_board as host,
        arm_objects as arm,
        xnu_objects as xnu,
        uefi_objects as uefi,
        repeat_build as repeat,
        dtc_project_check as dtc,
        verification_record as stamp,
        bank_budget as budget,
    )
else:
    import arm_replay, memory_lab, fdt_policy, span_bounds
    import arrival, board, host_board as host, arm_objects as arm, xnu_objects as xnu
    import uefi_objects as uefi, repeat_build as repeat, dtc_project_check as dtc
    import verification_record as stamp, bank_budget as budget
ROOT = arm.ROOT
REPORT = ROOT / "reports"


def need(test, msg):
    if not test:
        raise ValueError("delivery." + msg)


def read(name):
    doc = json.loads((REPORT / (name + ".json")).read_text("utf8"))
    if type(doc) is dict:
        for k in (
            "device_verified",
            "target_execution",
            "linked_xnu",
            "bootable",
            "kernel_built",
            "executed_target_code",
            "target_ready",
            "device_accessed",
            "media_accessed",
        ):
            if k in doc:
                need(doc[k] is False, name + "." + k)
    return doc


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def builds():
    arm.zig.verify()
    arm.zig.unpack()
    paths, exports = host.verify_artifacts()
    apple = read("arm-board/build")
    native = read("host-board/summary")
    matrix = read("host-board/matrix")
    need(
        apple["compiler"]["archive_sha256"] == arm.zig.SHA
        and apple["compiler"]["file_sha256"] == digest(arm.zig.PROGRAM)
        and apple["profile"]["build"] == "26C62"
        and not apple["compiled_full_kernel"]
        and apple["profile"]["sdk_available"] is False,
        "toolchain",
    )
    need(
        all(
            row["missing_xnu_builtins"] == arm.MACROS
            and row["boot_layout"]["abi"]["size"] == 1152
            and row["member_count"] == len(paths)
            for row in apple["targets"]
        ),
        "archives",
    )
    need(
        native["arm_build_sha256"] == digest(arm.REPORT / "build.json")
        and native["dll_sha256"]
        == matrix["dll_sha256"]
        == {v: digest(host.BUILD / (v + ".dll")) for v in host.VENDORS},
        "dll_provenance",
    )
    calls = matrix["calls_by_name"]
    need(
        matrix["status"] == native["status"] == "host-verified"
        and native["drivers"] == matrix["board_files"] == len(paths)
        and sorted(calls) == native["exports"] == exports
        and len(calls) == matrix["unique_functions"]
        and native["cpp_power_runs"] == 2
        and min(calls.values()) > 0
        and matrix["calls_per_build"] == sum(calls.values())
        and matrix["disagreements"] == 0,
        "whole_board",
    )
    k = xnu.verify_local()
    need(
        k["per_target_objects"] == 8 and not k["linked_kernel"] and not k["ran_arm_code"],
        "xnu_limit",
    )
    f = uefi.verify_local()
    need(
        f["firmware_match"] is None
        and f["x64"]["unexpected_differences"] == 0
        and f["reproducible_except_coff_timestamp"] == len(uefi.SYMBOLS),
        "efi",
    )
    table = read("table-route/native")
    need(
        table["header_guid_verified"]
        and not table["selected_for_boot"]
        and table["object_source_sha256"] == digest(ROOT / "drivers/handoff/JinghuHob.c")
        and table["coff_sha256"] == f["objects"]["JinghuHob"]["sha256"]
        and table["header_side_sha256"] == f["host_dll_sha256"]
        and table["per_build"] == matrix["checks_per_build"]["dtb_table"]
        and table["per_build"]["current_provider_rejected"] == 1,
        "dtb_route",
    )
    policy = read("table-route/policy-native")
    reference = read("table-route/policy")
    source = fdt_policy.h.sources()["files"][fdt_policy.h.inp.DXE]
    need(
        policy["status"] == "host-verified"
        and reference["status"] == "synthetic-only"
        and all(
            item[k] == flag and type(item[k]) is type(flag)
            for item in (reference, policy)
            for k, flag in fdt_policy.SAFE.items()
        )
        and policy["counts"] == reference["counts"] == fdt_policy.matrix()
        and policy["counts"]["pairs"] == 72
        and policy["counts"]["promotions_to_ram"] == 0
        and policy["size_controls"] == dict(valid=10, rejected=1)
        and policy["invalid_buffers"] == 13
        and policy["checked_consumers"] == 2
        and (policy["provider"], policy["proposal"]) == fdt_policy.TYPES
        and policy["provider_sha256"] == source["sha256"]
        and policy["provider_revision"] == source["revision"]
        and policy["object_sha256"] == f["objects"]["fdt_policy"]["sha256"]
        and policy["host_sha256"] == f["host_dll_sha256"]
        and policy["source_sha256"] == digest(ROOT / "tests/native/uefi_fdt_policy.c"),
        "copy_policy",
    )
    sweep = read("memory/budget/offset-native")
    model = read("memory/budget/offset")
    need(
        model["status"] == "synthetic-only"
        and sweep["status"] == "host-verified"
        and sweep["data"] == model["data"] == span_bounds.analyze()
        and sweep["data"]["geometries"] == 8192
        and sweep["board_dll_sha256"] == native["dll_sha256"]
        and sweep["header_dll_sha256"] == f["host_dll_sha256"]
        and sweep["object_sha256"] == f["objects"]["JinghuSpan"]["sha256"]
        and sweep["controls"] == matrix["checks_per_build"]["check_controls"]
        and calls["jh_span_bound"] == 46
        and sweep["loader_sha256"] == "c69b5d21d7e0d837b1a74bd9c22ac71d473d4edf66b2e2cdb28a7784dc5a8ceb"
        and sweep["low_policy_sha256"] == "9496b5b0f92c93e55a00f878a8619e8f5ec9839dc82be71408bc3e408cf36f53"
        and all(
            item[k] == flag and type(item[k]) is type(flag)
            for item in (sweep, model)
            for k, flag in span_bounds.SAFE.items()
        ),
        "window_offsets",
    )
    r = repeat.verify_local()
    need(
        r["same_files"] == 3 * (len(paths) + 4 + 8 + 2)
        and r["primary_libraries"] == 6
        and r["coff_timestamp_normalized"] == len(uefi.SYMBOLS)
        and r["compiler_sha256"] == apple["compiler"]["file_sha256"],
        "repeated_files",
    )
    need(dtc.verified_binary().is_file(), "dtc")
    d = read("dtc-project/synthetic")
    need(
        d["status"] == "passed"
        and d["binary_sha256"] == dtc.BINARY_SHA256
        and d["positive_diagnostics"] == 0
        and d["main_sample_framebuffer_unit_matches_reg"]
        and d["original_suite"]["compare_with_dtc"] == "ok"
        and d["original_suite"]["skipped"] == 0
        and len(d["cases"]) == d["dtc_invocations"] == 29
        and d["expected_rejections"] == 7,
        "dtc_run",
    )
    target = arm_replay.verify_local()
    need(
        target["cases_per_host"] == 3548
        and target["distinct_interfaces"] == 14
        and not target["executed_on_device"]
        and not target["arm_hardware_execution"]
        and target["steps_per_host"] == 916445
        and all(t["calls"]["jh_span_bound"] == 142 for t in target["targets"].values()),
        "arm_integer_replay",
    )
    return dict(
        arm_subset_calls_per_build=target["cases_per_host"],
        arm_subset_functions=target["distinct_interfaces"],
        board_drivers=len(paths),
        calls_per_host_build=sum(calls.values()),
        public_functions=len(calls),
        mach_targets=len(apple["targets"]),
        xnu_units_per_target=k["per_target_objects"],
        coff_units=len(f["objects"]),
        fdt_policy_pairs=policy["counts"]["pairs"],
        offset_geometries=sweep["data"]["geometries"],
        reproduced_files=r["same_files"],
        device_verified=False,
    )


def sessions():
    vm = read("vm-display/sources")
    need(
        vm["source_checked"]
        and not vm["capacity_verified"]
        and not vm["live_statistics_collected"]
        and vm["managed_device_bytes"] is None
        and vm["stable_usable_device_bytes"] is None
        and vm["authorized_increment_bytes"] == 0
        and not vm["vm_settings_modified"],
        "vm_sources",
    )
    b = read("boot-session/native")
    need(
        b["disagreements"] == 0
        and b["actual_device_bytes"] is None
        and b["actual_free_bytes"] is None
        and b["counts_per_compiler"] == {"accepted": 659, "rejected": 136901},
        "boot",
    )
    oracle = read("boot-session/oracle")
    need(
        oracle["session_maps"] == 24
        and oracle["random_maps"] == 2000
        and oracle["mismatches"] == 0,
        "tables",
    )
    adt = read("adt-projection/native")
    need(
        adt["valid_comparisons"] == 744
        and adt["verified_values"] == 4464
        and adt["differences"] == adt["unrelated_values_exported"] == adt["full_trees_saved"] == 0,
        "adt",
    )
    series = read("kernel-series/format2")
    need(
        series["parser_replayed"]
        and series["source_checked"]
        and series["example"]
        and series["native_target"] == "blocked"
        and series["platform"]["userspace_build"] == "26C62"
        and series["series"]["counts"] == dict(arch=90, soc=1, os=81)
        and not series["series"]["full_plan_verified"]
        and series["series"]["unique_index_entries"] == 172,
        "release_selection",
    )
    subset = read("kernel-memory/sources")
    git = read("kernel-gitcheck/git-check")
    delta = git["metadata"]["coordinate_disagreements"]
    need(
        not subset["full_series_verified"]
        and subset["rejected_slots"] == [146]
        and not git["slot_146_verified_by_git"]
        and git["host_git_invoked"]
        and len(delta) == 1
        and delta[0]["slot"] == 146
        and delta[0]["hunk"] == 22
        and delta[0]["strict_delta_error"] == -1
        and len(git["control"]["cases"]) == 9,
        "patch_limits",
    )
    top = read("tip-20261229/summary")
    need(
        top["primary_count"] == 9
        and top["selected_texts"] == 14
        and top["jinghu_unchanged"]
        and top["main_profile"] == "macos-27.3-26C5035r"
        and top["candidate_build"] == "26C62",
        "branch",
    )
    obs = read("entry-source/sources")
    need(
        obs["block_protocol_published"] is None
        and not obs["entry_hob_observed"]
        and not obs["same_fdt_proven"]
        and obs["same_firmware_identity"] is None,
        "entry",
    )
    for path in ("hob-review/native", "table-route/native", "table-route/offline"):
        t = read(path)
        need(
            t["actual_entry_hob"] is None
            and t["actual_ramdisk_published"] is None
            and not t["hob_emitted"]
            and t["authorized_increment_bytes"] == 0,
            path,
        )
    dma = read("dma-coverage/demo")
    ufs = read("ufs-handoff/native")
    for d in (dma, ufs):
        need(
            d["storage_writes"] == d["issued_commands"] == 0
            and not d["hardware_transport"]
            and not d["dma_authorized"]
            and d["hardware_read_bytes"] is None,
            "ufs",
        )
    need(
        dma["example_count"] == 16
        and dma["missing_subpage_controls"] == 94
        and not dma["smmu_programmed"]
        and dma["issued_mappings"] == 0,
        "dma",
    )
    for name in (
        "goodix-delta/native",
        "radio-native/native",
        "pd-session/native",
        "pps-refresh/synthetic/summary",
    ):
        need(read(name)["hardware_commands"] == 0, name)
    input_view = read("digitizer/native")
    need(
        input_view["counts"] == read("host-board/matrix")["checks_per_build"]["digitizer"]
        and input_view["device_io"] == input_view["system_input_events"] == 0
        and not input_view["driver_registered"]
        and not input_view["darwin_hid_live"],
        "hid",
    )
    for name, sha in input_view["local_source_sha256"].items():
        need(
            (ROOT / name).resolve().is_relative_to(ROOT) and digest(ROOT / name) == sha, "hid input"
        )
    gpu = read("mali-bridge/source")
    need(
        gpu["hardware_transactions"] == 0
        and gpu["metal_available"] is None
        and gpu["display_hz"] is None,
        "gpu",
    )
    app = read("app-session/summary")
    need(
        app["kind"] == "synthetic"
        and app["rounds"] == 2
        and len(app["cases"]) == 10
        and app["device_result"] is None
        and app["all_consistent"],
        "applications",
    )
    p = read("pps-refresh/synthetic/summary")
    need(
        p["verified_protocol"] is None
        and p["measured_input_mw"] is None
        and p["packets_transmitted"] == 0
        and not p["power_policy_changed"],
        "pps",
    )
    need(read("power/native")["sop"]["rejected"] == 2525, "power roles")


def verify(suites):
    hashes = stamp.manifest()
    for run in suites:
        stamp.verify(run, hashes)
        need(run["dtc_binary_sha256"] == dtc.BINARY_SHA256, "unittest_dtc")
    need([run["with_sources"] for run in suites] == [True, False], "modes")
    required = {
        "arm_objects",
        "arm_replay",
        "memory_lab",
        "vm_display",
        "xnu_objects",
        "uefi_objects",
        "repeat_build",
        "table_route_native",
        "fdt_policy",
        "span_bounds",
        "hob_review_native",
        "dtc_project_check",
        "boot_session_native",
        "board_matrix",
        "bank_budget",
        "kernel_memory",
        "entry_source",
        "dma_coverage",
        "digitizer_native",
        "kernel_gitcheck",
        "adt_projection_native",
        "app_session",
    }
    names = {
        p.split()[1].split("/")[1].split(".")[0]
        for x in suites[0]["checks"]
        if (p := x["command"]).startswith("python tools/")
    }
    need(required <= names, "suite_coverage")
    for suite in suites:
        commands = [step["command"] for step in suite["checks"]]
        need(
            commands.count("python tools/span_bounds.py") == 1
            and commands.count("python tools/span_bounds.py --native") == int(suite["with_sources"])
            and commands.count("python tools/fdt_policy.py") == 1
            and commands.count("python tools/fdt_policy.py --native") == int(suite["with_sources"]),
            "copy_policy_commands",
        )
    info = builds()
    sessions()
    draft = board.inventory()
    board.validate(draft)
    need(
        draft == board.load(board.BOARD / "board.draft.json")
        and board.render(draft) == (REPORT / "board-delta.md").read_text("utf8"),
        "board_evidence",
    )
    status = read("status")
    need(
        not any(status["hardware"].values())
        and status["memory_goal"]["minimum_verified_bytes"] is None
        and status["memory_goal"]["bank2_authorized_increment_bytes"] == 0
        and status["memory_goal"]["stable_on_device"] is None,
        "goals",
    )
    need(
        len({r["feature"] for r in status["stages"]}) == len(status["stages"])
        and all(
            r["status"] in ("planned", "implemented", "host-verified")
            and r["blocked"]
            and (ROOT / r["evidence"]).resolve().is_relative_to(ROOT)
            for r in status["stages"]
        ),
        "stage_states",
    )
    lab = read("memory/budget/lab")
    generated = memory_lab.html()
    need(
        lab["html_sha256"] == arrival.r.digest(generated)
        and lab["combinations"] == 128
        and generated == (memory_lab.OUT / "index.html").read_bytes()
        and all(lab[k] == value for k, value in memory_lab.SAFE.items()),
        "lab",
    )
    commits = read("github-check")
    previous = read("tip-20261229/heads")
    need(
        commits["comparison_utc"] == previous["checked_utc"]
        and len(previous["rows"]) == len(commits["rows"]) == 11
        and not commits["locks_modified"]
        and all(
            x["repo"] == y["repo"]
            and x["branch"] == y["branch"]
            and y["match"]
            and x["current"] == y["comparison"] == y["current"]
            and y["link"] == "https://github.com/" + x["repo"] + "/commit/" + y["current"]
            for x, y in zip(previous["rows"], commits["rows"])
        ),
        "tip_recheck",
    )
    page = read("arrival/summary")
    html = (arrival.OUT / "index.html").read_bytes()
    need(
        page["html_sha256"] == arrival.r.digest(html)
        and html == arrival.html()
        and page["static_memory_by_page"] == arrival.facts()
        and page["permission_granted"] is False
        and page["kernel_managed_bytes"] is None
        and page["charging_protocol"] is None,
        "offline_page",
    )
    for mode in ("sources", "offline"):
        review = read("memory/budget/" + mode)
        need(
            review == budget.analyze(mode == "sources")
            and review["device_acceptance"] is None
            and review["authorized_increment_bytes"] == 0,
            "budget",
        )
        for page_size, values in review["page_results"].items():
            need(
                values["cases"]["base"]["after_loader_shape"]["bytes"]
                == page["static_memory_by_page"][page_size]["total_bytes"],
                "budget_units",
            )
    return dict(**info, inputs_sha256=stamp.fingerprint(hashes), stage_count=len(status["stages"]))
