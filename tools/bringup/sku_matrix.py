"""End-to-end synthetic inventory, final map and argument comparison for both O80 SKUs."""
from __future__ import annotations

import ctypes as c
import hashlib
import json
import random

from . import capacity as policy
from . import replay as r
from .restore import require

G, M = r.G, r.M
mem = r.demo.m


class Inventory(c.Structure):
    _fields_ = [("session", r.u64), ("ram", r.u32), ("storage", r.u32), ("checks", r.u32),
                ("count", r.u32), ("bank", r.Span * 3), ("fixed", c.POINTER(r.Span)),
                ("handoff", r.u8 * 32)]


class Capacity(c.Structure):
    _fields_ = [(k, r.u64) for k in ("installed", "cap", "aligned", "high")]


def packet(source, plan, stride, efi, held):
    """Recorded synthetic input linked to this attempt, including the actual stride."""
    raw_end = source["banks"][1][1]
    stop = plan.live_main_end
    fixed = [(stop, stop+4096)] if stop < raw_end-8192 else []
    dtb, _, meta = policy.example(source, "slot-"+str(plan.session), fixed=fixed)
    meta["efi"].update(sha256=hashlib.sha256(efi).hexdigest(), descriptor_size=stride)
    live = list(held)
    if plan.load % r.BLOCK:
        live.append((r.down(plan.load, r.BLOCK), plan.load))
    meta["live"] = [dict(start=a, size=b-a, owner="loader") for a, b in live]
    meta["live"].append(dict(start=plan.display.base, size=plan.display.size, owner="display"))
    data = dtb, efi, meta
    return policy.verify_input(data, policy.model_record(data))


def invoke(lib, plan, source, held, batches, head, feed, accept, scratch, out):
    valid = [packet(source, plan, stride, blob, held) for blob, stride in batches]
    last = valid[-1]
    require(all((v["handoff"], v["fixed"], v["banks"]) ==
                (last["handoff"], last["fixed"], last["banks"]) for v in valid), "changed inventory")
    inv = Inventory(plan.session, source["ram"], source["storage"], 31, len(last["fixed"]),
                    r.ranges(last["banks"]), r.ranges(last["fixed"]),
                    (r.u8 * 32).from_buffer_copy(last["handoff"]))
    check = Capacity()
    require(lib.o80_capacity_review(c.byref(inv), plan.session, c.byref(check)) == 0 and
            (check.installed, check.cap, check.aligned, check.high) ==
            (plan.dram_bytes, last["cap"], r.down(last["cap"]), last["banks"][2][1]-32*G),
            "C/FDT capacity mismatch")
    code = lib.o80_profile_replay(c.byref(plan), c.byref(inv), feed, accept, None,
                                  c.byref(scratch), c.byref(out))
    require(code == 0, "profile transfer failed " + str(code))
    # EFI loader code is not conventional RAM. Remove exactly that prefix before
    # comparing the independent FDT importer to the C implementation.
    eligible = [(b.start, b.end) for b in scratch.allowed[:out.count]]
    require(mem.subtract(eligible, [(plan.load, plan.load+head)]) ==
            policy.candidates(last, r.PAGE), "fresh FDT/EFI and C owner runs disagree")
    return code


def compare(lib, oracle, shape, count=192):
    verify = lib.o80_capacity_review
    verify.argtypes = [c.POINTER(Inventory), r.u64, c.POINTER(Capacity)]
    verify.restype = c.c_int
    lib.o80_profile_replay.argtypes = [c.POINTER(r.Plan), c.POINTER(Inventory), r.Read, r.Exit,
                                       c.c_void_p, c.POINTER(r.Scratch), c.POINTER(r.Transfer)]
    lib.o80_profile_replay.restype = c.c_int
    cases = []
    for ram, main in policy.SPLITS:
        p = policy.example_source(ram, main)
        seed = r.SEED + 8128
        rand = random.Random(seed)
        scratch, out = r.Scratch(), r.Transfer()
        rows = [r.scenario(None, oracle, shape, rand, i, p, scratch, out, profile=lib)
                for i in range(count)]
        best = rows[0]
        require(best["total"] == max(row["total"] for row in rows) and
                best["total"] <= ram*G - (ram-3-main)*G, "unexpected extra capacity")
        trace = json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
        cases.append(dict(ram_gib=ram, storage_gb=p["storage"], main_gib=main,
                          high_gib=ram-3-main, high_granted_bytes=0, first=best,
                          after_head=best["total"]-best["head"], seed=seed,
                          maps=sum(x["attempts"] for x in rows), trials=len(rows),
                          trace_sha256=hashlib.sha256(trace).hexdigest()))
    return dict(cases=cases, synthetic=True, device_verified=False, bootable=False,
                real_memory_bytes=None, measured_free_bytes=None,
                total_maps=sum(x["maps"] for x in cases), total_trials=count*len(cases))
