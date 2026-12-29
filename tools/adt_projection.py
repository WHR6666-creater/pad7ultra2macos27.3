"""Project an in-memory synthetic Apple flattened tree to six detached boot fields only.

There is no input-file, device, decryption or arbitrary output path. Opaque values
are skipped in place. Never publish full trees, unrelated data, paths or names.
"""
from __future__ import annotations

import argparse
from itertools import permutations
import re
import struct

if __package__:
    from . import boot_session as bs, boot_session_demo as samples
else:
    import boot_session as bs
    import boot_session_demo as samples

bv, m, need, records = bs.bv, bs.m, bs.check, bs.r
OUT = bs.mu.ROOT/"reports/adt-projection"
TARGETS = (b"darwinboot-memory-size", b"darwinboot-memory-floor", b"darwinboot-memory-excluded",
           b"darwinboot-memory-outside", b"dram-base", b"dram-size")
TABLES = TARGETS[2:4]
PROP = struct.Struct("<32sI")
NODE = struct.Struct("<II")
MAX_TREE = 2*bv.M
MAX_DEPTH, MAX_NODES, MAX_PROPERTIES, PER_NODE = 64, 4096, 32768, 1024
SAFE = dict(**bs.FAIL, synthetic_only=True, device_access=False, unrelated_values_exported=0,
            full_trees_saved=0)


def token(value):
    # A restricted printable subset. Separators, whitespace and "."/".." are not path components.
    need(value not in (b".", b"..") and re.fullmatch(rb"[A-Za-z0-9_.,@+?#$%-]+", value),
         "E_ADT_NAME")
    return value


def key_name(raw):
    key, sep, tail = raw.partition(b"\0")
    need(sep and not any(tail), "E_ADT_KEY")
    key = token(key)
    normalized = key.lower().replace(b"_", b"-")
    if normalized in (*TARGETS, b"name") or normalized.startswith(b"darwinboot-memory-"):
        need(key in (*TARGETS, b"name"), "E_ADT_KEY_ALIAS")
    return key


def selected_size(key, size):
    if key in TABLES:
        need(16 <= size <= 16*bv.SLOTS and size % 16 == 0, "E_ADT_SLOTS")
    else:
        need(size == 8, "E_ADT_SCALAR")


def validate_fields(values):
    config, floor, excluded, outside, base, capacity = values
    size, minimum, lo, length = (struct.unpack("<Q", v)[0] for v in (config, floor, base, capacity))
    need(bv.window_size(size), "E_ADT_CONFIG")
    need(length and lo <= m.MAX-length and minimum < lo+length and
         lo % 4096 == length % 4096 == minimum % 4096 == 0, "E_ADT_DRAM")
    # Loader exclusions may be 4 KiB even when XNU consumes 16 KiB pages.
    # Full window bounds, retained ranges and EFI provenance belong to boot_session.
    holes = bv.rows(excluded, 0, m.MAX, 4096)
    upper_and_lower = bv.rows(outside, 0, m.MAX, 4096, outside=True)
    need(not m.intersect(holes, upper_and_lower), "E_ADT_TABLE_CONFLICT")


def property_bytes(key, value):
    return PROP.pack(key, len(value))+value+bytes((-len(value)) % 4)


def project(data, *, tree_length):
    """Validate a bounded byte string, returning only a canonical boot_view projection."""
    need(type(data) is bytes and type(tree_length) is int and
         0 < tree_length == len(data) <= MAX_TREE and tree_length % 4 == 0, "E_ADT_LENGTH")
    need(TARGETS == bv.FIELDS and NODE.size == 8 and PROP.size == 36, "E_ADT_SCHEMA")
    # Each frame holds the number of pending siblings and their visited names only.
    stack = [[1, set()]]
    offset = 0
    nodes = 1
    properties = 0
    selected = None
    while stack:
        remaining, siblings = stack[-1]
        if remaining == 0:
            stack.pop()
            continue
        stack[-1][0] -= 1
        depth = len(stack)-1
        need(depth <= MAX_DEPTH and offset % 4 == 0 and tree_length-offset >= NODE.size, "E_ADT_NODE")
        count, children = NODE.unpack_from(data, offset)
        offset += NODE.size
        properties += count
        nodes += children
        need(1 <= count <= PER_NODE and properties <= MAX_PROPERTIES and
             count <= (tree_length-offset)//PROP.size, "E_ADT_PROPERTIES")
        need(nodes <= MAX_NODES and (not children or depth < MAX_DEPTH), "E_ADT_CHILDREN")
        keys, slots = set(), {}
        name = None
        for _ in range(count):
            need(offset % 4 == 0 and tree_length-offset >= PROP.size, "E_ADT_PROPERTY")
            raw, length = PROP.unpack_from(data, offset)
            key = key_name(raw)
            folded = key.lower()
            need(folded not in keys, "E_ADT_DUPLICATE_PROPERTY")
            keys.add(folded)
            offset += PROP.size
            # XNU uses a raw uint32_t here. Never silently mask a high-bit flag.
            need(length < (1 << 31), "E_ADT_FLAGS")
            pad = (-length) % 4
            need(length+pad <= tree_length-offset, "E_ADT_VALUE_LENGTH")
            end = offset+length
            if key == b"name":
                need(2 <= length <= 64 and data[end-1] == 0, "E_ADT_NODE_NAME")
                name = token(data[offset:end-1])
            elif key in TARGETS:
                selected_size(key, length)
                slots[key] = (offset, end)
            # A zero-length unrelated property is allowed. Its padding still must be canonical.
            need(not any(data[end:end+pad]), "E_ADT_PADDING")
            offset = end+pad
        need(name is not None and name.lower() not in siblings, "E_ADT_DUPLICATE_PATH")
        siblings.add(name.lower())
        if depth == 0:
            need(name == b"device-tree", "E_ADT_ROOT")
        is_chosen = depth == 1 and name == b"chosen"
        if name.lower().split(b"@", 1)[0] == b"chosen":
            need(is_chosen, "E_ADT_CHOSEN_ALIAS")
        if is_chosen:
            need(selected is None and set(slots) == set(TARGETS), "E_ADT_CHOSEN_FIELDS")
            selected = slots
        else:
            need(not slots, "E_ADT_PROPERTY_PATH")
        if children:
            need(children <= (tree_length-offset)//NODE.size, "E_ADT_CHILDREN")
            stack.append([children, set()])
    need(offset == tree_length, "E_ADT_TRAILING")
    need(selected is not None, "E_ADT_MISSING_CHOSEN")
    # The loader's independent 4-byte-stride scan must have exactly one candidate.
    # This tests only name positions, not the loader's pre-fill zero-table condition.
    marker = TABLES[1].ljust(32, b"\0")
    header = selected[TABLES[1]][0]-PROP.size
    pos = data.find(marker)
    while pos != -1:
        if pos % 4 == 0 and pos+PROP.size <= tree_length:
            need(pos == header, "E_ADT_OUTSIDE_AMBIGUOUS")
        pos = data.find(marker, pos+1)
    values = tuple(data[a:b] for a, b in (selected[k] for k in TARGETS))
    validate_fields(values)
    root = NODE.pack(1, 1)+property_bytes(b"name", b"device-tree\0")
    chosen = NODE.pack(1+len(TARGETS), 0)+property_bytes(b"name", b"chosen\0")
    view = root+chosen+b"".join(property_bytes(k, v) for k, v in zip(TARGETS, values))
    need(len(view) <= 4096, "E_ADT_OUTPUT")
    bv.parse_projection(view, with_dram=True)
    return view


def field_bytes(view):
    size, floor, excluded, outside, base, capacity = bv.parse_projection(view, with_dram=True)
    return tuple(struct.pack("<Q", x) if type(x) is int else x
                 for x in (size, floor, excluded, outside, base, capacity))


def entry(properties, children=()):
    """Internal construction helper for synthetic samples only."""
    return (NODE.pack(len(properties), len(children))+
            b"".join(property_bytes(k, v) for k, v in properties)+b"".join(children))


def expanded(view, placement=0, *, length=None, order=None):
    """In-memory examples with unrelated siblings, grandchildren and opaque attributes."""
    values = field_bytes(view)
    indexes = tuple(range(6)) if order is None else order
    selected = [(TARGETS[i], values[i]) for i in indexes]
    chosen_props = [(b"unrelated", b"host-only-sample"), *selected, (b"empty-flag", b"")]
    chosen_props.insert((placement*3) % (len(chosen_props)+1), (b"name", b"chosen\0"))
    memory = entry([(b"name", b"memory-map\0"), (b"unused", b"\x00\x80\x00")])
    target = entry(chosen_props, [memory])
    children = [entry([(b"#address-cells", bytes(4)), (b"name", b"arm-io\0")],
                      [entry([(b"name", b"display@0\0"), (b"test", b"abc")])]),
                entry([(b"name", b"cpus\0")], [entry([(b"name", b"cpu@0\0")])])]
    children.insert(placement % 3, target)

    def pack(filler):
        props = [(b"model", b"synthetic\0"), (b"name", b"device-tree\0"), (b"opaque", filler)]
        return entry(props if placement % 2 else props[::-1], children)
    empty = pack(b"")
    if length is None:
        return empty
    need(type(length) is int and len(empty) <= length <= MAX_TREE and length % 4 == 0, "E_ADT_SAMPLE")
    return pack(bytes(length-len(empty)))


def exercise(reader=None):
    """Recheck the exact original detached digest after projection. No envelope is re-signed."""
    cases = {}
    comparisons = 0
    first = None
    for name, params in samples.variants():
        packet = samples.bundle(**params)
        raw, blobs, anchor, side, files, expected = packet
        reference = bs.evaluate(*packet, kind="synthetic")
        need(reference["status"] == "synthetic-only", "E_ADT_REFERENCE")
        original = files[bs.NAMES[1]]
        if first is None:
            first = original
        declared = records.parse_json(side)["layout"]["tree_length"]
        need(declared == struct.unpack_from("<I", files[bs.NAMES[0]], 104)[0], "E_ADT_ARG_LENGTH")
        values = field_bytes(original)
        for placement in range(3):
            order = (tuple(range(6)), tuple(reversed(range(6))), (1, 5, 3, 0, 2, 4))[placement]
            tree = expanded(original, placement, length=declared, order=order)
            view = project(tree, tree_length=declared)
            need(view == original and project(view, tree_length=len(view)) == view, "E_ADT_ROUNDTRIP")
            if reader:
                reader(tree, values)
            replaced = {**files, bs.NAMES[1]: view}
            actual = bs.evaluate(raw, blobs, anchor, side, replaced, expected, kind="synthetic")
            need(actual == reference, "E_ADT_HANDOFF")
            comparisons += 1
        cases[name] = dict(synthetic_tree_bytes=declared, projection_bytes=len(original),
                           positions=3, original_digest_matched=True)
    need(first is not None, "E_ADT_NO_CASES")
    orders = 0
    expected = field_bytes(first)
    for order in permutations(range(6)):
        tree = expanded(first, orders%3, order=order)
        need(project(tree, tree_length=len(tree)) == first, "E_ADT_ORDER")
        if reader:
            reader(tree, expected)
        orders += 1
    return dict(**SAFE, status="synthetic-only", cases=cases, bound_replays=comparisons,
                field_orders=orders, valid_comparisons=orders+comparisons)


def truncations():
    packet = samples.bundle()
    original = packet[4][bs.NAMES[1]]
    sample = expanded(original, 1)
    denied = 0
    # Only the project's Python checker sees incomplete data.
    for length in range(len(sample)):
        try:
            project(sample[:length], tree_length=length)
        except ValueError:
            denied += 1
    need(denied == len(sample), "E_ADT_TRUNCATED_ACCEPTED")
    return denied


def render(data):
    lines = ["# Apple 扁平设备树的六字段投影", ""]
    if data["status"] != "synthetic-only":
        return "\n".join([*lines, "本轮未完成，没有有效结论。", ""])
    if "xnu_revision" in data:
        lines += ["仅在 Windows x64 上使用锁定 XNU 源码中的只读查找函数，"
                  "逐项核对已经过主机投影器验证的合法合成树。未运行引导程序、完整内核或任何设备代码。", "",
                  f"合成树 {data['valid_comparisons']} 份，属性值和长度比较 {data['verified_values']:,} 次，"
                  f"分歧 {data['differences']} 次。复用主机回放样本，不重复计入。", ""]
    else:
        lines += [f"六个属性的 {data['field_orders']} 种顺序均产生同一规范投影。"
                  f"另有 {data['bound_replays']} 次完整会话重放，沿用原有独立文件摘要。"
                  f"Python 单独拒绝 {data['short_inputs']:,} 个缺尾前缀。", ""]
    lines += ["| 启动样例 | 合成树字节 | 投影字节 | 节点位置数 | 原始摘要 |",
              "| --- | ---: | ---: | ---: | --- |"]
    for key, item in sorted(data["cases"].items(), key=lambda row: (int(row[0].split('-')[0]), row[0])):
        lines.append(f"| {key} | {item['synthetic_tree_bytes']:,} | {item['projection_bytes']} | "
                     f"{item['positions']} | 一致 |")
    lines += ["", "完整树仅在主机内存中生成。报告没有无关节点、属性内容、地址或原始树。"
              "未采集实机数据，不增加内存授权。", "", "[字段与边界说明](../../docs/adt-projection.md)", ""]
    return "\n".join(lines)


def publish(name, make):
    pending = dict(**SAFE, status="blocked")
    records.publish(OUT, name, pending, render(pending))
    try:
        result = make()
    except (ValueError, OverflowError, RecursionError, OSError, struct.error):
        print(name, "blocked")
        return 2
    records.publish(OUT, name, result, render(result))
    print(name, result["valid_comparisons"], result["bound_replays"], result["status"])
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", required=True)
    parser.parse_args(argv)
    return publish("demo", lambda: dict(**exercise(), short_inputs=truncations()))


if __name__ == "__main__":
    raise SystemExit(main())
