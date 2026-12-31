# Windows 主机复核

主测试集共 1228 项，通过 1228，失败或错误 0，跳过 0。重复运行与原生对照不重复计入用例数。

命令与检查共 170 项，符合预期 170 项。非零期望值为主动拒绝测试。复核时间 2026-12-31T16:10:25+00:00。

原始 DTC 对照使用工程内由公开源码编译的工具。验证可执行文件和来源后仅为单元测试子进程提供，不改系统设置。干净副本也使用这个独立主机工具。所有板级回放均使用合成输入。预期拒绝属于防误判测试，不表示相关功能已在平板上实现。

| 命令 | 期望 | 实际 | 结论 |
|---|---:|---:|---|
| `python tools/catalog.py` | 0 | 0 | 通过 |
| `python fixtures/fdt/make_fixture.py` | 0 | 0 | 通过 |
| `python tools/jinghu_memory.py --input fixtures/o80-synthetic.json --out reports/memory` | 0 | 0 | 通过 |
| `python tools/jinghu_memory.py --input fixtures/o80-damaged.json --out reports/memory/negative` | 2 | 2 | 通过 |
| `python tools/jinghu_fdt.py --meta fixtures/fdt/synthetic.json --dtb fixtures/fdt/synthetic.dtb --efi fixtures/fdt/synthetic.efi.bin --out reports/fdt` | 0 | 0 | 通过 |
| `python tools/bank_budget.py` | 0 | 0 | 通过 |
| `python tools/span_bounds.py` | 0 | 0 | 通过 |
| `python tools/memory_lab.py` | 0 | 0 | 通过 |
| `python tools/board.py --offline` | 0 | 0 | 通过 |
| `python tools/board.py --offline --ram-gb 12` | 0 | 0 | 通过 |
| `python tools/board.py --offline --ram-gb 16 --require-boot` | 2 | 2 | 通过 |
| `python -m tools.bringup.capacity` | 0 | 0 | 通过 |
| `python -m tools.bringup.dual` | 0 | 0 | 通过 |
| `python tools/board.py --offline --require-boot` | 2 | 2 | 通过 |
| `python tools/xnu_host/evidence.py` | 0 | 0 | 通过 |
| `python tools/xnu_host/evidence.py --require-boot` | 2 | 2 | 通过 |
| `python -m tools.bringup.evidence` | 0 | 0 | 通过 |
| `python -m tools.bringup.evidence --require-boot` | 2 | 2 | 通过 |
| `python -m tools.bringup.direction --check` | 0 | 0 | 通过 |
| `python tools/input_demo.py` | 0 | 0 | 通过 |
| `python tools/gop.py --input fixtures/input/gop-synthetic.json --out reports/input/gop.json` | 0 | 0 | 通过 |
| `python tools/gop_handoff.py --input fixtures/input/gop-handoff.json --out reports/input/gop-handoff.json` | 0 | 0 | 通过 |
| `python tools/input_replay.py --input fixtures/input/gt7997f-synthetic.json --out reports/input/gt7997f.json` | 0 | 0 | 通过 |
| `python tools/input_pogo.py --input fixtures/input/pogo-synthetic.json --out reports/input/pogo.json` | 0 | 0 | 通过 |
| `python tools/acceptance.py` | 0 | 0 | 通过 |
| `python tools/arrival.py` | 0 | 0 | 通过 |
| `python tools/arrival.py --require-boot` | 2 | 2 | 通过 |
| `python tools/arrival.py --input fixtures/arrival/arrival.json` | 2 | 2 | 通过 |
| `python tools/handoff_record.py --demo` | 0 | 0 | 通过 |
| `python tools/handoff_record.py --template` | 2 | 2 | 通过 |
| `python tools/entry_source.py` | 0 | 0 | 通过 |
| `python tools/hob_review.py --demo` | 0 | 0 | 通过 |
| `python tools/table_route.py` | 0 | 0 | 通过 |
| `python tools/fdt_policy.py` | 0 | 0 | 通过 |
| `python tools/boot_session.py` | 0 | 0 | 通过 |
| `python tools/boot_session.py --require-device` | 2 | 2 | 通过 |
| `python tools/ufs_handoff.py --demo` | 0 | 0 | 通过 |
| `python tools/ufs_handoff.py --template` | 2 | 2 | 通过 |
| `python tools/dma_coverage.py --demo` | 0 | 0 | 通过 |
| `python tools/adt_projection.py --demo` | 0 | 0 | 通过 |
| `python tools/digitizer.py` | 0 | 0 | 通过 |
| `python tools/cpu_boot.py` | 0 | 0 | 通过 |
| `python tools/cpu_boot.py --require-device` | 2 | 2 | 通过 |
| `python tools/kernel_series.py` | 0 | 0 | 通过 |
| `python tools/kernel_memory.py` | 0 | 0 | 通过 |
| `python tools/vm_display.py` | 0 | 0 | 通过 |
| `python tools/kernel_gitcheck.py` | 0 | 0 | 通过 |
| `python tools/mali_bridge.py` | 0 | 0 | 通过 |
| `python tools/mali_bridge.py --require-device` | 2 | 2 | 通过 |
| `python tools/desk_replay_fixture.py` | 0 | 0 | 通过 |
| `python tools/desk_replay.py` | 0 | 0 | 通过 |
| `python tools/desk_replay.py --input fixtures/desk-replay/synthetic.json --out reports/desk-replay/synthetic` | 0 | 0 | 通过 |
| `python tools/goodix_delta.py` | 0 | 0 | 通过 |
| `python tools/radio_native.py` | 0 | 0 | 通过 |
| `python tools/pd_session.py` | 0 | 0 | 通过 |
| `python tools/pd_session.py --input fixtures/pd-session/synthetic.json --out reports/pd-session/synthetic` | 0 | 0 | 通过 |
| `python tools/pps_refresh.py` | 0 | 0 | 通过 |
| `python tools/pps_refresh.py --synthetic` | 0 | 0 | 通过 |
| `python tools/app_session.py --check-assets` | 0 | 0 | 通过 |
| `python tools/app_session.py --demo` | 0 | 0 | 通过 |
| `python tools/mu_dynamic.py` | 0 | 0 | 通过 |
| `python tools/ram_pressure.py` | 0 | 0 | 通过 |
| `python tools/osdelta.py` | 0 | 0 | 通过 |
| `python tools/osdelta.py --require-target` | 2 | 2 | 通过 |
| `python tools/release_dry.py --report` | 0 | 0 | 通过 |
| `python tools/release_dry.py --require-target` | 2 | 2 | 通过 |
| `python tools/energy_audit.py` | 0 | 0 | 通过 |
| `python tools/menubar/verify_meter.py --sources` | 0 | 0 | 通过 |
| `python tools/acceptance.py --input fixtures/acceptance/o80-16.json --out reports/acceptance/o80-16` | 0 | 0 | 通过 |
| `python tools/energy_audit.py --input fixtures/energy/o80-16.json --out reports/energy/o80-16` | 0 | 0 | 通过 |
| `python tools/sleep_audit.py --input fixtures/sleep/o80-16.json --energy fixtures/energy/o80-16.json --out reports/sleep/o80-16` | 0 | 0 | 通过 |
| `python tools/energy_audit.py --input fixtures/energy/synthetic.json --out reports/energy/synthetic` | 0 | 0 | 通过 |
| `python tools/pps_audit.py` | 0 | 0 | 通过 |
| `python tools/pps_audit.py --input fixtures/power/synthetic-pps.json --out reports/power/synthetic` | 0 | 0 | 通过 |
| `python tools/charge_paths.py` | 0 | 0 | 通过 |
| `python tools/pd_capture.py` | 0 | 0 | 通过 |
| `python tools/pps_audit.py --input fixtures/power/synthetic-fixed-5v.json --out reports/power/synthetic-fixed-5v` | 0 | 0 | 通过 |
| `python tools/pps_audit.py --input fixtures/power/synthetic-fixed-60.json --out reports/power/synthetic-fixed-60` | 0 | 0 | 通过 |
| `python tools/pps_audit.py --input fixtures/power/synthetic-fixed-65.json --out reports/power/synthetic-fixed-65` | 0 | 0 | 通过 |
| `python tools/pps_audit.py --input fixtures/power/synthetic-pps-60.json --out reports/power/synthetic-pps-60` | 0 | 0 | 通过 |
| `python tools/o80_audio.py` | 0 | 0 | 通过 |
| `python tools/sleep_audit.py` | 0 | 0 | 通过 |
| `python tools/sleep_audit.py --input fixtures/sleep/synthetic.json --energy fixtures/sleep/energy-synthetic.json --out reports/sleep/synthetic` | 0 | 0 | 通过 |
| `python tools/os_gate.py --input fixtures/os/synthetic-manifest.json --system-version fixtures/os/synthetic-SystemVersion.plist --abi fixtures/os/synthetic-abi.json` | 0 | 0 | 通过 |
| `python tools/verify_sources.py` | 0 | 0 | 通过 |
| `python tools/refresh_20261229.py` | 0 | 0 | 通过 |
| `python tools/osdelta.py --check-cache --report` | 0 | 0 | 通过 |
| `python -I -B -X utf8 tools/release_dry.py --reviewed --report` | 0 | 0 | 通过 |
| `python -I -B -X utf8 tools/release_dry.py --reviewed --require-target` | 2 | 2 | 通过 |
| `python tools/source_memory.py` | 0 | 0 | 通过 |
| `python tools/window.py` | 0 | 0 | 通过 |
| `python tools/o80_platform.py` | 0 | 0 | 通过 |
| `python tools/board.py` | 0 | 0 | 通过 |
| `python tools/linked_replay.py` | 0 | 0 | 通过 |
| `python tools/gop_panels.py` | 0 | 0 | 通过 |
| `python tools/radio_replay.py` | 0 | 0 | 通过 |
| `python tools/mali_abi.py` | 0 | 0 | 通过 |
| `python tools/erhai_replay.py` | 0 | 0 | 通过 |
| `python tools/memory_native.py` | 0 | 0 | 通过 |
| `python tools/platform_native.py` | 0 | 0 | 通过 |
| `python tools/ufs_host.py` | 0 | 0 | 通过 |
| `python tools/fdt_oracle.py` | 0 | 0 | 通过 |
| `python tools/input_native.py` | 0 | 0 | 通过 |
| `python tools/input_analyze.py` | 0 | 0 | 通过 |
| `python tools/mu_dynamic_native.py` | 0 | 0 | 通过 |
| `python tools/o80_power.py` | 0 | 0 | 通过 |
| `python tools/power_native.py` | 0 | 0 | 通过 |
| `python tools/o80_audio_sources.py` | 0 | 0 | 通过 |
| `python tools/o80_audio_native.py` | 0 | 0 | 通过 |
| `python tools/analyze_drivers.py` | 0 | 0 | 通过 |
| `python tools/ram_pressure.py --native` | 0 | 0 | 通过 |
| `python tools/rehearsal_sources.py` | 0 | 0 | 通过 |
| `python tools/tip_review.py` | 0 | 0 | 通过 |
| `python tools/uefi_sources.py` | 0 | 0 | 通过 |
| `python -m tools.bringup.windows --compare` | 0 | 0 | 通过 |
| `python -m tools.bringup.capacity --mu` | 0 | 0 | 通过 |
| `python -m tools.bringup.board_sources` | 0 | 0 | 通过 |
| `python tools/entry_source.py --sources` | 0 | 0 | 通过 |
| `python tools/entry_source.py --sources --require-target` | 2 | 2 | 通过 |
| `python tools/hob_review.py --check-sources` | 0 | 0 | 通过 |
| `python tools/hob_review_native.py` | 0 | 0 | 通过 |
| `python tools/dtc_project_sources.py` | 0 | 0 | 通过 |
| `python tools/dtc_project.py` | 0 | 0 | 通过 |
| `python tools/dtc_project_check.py` | 0 | 0 | 通过 |
| `python tools/handoff_record.py --check-sources` | 0 | 0 | 通过 |
| `python tools/ufs_handoff.py --check-sources` | 0 | 0 | 通过 |
| `python tools/ufs_handoff_native.py` | 0 | 0 | 通过 |
| `python tools/dma_coverage.py --check-sources` | 0 | 0 | 通过 |
| `python tools/digitizer_native.py` | 0 | 0 | 通过 |
| `python tools/boot_table_oracle.py` | 0 | 0 | 通过 |
| `python tools/adt_projection_native.py` | 0 | 0 | 通过 |
| `python tools/xnu_window_oracle.py` | 0 | 0 | 通过 |
| `python tools/outside_native.py` | 0 | 0 | 通过 |
| `python tools/cpu_boot.py --sources` | 0 | 0 | 通过 |
| `python tools/cpu_boot_native.py --analyze` | 0 | 0 | 通过 |
| `python tools/mali_bridge.py --sources` | 0 | 0 | 通过 |
| `python tools/mali_bridge_native.py --analyze` | 0 | 0 | 通过 |
| `python tools/desk_replay_native.py` | 0 | 0 | 通过 |
| `python tools/goodix_delta_native.py` | 0 | 0 | 通过 |
| `python tools/radio_native_sources.py --check-cache` | 0 | 0 | 通过 |
| `python tools/radio_native_host.py` | 0 | 0 | 通过 |
| `python tools/pd_session_native.py` | 0 | 0 | 通过 |
| `python tools/pps_refresh_sources.py` | 0 | 0 | 通过 |
| `python tools/kernel_series.py --sources` | 0 | 0 | 通过 |
| `python -I -B -X utf8 tools/kernel_series.py --reviewed` | 0 | 0 | 通过 |
| `python -I -B -X utf8 tools/kernel_series.py --reviewed --require-target` | 2 | 2 | 通过 |
| `python tools/kernel_memory.py --sources` | 0 | 0 | 通过 |
| `python tools/vm_display.py --sources` | 0 | 0 | 通过 |
| `python tools/vm_display.py --sources --require-target` | 2 | 2 | 通过 |
| `python tools/kernel_memory.py --sources --require-clean` | 2 | 2 | 通过 |
| `python tools/kernel_gitcheck.py --git-check` | 0 | 0 | 通过 |
| `python tools/kernel_gitcheck.py --git-check --require-clean` | 2 | 2 | 通过 |
| `python tools/arm_objects.py` | 0 | 0 | 通过 |
| `python tools/uefi_objects.py` | 0 | 0 | 通过 |
| `python tools/bank_budget.py --sources` | 0 | 0 | 通过 |
| `python tools/host_board.py` | 0 | 0 | 通过 |
| `python tools/boot_session_native.py` | 0 | 0 | 通过 |
| `python tools/table_route_native.py` | 0 | 0 | 通过 |
| `python tools/fdt_policy.py --native` | 0 | 0 | 通过 |
| `python tools/span_bounds.py --native` | 0 | 0 | 通过 |
| `python tools/board_matrix.py` | 0 | 0 | 通过 |
| `python tools/arm_replay.py` | 0 | 0 | 通过 |
| `python tools/xnu_objects.py` | 0 | 0 | 通过 |
| `python tools/xnu_objects.py --require-kernel` | 2 | 2 | 通过 |
| `python tools/repeat_build.py` | 0 | 0 | 通过 |
| `python -I -B -X utf8 tools/check_format.py` | 0 | 0 | 通过 |
| `python tools/os_profile.py --os macos-27.3-26C62` | 3 | 3 | 通过 |
| `python tools/os_profile.py --os macos-27` | 2 | 2 | 通过 |
| `python -m unittest discover -s tests -v` | 0 | 0 | 通过 |
| `python -m unittest discover -s tests -v`（无 refs 副本） | 0 | 0 | 通过 |

本轮覆盖的工具、驱动、板级输入、测试与固定夹具共 547 项。

输入清单 SHA-256 e01cf3e685f514c8f45cd8051686ca988b178c952aaf20970f9d636f26da1568

运行前后输入一致。
