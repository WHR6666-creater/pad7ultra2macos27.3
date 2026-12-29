"""Build in a separate, empty directory and byte-compare against verified ARM output."""

from pathlib import Path
import tempfile

if __package__:
    from . import xnu_objects as x, uefi_objects as u
else:
    import xnu_objects as x, uefi_objects as u
a, host, r = x.a, x.host, x.r
need = a.need
OUT = x.ROOT / "reports/arm-board"
SCOPE = dict(device_verified=False, bootable=False, executed_arm=False, linked_kernel=False)


def compare(actual, reference, temporary, original, extra):
    # The names differ only in the recorded archive output folder.
    need(dict(actual, archive=reference["archive"]) == reference, "different_manifest")
    files = sorted([*actual["objects"], Path(actual["archive"]).name, *extra])
    need(len(files) == len(set(files)), "duplicate_item")
    result = {}
    for name in files:
        expect = (original / name).read_bytes()
        observed = (temporary / name).read_bytes()
        need(expect == observed and observed, "different_binary")
        result[name] = r.digest(observed)
    return result


def repeat():
    src, pins, board = x.inputs()
    baseline = x.verify_local()
    coff = u.verify_local()
    system, headers, _ = a.setup()
    drivers = sorted((a.ROOT / "drivers").rglob("*.c"))
    result = []
    with tempfile.TemporaryDirectory(prefix="independent-", dir=a.ROOT / "build") as root:
        lb = Path(root) / "board"
        lx = Path(root) / "units"
        lb.mkdir()
        lx.mkdir()
        for row, units in zip(board["targets"], baseline["targets"], strict=True):
            arch = row["arch"]
            rebuilt = a.build_arch(arch, drivers, system, headers, destination=lb)
            entry = compare(
                rebuilt,
                row,
                lb / arch,
                a.BUILD / arch,
                ["layout-test.o", "board-consumer.o", "power-consumer.o"],
            )
            apple = x.build_for(row, src, pins, destination=lx)
            asm = compare(apple, units, lx / arch, x.BUILD / arch, ["strncmp-public.o"])
            result.append(dict(target=row["target"], board=entry, public_xnu=asm))
    return dict(
        **SCOPE,
        status="host-verified",
        comparison="raw-bytes",
        targets=result,
        primary_libraries=2 * len(result),
        same_files=sum(len(k["board"]) + len(k["public_xnu"]) for k in result),
        excluded_from_raw_comparison="COFF code rechecked during uefi_objects, except 4-byte timestamp",
        coff_timestamp_normalized=coff["reproducible_except_coff_timestamp"],
        compiler_sha256=board["compiler"]["file_sha256"],
        differences=0,
    )


def verify_local():
    report = r.parse_json(r.read_bytes(OUT / "repeat.json"))
    need(
        report["status"] == "host-verified"
        and report["comparison"] == "raw-bytes"
        and report["differences"] == 0
        and all(report[k] == v for k, v in SCOPE.items()),
        "repeat_status",
    )
    rows = report["targets"]
    need(
        [row["target"] for row in rows] == [a.TRIPLES[k] for k in a.PROFILE]
        and report["primary_libraries"] == len(rows) * 2,
        "repeat_targets",
    )
    n = 0
    for arch, row in zip(a.PROFILE, rows):
        for base, key in ((a.BUILD, "board"), (x.BUILD, "public_xnu")):
            for name, digest in row[key].items():
                need(Path(name).name == name and name.endswith((".a", ".o")), "repeat_file")
                need(r.digest((base / arch / name).read_bytes()) == digest, "repeat_drift")
                n += 1
    need(n == report["same_files"], "repeat_count")
    return report


def main():
    r.publish(OUT, "repeat", dict(**SCOPE, status="incomplete"), "# 二次编译尚未通过\n")
    result = repeat()
    lines = [
        "# 独立目录重编译",
        "",
        f"使用相同输入与经过验证的便携编译器，在新的空目录重新生成三组目标。"
        f'{result["same_files"]} 个文件逐字节一致，其中静态库 {result["primary_libraries"]} 个。'
        "含板级对象、公开 XNU 子集和独立 ABI、C++ 及公开模式探针。未运行目标机器码。",
        "",
        "| 目标 | 板级及探针文件 | XNU 子集及对照文件 |",
        "|---|---:|---:|",
    ]
    for record in result["targets"]:
        lines.append(
            f'| {record["target"]} | {len(record["board"])} | {len(record["public_xnu"])} |'
        )
    lines += [
        "",
        "此结论限于同一台 Windows 主机、同版编译器、不同输出目录。未验证跨主机一致性。"
        f'另有 {result["coff_timestamp_normalized"]} 个 [UEFI 对照对象](../uefi-units/summary.md) '
        "在独立构建时仅忽略 COFF 的 4 字节时间戳核对，未计入上述字节相同的总数。",
        "",
        "[逐文件 SHA-256](repeat.json) · [板级构建](build.md) · [XNU 子集](../xnu-units/summary.md)",
        "",
    ]
    r.publish(OUT, "repeat", result, "\n".join(lines))
    verify_local()
    print(result["same_files"], "files matched across two clean output locations")


if __name__ == "__main__":
    main()
