"""Version-specific source audit and a pure metadata dry run. Does not construct GPU payloads."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import os

ROOT = Path(__file__).resolve().parents[1]
COMMON = "liang1228/UniXNU-xring-o1-common/42939304126d8d211d0a5f234c2f0ec7cd6487be"
METAL = "liang1228/NativeMaliMetal/a353fdb9656be66bffd669381cb12099e7bcc1c0"
FILES = {
    "feeds": ("liang1228/UniXNU-violin/a098e1f93b9424e20e7449a4d91c9d0248af3c5b/feeds.toml",
              "fe9ada41c80208b008dd9748af26dc5ad19331d7e018c041b0b757df75a5fd52"),
    "abi": (COMMON + "/drivers/XringMaliCsf/XringMaliCsfABI.h",
            "ec3e3dd5e5ff97cf523e11a7dd3eed47294738337ce4b75e647c04c321d0fe47"),
    "kernel": (COMMON + "/drivers/XringMaliCsf/XringMaliCsf.cpp",
               "3101d7fc69d220810ab94e1407956544d5caae2192b23664608e77fcd6df7b68"),
    "transport": (METAL + "/runner-ios/include/xring_mali_transport.hpp",
                  "80500148ef29ba7215cbc0c0b7e4a8a020e00eb4e391c440f8841fa612703139"),
    "backend": (METAL + "/runtime/include/nm_mali_xring_backend.hpp",
                "59a1f8773c7a5e943c678c9314d87f9648bec1160e803fd3be46161b8f4bf1b1")
}
# Independently recorded request and reply byte counts for the fixed ABI subset.
SHAPES = {
    1: (0, 184), 2: (16, 16), 3: (8, 0), 4: (8, 16), 5: (16, 0), 6: (40, 8),
    7: (16, 0), 8: (16, 24), 9: (8, 0), 10: (40, 16), 11: (16, 8), 12: (0, 32),
    13: (24, 16), 14: (48, 32), 15: (8, 0), 16: (32, 16), 17: (32, 16),
    18: (8, 8), 19: (16, 24), 20: (8, 0), 21: (0, 16), 22: (32, 0), 24: (16, 0)
}
DEMO = ROOT / "fixtures/mali/dry-run.json"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_locked():
    sources = {}
    for key, (path, digest) in FILES.items():
        data = (ROOT / "refs" / path).read_bytes()
        require(sha256(data).hexdigest() == digest, "unreviewed_file_" + key)
        if key == "feeds":
            import tomllib
            pins = tomllib.loads(data.decode("utf-8"))["source"]
            for item in (COMMON, METAL):
                repo, commit = item.rsplit("/", 1)
                require([r["commit"] for r in pins if r["git"] == "https://github.com/" +
                         repo + ".git"] == [commit], "feed_pin")
            continue
        sources[key] = re.sub(r"/\*.*?\*/|//[^\n]*", "", data.decode("utf-8"), flags=re.S)
    return sources


def audit(sources):
    header, kernel = sources["abi"], sources["kernel"]
    user, backend = sources["transport"], sources["backend"]
    require(re.search(r"#define\s+XRING_MALI_ABI_VERSION\s+2U\b", header) and
            "devInfo_.abi_version               = XRING_MALI_ABI_VERSION" in kernel and
            "info_.abi_version != XRING_MALI_ABI_VERSION" in user and
            "info_sz != sizeof(info_)" in user, "version")
    wc = re.search(r"\bkHostWcPageBytes\s*=\s*(\d+)ULL", user)
    require(wc and int(wc[1]) == 1 << 14 and "req.align_log2 = 14u" in user,
            "wc_alignment")
    sizes = {key: int(val) for key, val in re.findall(
        r"STATIC_ASSERT\(sizeof\((XringMaliAbi\w+)\) == (\d+)", header)}
    require(len(sizes) == 33, "assertion_count")
    names = {key: int(val) for key, val in re.findall(
        r"XRING_MALI_METHOD_(\w+)\s*=\s*(\d+)U", header)}
    require(names.pop("MAX") == 24 and len(names) == 24 and
            set(names.values()) == set(range(1, 25)), "selector_set")
    used = set(re.findall(r"\bXRING_MALI_METHOD_(\w+)\b", user))
    require(used <= names.keys(), "unrecognized_symbol")
    table = re.findall(r"\{\s*&dispatchAction,\s*0,\s*(0|sizeof\(\w+\)),\s*0,\s*"
                       r"(0|sizeof\(\w+\))\s*\}", kernel)
    require(len(table) == 22, "dispatch_count")
    entries = []
    for method, selector in sorted(names.items(), key=lambda item: item[1]):
        if selector <= 22:
            row = table[selector - 1]
            match = re.search(r"case XRING_MALI_METHOD_" + method + r":(.*?)break;", kernel, re.S)
            require(match, "case_" + method)
            types = [token[7:-1] if token != "0" else None for token in row]
            expected = tuple(sizes[t] if t else 0 for t in types)
            require(expected == SHAPES[selector], "wire_layout_" + method)
            for label, token in zip(("inSize", "outSize"), row):
                if token != "0":
                    require(label + " == " + token in match[1], "case_layout_" + method)
            if method in used:
                for t in types:
                    require(t is None or t in user, "user_type_" + method)
        else:
            require("selector == XRING_MALI_METHOD_" + method in kernel, "scanout_method")
            expected = ("16 + 8 * alias_count", 0) if selector == 23 else SHAPES[selector]
        entries.append({"selector": selector, "name": method, "input": expected[0],
                        "output": expected[1], "transport_references": method in used})
    require("size <= sizeof(XringMaliAbiScanoutWriteBegin)" in kernel and
            "begin->alias_count != listSize / sizeof(uint64_t)" in kernel and
            "size != sizeof(XringMaliAbiScanoutWriteEnd)" in kernel and
            "selector > XRING_MALI_METHOD_BO_CPU_SYNC" in kernel, "scanout_shape")
    extensions = {k: int(v) for k, v in re.findall(
        r"(kXringMaliMethodSync\w+)\s*=\s*(\d+)u", user)}
    require(set(extensions.values()) == {25, 26} and
            all("conn_, " + k + "," in user for k in extensions) and
            all("transport_." + f + "(" in backend for f in
                ("sync_written_aliases", "sync_dirty_aliases", "scanout_write_begin", "scanout_write_end")),
            "extension_references")
    require("transport_.create_group(2u)" in backend and
            "transport_.submit_and_wait(1u" in backend, "dual_queue_contract")
    return {"status": "host-verified", "abi_version": 2, "selectors": entries,
            "fixed_struct_size_assertions": len(sizes),
            "transport_selectors": sorted(names[name] for name in used),
            "unsupported_extensions": extensions, "device_verified": False,
            "full_compatibility": "blocked", "host_wc_page_bytes": int(wc[1]),
            "empty_scanout_alias_list": "rejected_by_kernel",
            "blocked": ["missing_kernel_extensions_25_26", "no_O80_runtime_evidence",
                        "no_26C62_Metal_IOKit_ABI_proof"],
            "sources": [{"file": path, "sha256": h} for path, h in FILES.values()]}


def dry_run(obj):
    """Check one two-subqueue render transaction using only lengths and semantic tags."""
    require(isinstance(obj, dict) and obj.get("kind") == "synthetic" and
            obj.get("board") == "O80" and obj.get("build") == "26C62", "identity")
    rows = obj.get("messages")
    order = [1, 14, 19, 23, 16, 16, 24, 20, 15]
    require(isinstance(rows, list) and len(rows) == len(order), "incomplete_transaction")
    for i, (row, expected) in enumerate(zip(rows, order)):
        require(isinstance(row, dict) and all(type(v) is int and 0 <= v < 2**64
                                             for v in row.values()), "metadata_types")
        key = row.get("selector")
        require(key in SHAPES or key == 23, "unsupported_selector")
        require(key == expected, "order")
        shape = SHAPES.get(key)
        if key == 1:
            require(row.get("abi") == 2 and 2 <= row.get("max_subqueues", 0) <= 4, "abi_or_queues")
        elif key == 14:
            require(row.get("subqueues") == 2, "dual_queue")
        elif key == 23:
            n = row.get("alias_count", 0)
            require(0 < n < 2**32 and row.get("command") and row.get("reserved") == 0,
                    "scanout_begin")
            shape = (16 + 8 * n, 0)
        elif key == 16:
            require(row.get("subqueue") == i - 4 and row.get("flags") == 1, "submit")
        elif key == 24:
            require(row.get("command") == rows[3]["command"] and row.get("gpu_status") == 4
                    and row.get("reserved") == 0, "scanout_end")
        require((row.get("input"), row.get("output")) == shape, "message_size")
    return {"status": "evaluated", "kind": "synthetic", "selectors": order, "messages": len(order),
            "hardware_transactions": 0, "device_verified": False, "metal_available": None}


def main():
    out = ROOT / "reports/mali"
    out.mkdir(parents=True, exist_ok=True)
    path = out / "abi.json"
    path.write_text('{"status":"blocked","reason":"check_incomplete"}\n', encoding="utf-8")
    result = audit(read_locked())
    result["synthetic"] = dry_run(json.loads(DEMO.read_text(encoding="utf-8")))
    if os.name == "nt":
        subprocess.run(["cmd.exe", "/d", "/c", "tools\\mali_check.cmd"], cwd=ROOT,
                       timeout=60, check=True)
        result["syntax_only"] = "MSVC C11 /W4 /WX /Zs, original common ABI header"
    else:
        subprocess.run(["cc", "-std=c11", "-fsyntax-only", "tests/native/mali_layout.c"],
                       cwd=ROOT, timeout=60, check=True)
        result["syntax_only"] = "cc C11 -fsyntax-only, original common ABI header"
    path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(result["status"], "ABI", result["abi_version"], result["transport_selectors"],
          "unsupported", result["unsupported_extensions"])


if __name__ == "__main__":
    main()
