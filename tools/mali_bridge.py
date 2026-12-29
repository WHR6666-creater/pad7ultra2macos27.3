"""Synthetic G925 metadata replay. No private payloads, pointers, device calls or executable streams."""
from __future__ import annotations

import argparse
from hashlib import sha1, sha256
from pathlib import Path
import re
from types import SimpleNamespace

if __package__:
    from . import mali_abi
    from .os_records import parse_json, publish, read_bytes
else:
    import mali_abi
    from os_records import parse_json, publish, read_bytes

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures/mali-bridge/dual-queue.json"
REPORT = ROOT / "reports/mali-bridge"
METRICS = ("steps", "submits", "completed_queues", "successful_ends", "failed_ends",
           "presentation_requests", "present_calls", "synthetic_acks", "discarded", "timeouts", "closed")
REASONS = ("ok", "invalid", "unsupported", "layout", "order", "resource", "range", "aliases",
           "command", "fence", "coherency", "incomplete")
COLUMNS = ("op", "selector", "input_bytes", "output_bytes", "resource", "aliases", "count", "queue",
           "flags", "status", "reserved", "abi", "command", "fence", "offset", "length")
# Each tuple names the logical operation, optional public selector and exactly the fields used.
OPS = (
    ("query", 1, "abi count"), ("group", 14, "count"), ("heap", 19, ""),
    ("import", 13, "resource length"), ("map", 6, "resource"),
    ("sync", 22, "resource flags offset length"), ("begin", 23, "command aliases count"),
    ("submit", 16, "command queue flags"), ("result", 0, "command queue status fence"),
    ("wait", 17, "command queue status fence"), ("end", 24, "command status"),
    ("request", 0, "command"), ("display_ack", 0, "command"), ("drop", 0, "command"),
    ("unmap", 7, "resource"), ("free", 3, "resource"), ("heap_close", 20, ""),
    ("group_close", 15, ""), ("written", 25, "aliases count"), ("dirty", 26, "aliases count"),
    ("present", 0, "command"),
)
INDEX = {name: n for n, (name, _, _) in enumerate(OPS, 1)}
BASE = {"kind": "synthetic", "board": "O80", "build": "26C62", "mode": "explicit-bo-only"}


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def load():
    return parse_json(read_bytes(FIXTURE))


def scanout_plan(*, writes_scanout, command, aliases):
    """An offscreen operation has no begin/end pair. Never manufacture an empty 23."""
    need(type(writes_scanout) is bool and type(aliases) is list, "aliases")
    need(type(command) is int and 0 < command < 2**64, "command")
    need(all(type(x) is int and 1 <= x <= 8 for x in aliases), "aliases")
    if not writes_scanout:
        need(not aliases, "aliases")
        return None
    need(0 < len(aliases) <= 8 and len(set(aliases)) == len(aliases), "aliases")
    return {"op": "begin", "command": command, "aliases": aliases.copy(), "count": len(aliases)}


def alias_contract(variant, selector, count, metadata_bytes, writable_offscreen, read_only, writable_scanout):
    """Classify one batch of already deduplicated synthetic roles. No sync credit is issued."""
    roles = (writable_offscreen, read_only, writable_scanout)
    need(all(type(n) is int and 0 <= n < 2**32 for n in (variant, selector, count, metadata_bytes, *roles)),
         "invalid")
    if variant not in (1, 2) or selector not in ({23} if variant == 1 else {23, 25, 26}):
        return "unsupported"
    if not 1 <= count <= {23: 8, 25: 32, 26: 64}[selector]:
        return "aliases"
    if metadata_bytes != 8 * (count + (2 if selector == 23 else 1)):
        return "layout"
    if sum(roles) != count:
        return "resource"
    eligible = {23: writable_scanout, 25: writable_offscreen, 26: writable_offscreen + read_only}
    return "ok" if eligible[selector] == count else "coherency"


def alias_plan(variant, selector, roles):
    """Partition one logical request. Empty 25/26 batches generate no messages."""
    need(type(variant) is int and variant in (1, 2) and type(selector) is int and
         selector in (23, 25, 26), "unsupported")
    need(type(roles) is list and len(roles) <= 1024 and
         all(r in ("offscreen", "read_only", "scanout") for r in roles), "resource")
    if selector == 23:
        need(1 <= len(roles) <= 8, "aliases")
    if not roles:
        return []
    limit = {23: 8, 25: 32, 26: 64}[selector]
    batches = []
    for start in range(0, len(roles), limit):
        chunk = roles[start:start + limit]
        count = len(chunk)
        size = 8 * (count + (2 if selector == 23 else 1))
        code = alias_contract(variant, selector, count, size, chunk.count("offscreen"),
                              chunk.count("read_only"), chunk.count("scanout"))
        need(code == "ok", code)
        batches.append({"selector": selector, "count": count, "metadata_bytes": size})
    return batches


def normalize(row):
    need(type(row) is dict and type(row.get("op")) is str and row["op"] in INDEX, "invalid")
    number = INDEX[row["op"]]
    _, selector, mandatory = OPS[number - 1]
    need(set(mandatory.split()) <= row.keys() and set(row) <= set(COLUMNS), "layout")
    source = {**row, "op": number}
    if "aliases" in source:
        values = source["aliases"]
        need(type(values) is list and len(values) <= 8 and
             all(type(x) is int and 1 <= x <= 8 for x in values), "aliases")
        need(len(set(values)) == len(values), "aliases")
        source["aliases"] = sum(1 << (x - 1) for x in values)
    for name, value in source.items():
        need(type(value) is int and 0 <= value < 2 ** (64 if name in COLUMNS[12:] else 32), "invalid")
    if selector == 23:
        sizes = (16 + 8 * source["aliases"].bit_count(), 0)
    else:
        sizes = mali_abi.SHAPES.get(selector, (0, 0))
    values = {**dict.fromkeys(COLUMNS, 0), "selector": selector, "input_bytes": sizes[0],
              "output_bytes": sizes[1], **source}
    return SimpleNamespace(**values)


def parse_trace(doc):
    need(type(doc) is dict and set(doc) == set(BASE) | {"events"} and
         all(doc[k] == v for k, v in BASE.items()), "invalid")
    need(type(doc["events"]) is list and 0 < len(doc["events"]) <= 1024, "invalid")
    return [normalize(row) for row in doc["events"]]


def check_shape(e):
    need(1 <= e.op <= len(OPS), "invalid")
    name, selector, required = OPS[e.op - 1]
    need(selector not in (25, 26) and e.selector not in (25, 26), "unsupported")
    fields = set(required.split())
    need(e.selector == selector and not any(getattr(e, f) for f in COLUMNS[4:] if f not in fields), "layout")
    if name == "begin":
        need(0 < e.aliases < 256 and e.count == e.aliases.bit_count(), "aliases")
        sizes = (16 + 8 * e.count, 0)
    else:
        sizes = mali_abi.SHAPES.get(selector, (0, 0))
    need((e.input_bytes, e.output_bytes) == sizes, "layout")
    if "resource" in fields:
        need(1 <= e.resource <= 8, "resource")
    if "command" in fields:
        need(e.command != 0, "command")
    return name


class Model:
    """Independent Python reference using resource sets and frame ownership, not GPU objects."""
    def __init__(self):
        self.stage = "new"
        self.sizes = {}
        self.mapped, self.ready, self.back, self.active = set(), set(), set(), set()
        self.intent = self.last = self.queue = self.pending = 0
        self.fences = [0, 0]
        self.totals = dict.fromkeys(METRICS, 0)

    def resource(self, op, e):
        r = e.resource
        if op == "sync":
            need(r in self.mapped, "resource")
            size = self.sizes[r]
            need(e.flags in (0, 1) and e.offset < size and e.length <= size - e.offset, "range")
            if e.flags:
                need(self.stage == "rendered" and r in self.active, "order")
            else:
                need(self.stage == "idle", "order")
            if not e.offset and e.length in (0, size):
                (self.back if e.flags else self.ready).add(r)
            return
        need(self.stage == "idle" and not self.intent, "order")
        if op == "import":
            need(r not in self.sizes, "resource")
            need(0 < e.length <= (256 << 20) and not e.length % 4096, "range")
            self.sizes[r] = e.length
        elif op == "map":
            need(r in self.sizes and r not in self.mapped, "resource")
            self.mapped.add(r)
        elif op == "unmap":
            need(r in self.mapped, "resource")
            self.mapped.remove(r)
            self.ready.discard(r)
        elif op == "free":
            need(r in self.sizes and r not in self.mapped, "resource")
            del self.sizes[r]

    def execute(self, op, e):
        need(e.command == self.last, "command")
        need(e.queue == self.queue and e.queue < 2, "order")
        if op == "submit":
            need(self.stage == "writing" and e.flags == 1, "order")
            self.stage = "pending"
            self.totals["submits"] += 1
            return
        if op == "result":
            need(self.stage == "pending", "order")
            need(e.fence > self.fences[e.queue], "fence")
            if e.status == 2:
                self.stage, self.pending = "timeout", e.fence
                self.totals["timeouts"] += 1
                return
        else:
            need(self.stage == "timeout", "order")
            need(0 < self.pending <= e.fence, "fence")
        need(e.status in (1, 3), "fence")
        self.fences[e.queue], self.pending = e.fence, 0
        if e.status == 3:
            self.stage = "failed"
        else:
            self.queue += 1
            self.totals["completed_queues"] += 1
            self.stage = "rendered" if self.queue == 2 else "writing"

    def step(self, e):
        op = check_shape(e)
        stage, t = self.stage, self.totals
        if op == "query":
            need(stage == "new", "order")
            need(e.abi == 2 and 2 <= e.count <= 4, "unsupported")
            self.stage = "queried"
        elif op == "group":
            need(stage == "queried" and e.count == 2, "order")
            self.stage = "group"
        elif op == "heap":
            need(stage == "group", "order")
            self.stage = "idle"
        elif op in ("import", "map", "sync", "unmap", "free"):
            self.resource(op, e)
        elif op == "request":
            need(stage == "idle" and not self.intent, "order")
            need(e.command > self.last, "command")
            self.intent = e.command
            t["presentation_requests"] += 1
        elif op == "begin":
            need(stage == "idle", "order")
            need(e.command > self.last and self.intent in (0, e.command), "command")
            selected = {n + 1 for n in range(8) if e.aliases & (1 << n)}
            need(selected <= self.mapped, "resource")
            need(selected <= self.ready, "coherency")
            self.active, self.last, self.stage = selected, e.command, "writing"
        elif op in ("submit", "result", "wait"):
            self.execute(op, e)
        elif op == "end":
            need(e.command == self.last, "command")
            if e.status == 4 and stage == "rendered":
                need(self.back == self.active, "coherency")
                t["successful_ends"] += 1
                self.stage = "retired"
            else:
                need(e.status == 5 and stage == "failed", "order")
                t["failed_ends"] += 1
                self.stage = "aborted"
        elif op == "present":
            need(stage == "retired" and self.intent, "order")
            need(e.command == self.intent == self.last, "command")
            self.stage = "sent"
            t["present_calls"] += 1
        elif op in ("drop", "display_ack"):
            need(stage == "sent" if op == "display_ack" else stage in ("retired", "aborted"), "order")
            need(e.command == self.last, "command")
            t["discarded" if op == "drop" else "synthetic_acks"] += 1
            self.ready -= self.active
            self.back.clear()
            self.active.clear()
            self.intent = self.queue = 0
            self.stage = "idle"
        elif op == "heap_close":
            need(stage == "idle" and not self.intent, "order")
            need(not self.sizes, "resource")
            self.stage = "no_heap"
        elif op == "group_close":
            need(stage == "no_heap", "order")
            self.stage = "closed"
            t["closed"] = 1
        t["steps"] += 1


def simulate(events):
    model = Model()
    reason = "ok"
    try:
        need(len(events) <= 1024, "invalid")
        for event in events:
            model.step(event)
        need(model.stage == "closed", "incomplete")
    except ValueError as exc:
        reason = str(exc)
    return {"reason": reason, "metrics": model.totals}


def replay(doc):
    return {**simulate(parse_trace(doc)), "kind": "synthetic", "hardware_transactions": 0,
            "device_verified": False, "gpu_acceleration": None, "actual_presented_frames": None,
            "display_hz": None, "abi_compatibility": "blocked"}

VIOLIN = mali_abi.FILES["feeds"][0].rsplit("/", 1)[0]
EXTRA = {
    "runtime": (mali_abi.METAL, "runtime/src/nm_mali_runtime.cpp",
                "85834f8817fafa4423f47db3a276e6b373fe7ea81e86bfe86f7542d3fb9ff1b2"),
    "interface": (mali_abi.METAL, "runtime/include/nm_mali_runtime.hpp",
                  "3329d826590f556e523a38272319b8938abf7e09c03645c571c3b056ccecaadd"),
    "test": (mali_abi.METAL, "runtime/tests/test_nm_mali_runtime.cpp",
             "1782d33dca50c52c5ecca8f559d7aa6d2e9524d9c5569ec018caec392f4c1d6f"),
    "plugin": (mali_abi.METAL, "objc/NativeMaliMetalV2/NativeMaliMetalV2.mm",
               "5241a656922b38c6ec02509075af295001de1c33267ce902d42816de7e422588"),
    "perf": (mali_abi.COMMON, "drivers/XringPerf/XringMaliCsfPerf120V26b.cpp",
             "be83c0e658cedd574ae60f9c742d20bed0338f7c0fde855a71720907eb9307f7"),
    "seed": (mali_abi.COMMON, "drivers/XringPerf/include/P6MaliSeedSyncCore.h",
             "8c84404f232d706e39c89105483f7b7cdaab6a6b16a8a498716310684f35a23f"),
    "kmd_build": (VIOLIN, "scripts/stage9d/build_mali_kmd.py",
                  "2691f58a4333aef5abf01c1f731d242fbaa9357497449563c4ce23d1fcb6e9b9"),
    "stage_build": (VIOLIN, "scripts/stage9d/build_stage9d_kernel.py",
                    "24f34b1029cbc8ab5837eeecbe1b26015feaba1d3619ee597f15478e43607e89"),
    "porting": (VIOLIN, "porting.toml", "fa2e2fd85a7eee994c57a075b08d93b64e4af46cc1c0019e6aae3ef60f61a183"),
}


def read_reviewed():
    """No vendor code is evaluated. Verify the existing parent locks and selected source texts."""
    data = mali_abi.read_locked()
    original = parse_json(b'{"rows":' + read_bytes(ROOT / "repo-lock.json") + b"}")["rows"]
    for key, (base, path, expected) in EXTRA.items():
        repo, rev = base.rsplit("/", 1)
        if key == "porting":
            items = [r for r in original if r["slug"] == repo and r["resolved_sha"] == rev]
            need(len(items) == 1, "porting_pin")
            row = items[0]
        else:
            row = parse_json(read_bytes(ROOT / "reports/rehearsal" / (repo.replace("/", "--") + ".json")))
        raw = read_bytes(ROOT / "refs" / base / path)
        need(row["resolved_sha"] == rev and row["slug"] == repo and row["local_modifications"] is False
             and row["remote_resolved"] is True and row["files"][path] == expected == sha256(raw).hexdigest(),
             "pin_" + key)
        if key != "porting":
            blob = sha1(b"blob %d\0" % len(raw) + raw, usedforsecurity=False).hexdigest()
            need(row["git_blob_ids"][path] == blob, "blob_" + key)
        text = raw.decode("utf8")
        if base in (mali_abi.METAL, mali_abi.COMMON):
            license_id = "MIT" if base == mali_abi.METAL else "BSD-2-Clause-Patent"
            need("SPDX-License-Identifier: " + license_id in text[:128], "license_" + key)
            text = re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.S)
        data[key] = text
    return data


def audit(data):
    import tomllib
    base = mali_abi.audit(data)
    k, perf, t, runtime, plugin, seed = [data[key] for key in
        ("kernel", "perf", "transport", "runtime", "plugin", "seed")]
    need(base["unsupported_extensions"] == {"kXringMaliMethodSyncWrittenAliases": 25,
                                            "kXringMaliMethodSyncDirtyAliases": 26}, "transport_drift")
    need("selector == 25u" not in k and "selector == 26u" not in k and
         "doBoCpuSync" in k and "req->offset > obj->bytes" in k and
         "syncAllHostImportedBos();" in k and "!obj->isReadOnly" in k, "base_contract")
    need("XRING_MALI_SYNC_TO_DEVICE" in data["backend"] and
         "XRING_MALI_SYNC_FROM_DEVICE" in data["backend"] and
         "wrep.completed_fence >= srep.fence" in t and "srep.fence != 0u" in t and
         "wrep.group_state & XRING_MALI_GROUP_STATE_FATAL_FAULT" in t, "wait_contract")
    for selector, limit, handler in ((25, 32, "syncWrittenNonScanoutAliases"), (26, 64, "syncDirtyAliases")):
        block = perf.split(f"if (selector == {selector}u) {{", 1)
        need(len(block) == 2, "perf_selector")
        body = block[1].split("}", 1)[0]
        need(f"count == 0u || count > {limit}u" in body and
             "size != (1u + count) * sizeof(uint64_t)" in body and
             f"return {handler}(" in body and f"off += {limit}u" in t, "perf_shape")
    need("size <= sizeof(XringMaliAbiScanoutWriteBegin)" in perf and
         "end->gpu_status == 4u" in perf and "p6_mali_can_participate_in_write_or_scanout" in perf
         and "return !is_read_only;" in seed and "if (is_real_display_scanout || !has_desc" in seed and
         "!bo->isRealDisplayScanout && bo->desc" in perf and
         "p6_mali_should_queue_dirty_clean" in perf, "perf_roles")
    need("if (!scanout_aliases.empty())" in runtime and "if (be.scanout_write_begin(" in runtime and
         "(void)be.scanout_write_end(cmd_id, ok);" in runtime and
         "scanout_guard.finish(true);" in runtime and
         "completed ? 4u : 5u" in data["backend"], "runtime_guard")
    ignored = {name: len(re.findall(r"\(void\)[^\n]*\b" + name + r"\(", runtime))
               for name in ("sync_written_aliases", "sync_dirty_aliases")}
    need(list(ignored.values()) == [3, 5] and
         all("virtual bool " + name in data["interface"] for name in ignored) and
         "sync_written_calls() > sw_before" in data["test"], "runtime_sync")
    need("to_fire.swap(completed_handlers_)" in runtime and
         "status_.store(final_status" in runtime and
         "_impl->add_completed_handler([drawables]" in plugin and
         "for (id<MTLDrawable> d in drawables) [d present];" in plugin and
         "(void)presentationTime;" in plugin and "(void)duration;" in plugin, "presentation")
    need('mali_dir = COMMON / "drivers/XringMaliCsf"' in data["kmd_build"] and
         'mali_dir / "XringMaliCsf.cpp"' in data["kmd_build"] and
         'SCRIPT_DIR / "build_mali_kmd.py"' in data["stage_build"] and
         "XringMaliCsfPerf120V26b.cpp" not in data["kmd_build"], "stage9d_route")
    gpu = next(area for area in tomllib.loads(data["porting"])["area"] if area["id"] == "gpu")
    need("XringMaliCsfPerf120V26b" in str(gpu["inputs"]) and "iPadOS 27.0.1" in str(gpu["completion"])
         and "macOS 27.3" in str(gpu["limits"]), "porting_record")
    return {
        "source_status": "host-verified", "active_o80_kernel_variant": None,
        "stage9d_explicit_kmd": "drivers/XringMaliCsf/XringMaliCsf.cpp",
        "violin_porting_gpu_input": "drivers/XringPerf/XringMaliCsfPerf120V26b.cpp",
        "source_routes_differ": True, "standard_kernel_alias_extensions": [],
        "perf_source_contracts": {"25": {"maximum_count": 32, "role": "writable_non_scanout"},
                                  "26": {"maximum_count": 64, "role": "non_scanout_dirty"}},
        "runtime_skips_empty_23": True, "runtime_checks_24_result": False,
        "discarded_sync_return_sites": ignored, "timed_presentation_parameters_consumed": False,
        "reference_source_scope": "violin iPadOS 27.0.1",
        "source_sha256": {**{p: h for p, h in mali_abi.FILES.values()},
                          **{f"{root}/{p}": h for root, p, h in EXTRA.values()}},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", action="store_true", help="Compare selected local Git snapshots")
    parser.add_argument("--require-device", action="store_true", help="Exit 2 while hardware is unverified")
    args = parser.parse_args(argv)
    name = "source" if args.sources else "offline"
    data = {"status": "blocked", "device_verified": False, "kind": "synthetic", "hardware_transactions": 0}
    publish(REPORT, name, data, "# G925 检查\n\n本轮尚未验证。\n")
    try:
        result = replay(load())
        need(result["reason"] == "ok", "replay")
        source = audit(read_reviewed()) if args.sources else {"source_status": "not-requested"}
        data.update(status="host-verified", replay=result, source=source, metal_available=None,
                    actual_presented_frames=None, display_hz=None,
                    blocked=["o80.kmd_variant_unknown", "o80.live_cache_and_display_unverified",
                             "26C62.Metal_IOKit_ABI_unverified"])
    except (ValueError, OSError, KeyError, AttributeError, StopIteration, TypeError) as exc:
        reason = str(exc)
        data["blocked"] = [reason if type(exc) is ValueError and re.fullmatch("[a-zA-Z0-9_]+", reason)
                           else "evidence_or_input_invalid"]
    note = (f"# G925 检查\n\n主机检查状态为 {data['status']}。"
            "实际图形加速、呈现和刷新率尚未验证。详见 [接口说明](../../docs/mali-bridge.md)。\n")
    publish(REPORT, name, data, note)
    print("host", data["status"], "device blocked", data["blocked"])
    return 2 if args.require_device or data["status"] != "host-verified" else 0


if __name__ == "__main__":
    raise SystemExit(main())
