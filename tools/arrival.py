"""Offline product checklist. Only manual, redacted observations; no device discovery."""

from pathlib import Path
import argparse, base64, hashlib, json, re, stat

if __package__:
    from . import os_records as r, handoff_record_inputs as hi
else:
    import os_records as r, handoff_record_inputs as hi

ROOT = hi.mu.ROOT
OUT = ROOT / "reports/arrival"
FIX = ROOT / "fixtures/arrival"
PAGE = ROOT / "tools/arrival_page.html"
SCRIPT = ROOT / "tools/arrival_page.js"
NAME = "Xiaomi Pad 7 Ultra"
MODEL = "HW-200500C02"
SCHEMA = "jinghu-arrival-v1"
PATTERN = r"(?:OS)?[1-9][0-9]?\.[0-9]{1,2}\.[0-9]{1,4}\.[0-9]{1,3}\.[A-Z]{7}"
CHOICES = {
    "product": (NAME, "other"),
    "physical_ram_gb": (8, 12, 16, 24, "other"),
    "storage_gb": (128, 256, 512, 1024, "other"),
    "expansion": ("off", "on"),
    "adapter": (MODEL, "xiaomi-original-120w", "both", "other"),
    "cable": ("usb-c-to-c", "usb-a-to-c", "other"),
    "keyboard_cover": ("present", "absent"),
}
WANTED = dict(product=NAME, physical_ram_gb=12, storage_gb=512)
SAFE = dict(
    device_verified=False,
    device_accessed=False,
    bootable=False,
    permission_granted=False,
    kernel_managed_bytes=None,
    runtime_free_bytes=None,
    charging_protocol=None,
    measured_watts=None,
    power_limit_w=None,
    day_average_w=None,
    metal_verified=False,
    bank2_increment_bytes=0,
)


def need(cond, code):
    if not cond:
        raise ValueError(code)


def blank():
    return dict(schema=SCHEMA, kind="manual", hyperos_build=None, **dict.fromkeys(CHOICES))


def evaluate(doc):
    """Do not echo private fields or promote an observed retail name to a board identity."""
    need(type(doc) is dict and set(doc) == set(blank()), "E_FIELDS")
    need(doc["schema"] == SCHEMA and doc["kind"] in ("manual", "synthetic"), "E_SCHEMA")
    for key, allowed in CHOICES.items():
        x = doc[key]
        need(x is None or any(type(x) == type(v) and x == v for v in allowed), "E_CHOICE")
    v = doc["hyperos_build"]
    need(v is None or (type(v) is str and re.fullmatch(PATTERN, v, re.ASCII)), "E_SYSTEM_FORMAT")
    # Keep the legacy generated checklist unchanged. Manual CLI records accept
    # both exact pairs and never treat memory expansion as physical memory.
    selected = WANTED
    if doc["physical_ram_gb"] == 16 or (doc["physical_ram_gb"] is None and doc["storage_gb"] == 1024):
        selected = dict(WANTED, physical_ram_gb=16, storage_gb=1024)
    wrong = [k for k, want in selected.items() if doc[k] is not None and doc[k] != want]
    absent = [k for k in [*WANTED, "hyperos_build"] if doc[k] is None]
    state = "different-product" if wrong else "incomplete" if absent else "matching-labels"
    return dict(
        **SAFE,
        scope="retail-labels-only",
        kind=doc["kind"],
        status=state,
        mismatch=wrong,
        missing=absent,
        observed_build_format=v is not None,
        expansion_counted=False,
        needs_board_evidence=True,
        accessory_labels_present=[
            k for k in ("adapter", "cable", "keyboard_cover") if doc[k] is not None
        ],
    )


def read_manual(path):
    """Only a fixed filename in a local ordinary directory. Max 4 KiB. No inputs persisted."""
    try:
        p = Path(path)
        need(p.name == "arrival.json", "E_FILE")
        p = hi._local_root(p.parent) / "arrival.json"
        info = p.lstat()
        need(
            stat.S_ISREG(info.st_mode)
            and info.st_size <= 4096
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            "E_FILE",
        )
        with p.open("rb") as f:
            raw = f.read(4097)
        need(0 < len(raw) <= 4096, "E_FILE")
        data = r.parse_json(raw)
        need(data.get("kind") == "manual", "E_FILE_ORIGIN")
        return evaluate(data)
    except (
        ValueError,
        KeyError,
        RecursionError,
        TypeError,
        AttributeError,
        OSError,
        OverflowError,
    ):
        return dict(**SAFE, status="invalid", reason="E_REDACTED_INPUT")


def facts():
    m = hi.m
    p = hi.mu.policy()
    check = {}
    for pg in m.PAGES:
        aligned = m.align(p["ceiling"], pg)
        banks = [m.total(m.intersect(aligned, [b])) for b in p["banks"]]
        n = sum(banks)
        need(banks[2] == 0 and 0 < n < 10 * (1 << 30), "E_STATIC_MEMORY")
        check[str(pg)] = dict(
            bank_bytes=banks,
            total_bytes=n,
            decimal_gb=f"{n/10**9:.6f}",
            binary_gib=f"{n/(1<<30):.8f}",
            static_shortfall_10_gib=10 * (1 << 30) - n,
            static_shortfall_11_gib=11 * (1 << 30) - n,
        )
    return check


def html():
    source = PAGE.read_text("utf8")
    js = SCRIPT.read_text("utf8").replace(
        "@@SPEC@@",
        json.dumps(
            dict(pattern=PATTERN, wanted=WANTED, allowed=CHOICES, schema=SCHEMA),
            ensure_ascii=True,
            separators=(",", ":"),
        ),
    )
    need("</script" not in js.lower(), "E_SCRIPT")
    integrity = base64.b64encode(hashlib.sha256(js.encode("utf8")).digest()).decode("ascii")
    static = facts()["16384"]
    values = {
        "CODE": js,
        "INTEGRITY": integrity,
        "DECIMAL": f"{static['total_bytes']/10**9:.3f}",
        "STATIC": f"{static['total_bytes']/(1<<30):.3f}",
        "SHORTFALL": f"{static['static_shortfall_10_gib']/(1<<20):.1f}",
    }
    for k, v in values.items():
        placeholder = "@@" + k + "@@"
        need(placeholder in source, "E_TEMPLATE")
        source = source.replace(placeholder, v)
    need("@@" not in source and "http://" not in source and "https://" not in source, "E_REMOTE")
    return source.encode("utf8")


def generate():
    template = r.parse_json(r.read_bytes(FIX / "arrival.json"))
    need(template == blank(), "E_TEMPLATE")
    control = r.parse_json(r.read_bytes(FIX / "synthetic.json"))
    smoke = evaluate(control)
    need(smoke["kind"] == "synthetic" and smoke["status"] == "matching-labels", "E_CONTROL")
    data = html()
    result = dict(**evaluate(template), static_memory_by_page=facts(), html_sha256=r.digest(data))
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / "index.tmp"
    tmp.write_bytes(data)
    tmp.replace(OUT / "index.html")
    r.publish(
        OUT,
        "summary",
        result,
        "# 小米 Pad 7 Ultra 到手核对\n\n[打开本地核对页](index.html) · [设备核对清单](../../docs/tomorrow.md)\n\n"
        "当前没有实机记录。页面只核对产品名、实体运行内存、标称存储和系统版本格式，"
        "所有字段默认空白，不访问设备、不联网、不保存输入。核对通过也不能用于启动。\n\n"
        "固定 5 V、2 A 只代表资料交集。没有确认协议、功耗墙或日常功耗。"
        "Bank0 已包含在[静态上限与单位换算](../memory/budget/sources.md)中，Bank2 额外计入 0 B。\n",
    )
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path)
    p.add_argument("--require-boot", action="store_true")
    a = p.parse_args()
    if a.input:
        result = read_manual(a.input)
        print(r.encode(result))
        if result["status"] != "matching-labels":
            return 2
    else:
        result = generate()
        print("Offline checklist ready.", result["status"])
    return 2 if a.require_boot or result["bootable"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
