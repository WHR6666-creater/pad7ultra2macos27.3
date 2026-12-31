"""Offline regression. --sources also requires pinned text, MSVC and verified local Zig."""

import argparse, json, sys, os, subprocess, re, shutil, tempfile

if __package__:
    from . import verification_record as stamp
else:
    import verification_record as stamp
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports"
LOG = REPORT / "private"
ENV = dict(
    os.environ,
    PYTHONDONTWRITEBYTECODE="1",
    PYTHONUTF8="1",
    GIT_TERMINAL_PROMPT="0",
    GIT_NO_LAZY_FETCH="1",
    GIT_ALLOW_PROTOCOL="",
    GIT_CONFIG_GLOBAL=os.devnull,
    GIT_CONFIG_NOSYSTEM="1",
)


def run(cmd, code=0, work=ROOT):
    env = ENV
    if cmd.startswith("-m unittest") and report.get("dtc_binary_sha256"):
        # Validate the executable before each child. The system, current
        # process and other stages never receive a modified search path.
        from dtc_project_check import test_environment

        env = dict(ENV, PATH=test_environment()["PATH"])
    p = subprocess.run(
        [sys.executable, *cmd.split()],
        cwd=work,
        env=env,
        timeout=180,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    out = p.stdout.decode("utf8", "replace")
    for path, rep in ((str(ROOT), "<project>"), (str(Path.home()), "<home>")):
        out = out.replace(path, rep).replace(path.replace("\\", "/"), rep)
    out = re.sub(r"(?i)(token|serial|password|authorization)[=:]\s*[^\s,]+", r"\1=<redacted>", out)
    item = dict(
        command="python " + cmd, expected=code, actual=p.returncode, ok=code == p.returncode
    )
    if cmd.startswith("-m unittest"):
        found = re.search(r"Ran (\d+) tests?", out)
        total = int(found[1]) if found else 0
        skip = out.count(" ... skipped ")
        failed = out.count(" ... FAIL") + out.count(" ... ERROR")
        item.update(total=total, passed=total - skip - failed, failed=failed, skipped=skip)
        item["ok"] = item["ok"] and total > 0 and failed == 0
        if report.get("dtc_binary_sha256"):
            item["dtc_comparison"] = "test_compare_with_dtc_if_installed) ... ok" in out
            item["ok"] = item["ok"] and item["dtc_comparison"]
        item["skipped_cases"] = [l.split(" (")[0] for l in out.splitlines() if " ... skipped " in l]
        if work != ROOT:
            item["workspace"] = "clean copy without refs or build outputs"
    report["checks"].append(item)
    print("OK" if item["ok"] else "FAIL", cmd, "exit", p.returncode, flush=True)
    with (LOG / ("suite.log" if report["with_sources"] else "suite-offline.log")).open(
        "a", encoding="utf8"
    ) as f:
        f.write(item["command"] + "\n" + out + "\n")
    if not item["ok"]:
        print(out[-1400:], flush=True)
    return item


def clean():
    with tempfile.TemporaryDirectory(dir=ROOT / "build", prefix="clean-") as tmp:
        parent = Path(tmp)
        path = parent / "UniXNU-jinghu"
        path.mkdir()
        # The public catalog is inside fixtures, including in a fresh clone.
        for folder in ["tests", "tools", "fixtures", "drivers", "boards"]:
            shutil.copytree(
                ROOT / folder,
                path / folder,
                ignore=shutil.ignore_patterns(
                    "__pycache__", "*.bin", "*.dtb", "*.dll", "*.exe", "*.log", "private"
                ),
            )
        for file in ["repo-lock.json", "reports/platform.json", "reports/memory/source-delta.json",
                     "reports/xnu-host/link.json", *(p.relative_to(ROOT).as_posix()
                     for p in (REPORT / "bringup").glob("*.json"))]:
            dest = path / file
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(ROOT / file, dest)
        return run("-m unittest discover -s tests -v", work=path)


def summarize():
    checks = report["checks"]
    current = stamp.manifest()
    changed = sorted(
        k for k in current.keys() | starting.keys() if current.get(k) != starting.get(k)
    )
    report.update(
        input_files=len(current), input_sha256=stamp.fingerprint(current), inputs_changed=changed
    )
    report["ok"] = not changed and all(r["ok"] for r in checks)
    if changed:
        print("FAIL changed during checks", changed, flush=True)
    report["completed_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    name = "tests" if report["with_sources"] else "tests-offline"
    (REPORT / (name + ".json")).write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf8"
    )
    unit = next(c for c in checks if "total" in c)
    lines = [
        "# Windows 主机复核",
        "",
        f'主测试集共 {unit["total"]} 项，通过 {unit["passed"]}，失败或错误 {unit["failed"]}，跳过 {unit["skipped"]}。重复运行与原生对照不重复计入用例数。',
        "",
        f'命令与检查共 {len(checks)} 项，符合预期 {sum(r["ok"] for r in checks)} 项。非零期望值为主动拒绝测试。复核时间 {report["completed_utc"]}。',
        "",
        (
            "原始 DTC 对照使用工程内由公开源码编译的工具。验证可执行文件和来源后仅为单元测试子进程提供，不改系统设置。干净副本也使用这个独立主机工具。"
            if report.get("dtc_binary_sha256")
            else "本轮未使用项目专属 DTC。对照结果以单测实际执行及跳过清单为准。"
        )
        + "所有板级回放均使用合成输入。预期拒绝属于防误判测试，不表示相关功能已在平板上实现。",
        "",
        "| 命令 | 期望 | 实际 | 结论 |",
        "|---|---:|---:|---|",
    ]
    for r in checks:
        extra = "（无 refs 副本）" if "workspace" in r else ""
        lines.append(
            f'| \u0060{r["command"]}\u0060{extra} | {r["expected"]} | {r["actual"]} | '
            + ("通过" if r["ok"] else "失败")
            + " |"
        )
    lines += [
        "",
        "本轮覆盖的工具、驱动、板级输入、测试与固定夹具共 " + str(len(current)) + " 项。",
        "",
        "输入清单 SHA-256 " + report["input_sha256"],
        "",
        ("运行前后输入一致。" if not changed else "运行期间输入有变，整轮结果无效。"),
    ]
    (REPORT / (name + ".md")).write_text("\n".join(lines) + "\n", "utf8")
    print("primary", unit, "overall", report["ok"])
    return int(not report["ok"])


def main():
    (ROOT / "build").mkdir(exist_ok=True)
    LOG.mkdir(exist_ok=True, parents=True)
    (REPORT / "delivery.json").write_text(
        json.dumps({"status": "incomplete", "device_verified": False}), "utf8"
    )
    mode = "tests" if report["with_sources"] else "tests-offline"
    (REPORT / (mode + ".json")).write_text(
        json.dumps({"ok": False, "status": "incomplete", "checks": []}), "utf8"
    )
    (REPORT / (mode + ".md")).write_text("# 本轮测试尚未完成\n", "utf8")
    (LOG / ("suite.log" if report["with_sources"] else "suite-offline.log")).write_text(
        "Local offline, no target device.\n", "utf8"
    )
    run("tools/catalog.py")
    run("fixtures/fdt/make_fixture.py")
    run("tools/jinghu_memory.py --input fixtures/o80-synthetic.json --out reports/memory")
    run("tools/jinghu_memory.py --input fixtures/o80-damaged.json --out reports/memory/negative", 2)
    run(
        "tools/jinghu_fdt.py --meta fixtures/fdt/synthetic.json --dtb fixtures/fdt/synthetic.dtb --efi fixtures/fdt/synthetic.efi.bin --out reports/fdt"
    )
    run("tools/bank_budget.py")
    run("tools/span_bounds.py")
    run("tools/memory_lab.py")
    run("tools/board.py --offline")
    run("tools/board.py --offline --ram-gb 12")
    run("tools/board.py --offline --ram-gb 16 --require-boot", 2)
    run("-m tools.bringup.capacity")
    run("-m tools.bringup.dual")
    run("tools/board.py --offline --require-boot", 2)
    # Check the Linux link receipt without reusing a local kernel or starting WSL.
    run("tools/xnu_host/evidence.py")
    run("tools/xnu_host/evidence.py --require-boot", 2)
    run("-m tools.bringup.evidence")
    run("-m tools.bringup.evidence --require-boot", 2)
    run("-m tools.bringup.direction --check")
    run("tools/input_demo.py")
    run("tools/gop.py --input fixtures/input/gop-synthetic.json --out reports/input/gop.json")
    run(
        "tools/gop_handoff.py --input fixtures/input/gop-handoff.json --out reports/input/gop-handoff.json"
    )
    run(
        "tools/input_replay.py --input fixtures/input/gt7997f-synthetic.json --out reports/input/gt7997f.json"
    )
    run(
        "tools/input_pogo.py --input fixtures/input/pogo-synthetic.json --out reports/input/pogo.json"
    )
    run("tools/acceptance.py")
    run("tools/arrival.py")
    run("tools/arrival.py --require-boot", 2)
    run("tools/arrival.py --input fixtures/arrival/arrival.json", 2)
    run("tools/handoff_record.py --demo")
    run("tools/handoff_record.py --template", 2)
    run("tools/entry_source.py")
    run("tools/hob_review.py --demo")
    run("tools/table_route.py")
    run("tools/fdt_policy.py")
    run("tools/boot_session.py")
    run("tools/boot_session.py --require-device", 2)
    run("tools/ufs_handoff.py --demo")
    run("tools/ufs_handoff.py --template", 2)
    run("tools/dma_coverage.py --demo")
    run("tools/adt_projection.py --demo")
    run("tools/digitizer.py")
    run("tools/cpu_boot.py")
    run("tools/cpu_boot.py --require-device", 2)
    run("tools/kernel_series.py")
    run("tools/kernel_memory.py")
    run("tools/vm_display.py")
    run("tools/kernel_gitcheck.py")
    run("tools/mali_bridge.py")
    run("tools/mali_bridge.py --require-device", 2)
    run("tools/desk_replay_fixture.py")
    run("tools/desk_replay.py")
    run(
        "tools/desk_replay.py --input fixtures/desk-replay/synthetic.json --out reports/desk-replay/synthetic"
    )
    run("tools/goodix_delta.py")
    run("tools/radio_native.py")
    run("tools/pd_session.py")
    run(
        "tools/pd_session.py --input fixtures/pd-session/synthetic.json --out reports/pd-session/synthetic"
    )
    run("tools/pps_refresh.py")
    run("tools/pps_refresh.py --synthetic")
    run("tools/app_session.py --check-assets")
    run("tools/app_session.py --demo")
    run("tools/mu_dynamic.py")
    run("tools/ram_pressure.py")
    run("tools/osdelta.py")
    run("tools/osdelta.py --require-target", 2)
    run("tools/release_dry.py --report")
    run("tools/release_dry.py --require-target", 2)
    run("tools/energy_audit.py")
    run("tools/menubar/verify_meter.py" + (" --sources" if report["with_sources"] else ""))
    run("tools/acceptance.py --input fixtures/acceptance/o80-16.json --out reports/acceptance/o80-16")
    run("tools/energy_audit.py --input fixtures/energy/o80-16.json --out reports/energy/o80-16")
    run("tools/sleep_audit.py --input fixtures/sleep/o80-16.json "
        "--energy fixtures/energy/o80-16.json --out reports/sleep/o80-16")
    run(
        "tools/energy_audit.py --input fixtures/energy/synthetic.json --out reports/energy/synthetic"
    )
    run("tools/pps_audit.py")
    run(
        "tools/pps_audit.py --input fixtures/power/synthetic-pps.json --out reports/power/synthetic"
    )
    run("tools/charge_paths.py")
    run("tools/pd_capture.py")
    for label in ("fixed-5v", "fixed-60", "fixed-65", "pps-60"):
        run(
            f"tools/pps_audit.py --input fixtures/power/synthetic-{label}.json --out reports/power/synthetic-{label}"
        )
    run("tools/o80_audio.py")
    run("tools/sleep_audit.py")
    run(
        "tools/sleep_audit.py --input fixtures/sleep/synthetic.json --energy fixtures/sleep/energy-synthetic.json --out reports/sleep/synthetic"
    )
    run(
        "tools/os_gate.py --input fixtures/os/synthetic-manifest.json --system-version fixtures/os/synthetic-SystemVersion.plist --abi fixtures/os/synthetic-abi.json"
        + ("" if report["with_sources"] else " --out build/synthetic-os")
    )
    if report["with_sources"] and run("tools/verify_sources.py")["ok"]:
        run("tools/refresh_20261229.py")
        run("tools/osdelta.py --check-cache --report")
        run("-I -B -X utf8 tools/release_dry.py --reviewed --report")
        run("-I -B -X utf8 tools/release_dry.py --reviewed --require-target", 2)
        for name in (
            "source_memory",
            "window",
            "o80_platform",
            "board",
            "linked_replay",
            "gop_panels",
            "radio_replay",
            "mali_abi",
            "erhai_replay",
            "memory_native",
            "platform_native",
            "ufs_host",
            "fdt_oracle",
            "input_native",
            "input_analyze",
            "mu_dynamic_native",
            "o80_power",
            "power_native",
            "o80_audio_sources",
            "o80_audio_native",
            "analyze_drivers",
        ):
            run("tools/" + name + ".py")
        run("tools/ram_pressure.py --native")
        run("tools/rehearsal_sources.py")
        run("tools/tip_review.py")
        run("tools/uefi_sources.py")
        run("-m tools.bringup.windows --compare")
        run("-m tools.bringup.capacity --mu")
        run("-m tools.bringup.board_sources")
        run("tools/entry_source.py --sources")
        run("tools/entry_source.py --sources --require-target", 2)
        run("tools/hob_review.py --check-sources")
        run("tools/hob_review_native.py")
        run("tools/dtc_project_sources.py")
        run("tools/dtc_project.py")
        run("tools/dtc_project_check.py")
        run("tools/handoff_record.py --check-sources")
        run("tools/ufs_handoff.py --check-sources")
        run("tools/ufs_handoff_native.py")
        run("tools/dma_coverage.py --check-sources")
        run("tools/digitizer_native.py")
        run("tools/boot_table_oracle.py")
        run("tools/adt_projection_native.py")
        run("tools/xnu_window_oracle.py")
        run("tools/outside_native.py")
        run("tools/cpu_boot.py --sources")
        run("tools/cpu_boot_native.py --analyze")
        run("tools/mali_bridge.py --sources")
        run("tools/mali_bridge_native.py --analyze")
        run("tools/desk_replay_native.py")
        run("tools/goodix_delta_native.py")
        run("tools/radio_native_sources.py --check-cache")
        run("tools/radio_native_host.py")
        run("tools/pd_session_native.py")
        run("tools/pps_refresh_sources.py")
        run("tools/kernel_series.py --sources")
        run("-I -B -X utf8 tools/kernel_series.py --reviewed")
        run("-I -B -X utf8 tools/kernel_series.py --reviewed --require-target", 2)
        run("tools/kernel_memory.py --sources")
        run("tools/vm_display.py --sources")
        run("tools/vm_display.py --sources --require-target", 2)
        run("tools/kernel_memory.py --sources --require-clean", 2)
        run("tools/kernel_gitcheck.py --git-check")
        run("tools/kernel_gitcheck.py --git-check --require-clean", 2)
        if run("tools/arm_objects.py")["ok"]:
            if run("tools/uefi_objects.py")["ok"]:
                run("tools/bank_budget.py --sources")
            if run("tools/host_board.py")["ok"]:
                run("tools/boot_session_native.py")
                run("tools/table_route_native.py")
                run("tools/fdt_policy.py --native")
                run("tools/span_bounds.py --native")
                run("tools/board_matrix.py")
                run("tools/arm_replay.py")
            if run("tools/xnu_objects.py")["ok"]:
                run("tools/xnu_objects.py --require-kernel", 2)
                run("tools/repeat_build.py")
        run("-I -B -X utf8 tools/check_format.py")
        run("tools/os_profile.py --os macos-27.3-26C62", 3)
        run("tools/os_profile.py --os macos-27", 2)
    if report["with_sources"] or (
        (ROOT / "build/dtc-project/dtc.exe").is_file()
        and (ROOT / "refs/torvalds/linux/bebc6082da0a9f5d47a1ea2edc099bf671058bd4").is_dir()
    ):
        from dtc_project_check import BINARY_SHA256, verified_binary

        verified_binary()
        report["dtc_binary_sha256"] = BINARY_SHA256
    run("-m unittest discover -s tests -v")
    clean()
    return summarize()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", action="store_true")
    options = parser.parse_args()
    starting = stamp.manifest()
    report = dict(device_verified=False, with_sources=options.sources, checks=[])
    raise SystemExit(main())
