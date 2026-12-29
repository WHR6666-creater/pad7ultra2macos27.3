"""Interpret selected compiler-emitted ARM64 integer functions. No user inputs, hardware or native ARM calls."""

if __package__:
    from . import arm_program as p, arm_vectors as v
else:
    import arm_program as p, arm_vectors as v
from pathlib import Path

r, guard = p.host.r, p.guard
OUT = p.arm.ROOT / "reports/arm-replay"
SAFE = dict(
    device_verified=False,
    bootable=False,
    executed_on_device=False,
    arm_hardware_execution=False,
    executed_kernel=False,
    authentication_modeled=False,
    physical_memory_accessed=False,
    boot_services_called=False,
    device_commands=0,
)


def summarize():
    candidate = p.verified()
    libs = p.host.libraries()
    results = {}
    for vendor, lib in zip(p.host.VENDORS, libs, strict=True):
        boards = candidate if not results else p.verified()
        observations = {}
        for arch, board in zip(p.arm.PROFILE, boards, strict=True):
            row = v.run(board, lib)
            record = row["objects"]
            guard(
                all(
                    0 < q["visited_words"] <= q["words"] and q["calls"] > 0 for q in record.values()
                ),
                "visited",
            )
            row.update(
                visited=sum(q["visited_words"] for q in record.values()),
                text_words=sum(q["words"] for q in record.values()),
                excluded_objects=[] if arch == "arm64" else sorted(p.LIMITED),
            )
            observations[arch] = row
            print(
                vendor,
                arch,
                row["total"],
                row["instruction_steps"],
                row["visited"],
                row["text_words"],
                flush=True,
            )
        results[vendor] = observations
    first, second = results.values()
    guard(first == second, "arm_host_difference")
    return dict(
        **SAFE,
        status="host-verified",
        scope="interpreted-integer-subset",
        targets=first,
        source_manifest_sha256=r.digest((p.arm.REPORT / "build.json").read_bytes()),
        x64_dll_sha256=r.parse_json((p.host.REPORT / "summary.json").read_bytes())["dll_sha256"],
        checked_hosts=list(results),
        differences=0,
        distinct_interfaces=len(first["arm64"]["calls"]),
        cases_per_host=sum(item["total"] for item in first.values()),
        steps_per_host=sum(item["instruction_steps"] for item in first.values()),
    )


def verify_local():
    data = r.parse_json((OUT / "summary.json").read_bytes())
    guard(
        data["status"] == "host-verified"
        and all(data[k] == v for k, v in SAFE.items())
        and data["source_manifest_sha256"] == r.digest((p.arm.REPORT / "build.json").read_bytes())
        and data["x64_dll_sha256"]
        == r.parse_json((p.host.REPORT / "summary.json").read_bytes())["dll_sha256"]
        and data["differences"] == 0
        and data["checked_hosts"] == list(p.host.VENDORS),
        "arm_report",
    )
    for arch, board in zip(p.arm.PROFILE, p.verified(), strict=True):
        row = data["targets"][arch]
        guard(
            set(row["calls"]) == set(board.by_name)
            and set(row["objects"]) == set(board.images)
            and row["total"]
            == sum(row["calls"].values())
            == sum(q["calls"] for q in row["objects"].values())
            and min(row["calls"].values()) > 0
            and row["visited"] <= row["text_words"]
            and row["excluded_objects"] == ([] if arch == "arm64" else sorted(p.LIMITED)),
            "arm_coverage",
        )
        for key, image in board.images.items():
            actual = row["objects"][key]
            guard(
                image.digest == actual["sha256"]
                and len(image.words) == actual["words"]
                and len(image.local) == actual["local_branches"],
                "arm_object",
            )
    guard(
        sum(v["total"] for v in data["targets"].values()) == data["cases_per_host"]
        and sum(v["instruction_steps"] for v in data["targets"].values()) == data["steps_per_host"],
        "arm_count",
    )
    return data


def render(d):
    lines = [
        "# ARM 目标文件的指令级离线回放",
        "",
        f'直接读取本工程已核验的 Mach-O 可重定位对象中的 ARM 整数指令。共覆盖 {d["distinct_interfaces"]} 个不同 C 入口。'
        f'分别与 MSVC 和 Clang 的 x64 结果比较，每套 {d["cases_per_host"]:,} 次调用，解释 {d["steps_per_host"]:,} 个指令步骤，'
        "返回值及约定输出没有差异。这里的步骤数没有时间或性能含义。",
        "",
        "| 目标 | 对象数 | 入口数 | 调用数 | 执行路径覆盖的指令位置 | 所选对象的全部指令位置 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for key, z in d["targets"].items():
        lines.append(
            f'| {key} | {len(z["objects"])} | {len(z["calls"])} | {z["total"]} | {z["visited"]} | {z["text_words"]} |'
        )
    lines += [
        "",
        "覆盖内存许可交集、窗口缩小与低区保留、GOP 参数与可见帧计数、十核拓扑和环形日志、固定 PD 与 PPS 计算。"
        "普通 ARM64 另核动态主区边界与只读 UFS 计划。两个 ARM64e 目标中涉及认证调用帧的动态边界、UFS 对象未解释。"
        "保留全部原始机器码，没有跳过指令后继续执行。",
        "",
        "此处仅验证主机模型能否复现所选程序的整数行为。没有执行物理设备、内核、指针认证、MMU、异常、中断、设备指令或启动服务。"
        "无法据此确认 XNU 可启动、实际内存量、帧率、磁盘或充电。",
        "",
        "[逐项调用与对象指纹](summary.json) · [方法及范围](../../docs/arm-replay.md) · [整板 x64 联调](../host-board/matrix.md)",
        "",
    ]
    return "\n".join(lines)


def main():
    r.publish(OUT, "summary", dict(**SAFE, status="incomplete"), "# 指令级验证未完成\n")
    result = summarize()
    r.publish(OUT, "summary", result, render(result))
    verify_local()


if __name__ == "__main__":
    main()
