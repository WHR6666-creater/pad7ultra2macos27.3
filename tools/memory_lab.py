"""Interactive, loss-only explanation of the four existing Bank0 descriptors."""

import hashlib, base64, os, tempfile, json
from pathlib import Path

if __package__:
    from . import bank_budget as b
else:
    import bank_budget as b

ROOT, OUT = b.ROOT, b.OUT
PAGE = Path(__file__).with_name("memory_lab.html")
SCRIPT = PAGE.with_suffix(".js")
SAFE = dict(
    kind="static-geometry",
    device_verified=False,
    bank2_counted_bytes=0,
    handoff_candidate_bytes=None,
    xnu_owned_bytes=None,
    runtime_free_bytes=None,
    device_access=False,
    bootable=False,
    authorized_increment_bytes=0,
)


def data():
    values = b.analyze()
    _, policy, low, core, _ = b.basis()
    sizes = [z - a for a, z in low]
    result = {}
    for key, entry in values["page_results"].items():
        page = int(key)
        base = entry["cases"]["base"]
        upper = base["after_loader_shape"]["bytes"]
        hi = b.m.total(b.m.align(core, page))
        b.need(upper == hi + sum(sizes), "E_CAPACITY")
        rows = []
        for mask in range(16):
            selected = [row for i, row in enumerate(low) if mask >> i & 1]
            view = b.study(selected, core, page, policy["banks"])
            for slots in range(1, 5):
                keep = view["slot_sensitivity"][str(slots)]["retained_bytes"]
                # Independent rank check. Only reduce the known synthetic ceiling.
                ordered = sorted((i for i in range(4) if mask >> i & 1), key=lambda i: -sizes[i])
                chosen = ordered[:slots]
                b.need(
                    keep == sum(sizes[i] for i in chosen) and hi <= hi + keep <= upper, "E_RANKING"
                )
                rows.append([hi + keep, sum(1 << i for i in chosen)])
        result[key] = dict(primary=hi, upper=upper, rows=rows)
    return dict(pages=result, parts=sizes, goal=10 * b.G)


def html():
    payload = json.dumps(data(), sort_keys=True, separators=(",", ":"))
    js = SCRIPT.read_text("utf8").replace("@@INPUT@@", payload)
    b.need("</script" not in js.lower(), "E_SCRIPT")
    sha = base64.b64encode(hashlib.sha256(js.encode("utf8")).digest()).decode("ascii")
    value = PAGE.read_text("utf8").replace("@@DIGEST@@", sha).replace("@@CODE@@", js)
    b.need(
        "@@" not in value
        and "https:" not in value
        and "http:" not in value
        and "connect-src 'none'" in value
        and "src=" not in value,
        "E_RESOURCES",
    )
    return value.encode("utf8")


def generate():
    b.rec.publish(OUT, "lab", dict(**SAFE, status="incomplete"), "# 内存演示待生成\n")
    content = html()
    with tempfile.NamedTemporaryFile(dir=OUT, delete=False) as temp:
        temp.write(content)
    os.replace(temp.name, OUT / "index.html")
    result = dict(
        **SAFE, status="host-verified", combinations=128, html_sha256=b.rec.digest(content)
    )
    b.rec.publish(
        OUT,
        "lab",
        result,
        "# Bank0 的四段低地址内存\n\n"
        "[打开离线交互页](index.html) · [来源及反例](sources.md)\n\n"
        "两档页长、16 种低区组合和 4 种表容量共 128 组。初始值采用 16 KiB 和完整四段。"
        "只比较已包含在静态上限内的部分，不能给未知范围增加权限。设备上的可用量仍未知。\n",
    )
    return result


if __name__ == "__main__":
    print(generate())
