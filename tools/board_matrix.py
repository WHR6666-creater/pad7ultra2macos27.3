"""Link-test all public board functions from both whole-board x64 builds on synthetic events."""

import ctypes as c, random, struct
import host_board as host, os_records as rec
import cpu_boot_native as cpu, platform_native as plat
import mu_dynamic_native as mu, boot_session_native as boot, outside_native as low
import ufs_host as ufs, ufs_handoff_native as trace
import mali_bridge_native as mali, radio_native_host as radio, desk_replay_native as desk
import input_native as inp, o80_audio_native as audio
import pd_session_native as pd, charge_native, power_native as power, pd_capture
import digitizer_native, hob_review_native, table_route_native, span_bounds
from collections import Counter
from pathlib import Path

U = c.c_uint32
L = c.c_uint64
B = c.c_uint8
P = c.POINTER
Z = c.c_size_t
ROOT = host.ROOT
need = host.need


class Export:
    """Count actual function calls. No pointer dereference by the counter."""

    def __init__(self, name, fn, counts):
        self.name, self.fn, self.counts = name, fn, counts

    @property
    def argtypes(self):
        return self.fn.argtypes

    @argtypes.setter
    def argtypes(self, value):
        self.fn.argtypes = value

    @property
    def restype(self):
        return self.fn.restype

    @restype.setter
    def restype(self, value):
        self.fn.restype = value

    def __call__(self, *args):
        need(self.fn.argtypes is not None and len(args) == len(self.fn.argtypes), "untyped_call")
        ret = self.fn(*args)
        self.counts[self.name] += 1
        return ret


class Board:
    def __init__(self, lib, names):
        self.counts = Counter()
        for name in names:
            setattr(self, name, Export(name, getattr(lib, name), self.counts))

    def connect(self, name, *args, returns=c.c_int):
        fn = getattr(self, name)
        fn.argtypes = args
        fn.restype = returns
        return fn


def platform(lib):
    run = lib.connect("jh_platform_check", P(plat.Info), P(plat.CPU), Z)
    log = lib.connect("jh_log_read", c.c_char_p, Z, c.c_void_p, Z, P(Z))
    p = rec.parse_json((ROOT / "reports/platform.json").read_bytes())
    info = plat.Info(
        (L * 10)(*p["mpidr"]),
        *p["gic"]["distributor"],
        *p["gic"]["redistributors"],
        p["gic"]["stride"],
        p["ppi"][2],
    )
    rows = (plat.CPU * 10)(
        *[plat.CPU(aff, 1, 10, 38400000, p["timer_intid"][2], 1) for aff in p["mpidr"][::-1]]
    )
    need(run(c.byref(info), rows, 10) == 1 and run(c.byref(info), rows, 9) == 0, "cpu_views")
    for k in range(1, 129):
        n = Z()
        data = struct.pack("<III", 0x43474244, k // 2, k) + bytes(range(k))
        dst = c.create_string_buffer(k)
        need(
            log(data, len(data), dst, k, c.byref(n)) == 1
            and n.value == k
            and dst.raw == plat.ramlog(data),
            "boot_log",
        )
        need(
            not log(data[1:], len(data) - 1, dst, k, c.byref(n)) and n.value == 0,
            "boot_log_corrupt",
        )
    return cpu.suite(cpu.bind(lib))


def memory(lib):
    lib.connect("jh_dynamic_validate", P(mu.Policy), P(mu.Pair), P(mu.Pair), Z, P(B), Z, U, U, P(L))
    lib.connect("jh_plan", P(mu.Span), Z, U, P(mu.Span), Z, P(Z))
    policy = mu.sim.policy()
    data = mu.sim.fixture(policy, {"name": "whole-board"})
    shape = mu.sim.geometry(policy, data[0])
    obs = mu.sim.observation(policy, *data)
    _, snap = mu.sim.validated(policy, data, obs)
    out = mu.sim.evaluate(policy, data, obs)
    for page in mu.m.PAGES:
        cap = mu.validate(lib, policy, shape, obs["wire"], page)
        mu.sweep(lib, mu.sim.clipped(policy, snap, cap), page, out["pages"][str(page)])
    mu.reject_metadata(lib, policy)
    result = low.exercise(low.bind(lib))
    counts = Counter()
    fn = boot.bind(lib)
    for name, opts in boot.d.variants():
        sample = boot.bs.derive(*boot.d.bundle(**opts), kind="synthetic")
        args, view, spec, spans = sample["inputs"]
        need(not boot.run_functions([fn], sample["inputs"], counts, name), "boot_bind")
        need(
            boot.run_functions([fn], (args[:-1], view, spec, spans), counts, name) != 0,
            "boot_short_record",
        )
    return dict(outside_checks=result, boot_review=dict(counts))


def storage(lib):
    lib.connect("jh_ufs_open", P(ufs.Plan), P(ufs.Request), P(ufs.Evidence), P(ufs.Span), U)
    lib.connect("jh_ufs_next", P(ufs.Plan), P(ufs.Chunk))
    lib.connect("jh_ufs_complete", P(ufs.Plan), P(ufs.Reply))
    lib.connect(
        "jh_ufs_handoff_check",
        P(trace.Session),
        *([P(trace.Pair), U] * 4),
        P(trace.Event),
        U,
        P(trace.Summary),
        returns=U,
    )
    image = random.Random(26512).randbytes(512 * ufs.BLOCK)
    expected = rec.digest(image)
    chunks = ufs.transfer(lib, None, *ufs.fixture(), image)
    need(chunks == [16, 16, 5] and rec.digest(image) == expected, "ufs")
    negatives = 0
    for mode in trace.uf.MODE:
        ctx = trace.uf.context(
            *trace.receipts.bundle(page=16384), kind="synthetic", handoff_only=False
        )
        normal = trace.uf.normalize(ctx, trace.demo.sample(ctx, mode=mode))
        trace.exercise(lib.jh_ufs_handoff_check, normal, True)
        for case in trace.negative(normal):
            trace.exercise(lib.jh_ufs_handoff_check, case, False)
            negatives += 1
    return dict(
        chunks=chunks,
        requests_denied=ufs.deny_cases(lib),
        quarantined=ufs.fault_cases(lib),
        evidence_rejected=negatives,
    )


def sound(lib):
    fn = lib.connect("jh_pcm_replay", P(audio.Config), P(B), Z, P(audio.Event), Z, P(audio.Result))
    doc = audio.audio.load()
    pcm = audio.audio.impulses(doc)
    a = audio.compare(fn, doc, pcm, True)
    muted = audio.compare(fn, doc, bytes(len(pcm)), True)
    invalid = {
        kind: audio.compare(fn, case, data, False) for kind, case, data in audio.refused(doc, pcm)
    }
    return dict(stereo=a, muted=muted, invalid=invalid)


def display(lib):
    lib.connect("jh_scan_series", P(desk.Sample), U, U, P(desk.Stats))
    lib.connect("jh_gop_validate", P(inp.Mode), P(inp.Layout))
    lib.connect("jh_thp_init", P(inp.Tracker), P(inp.Tuning))
    lib.connect("jh_thp_frame", P(inp.Tracker), P(inp.Scratch), L, P(inp.U16), U, P(inp.Batch))
    lib.connect("jh_hid_encode", P(inp.Batch), P(inp.Report))
    lib.connect("jh_raw_decode", U, P(B), U, P(inp.Raw))
    lib.connect("jh_raw_filter", P(inp.Raw), P(inp.I16), U, P(inp.FilterScratch), P(inp.U16), U)
    lib.connect("jh_pogo_frame", P(desk.pogo.Native), U, P(B), U)
    lib.connect("jh_pogo_drop", P(desk.pogo.Native), returns=None)
    doc = rec.parse_json((desk.desk.FIX / "synthetic.json").read_bytes())
    output = desk.desk.review(doc, desk.Mirror(lib))
    need(output == desk.desk.review(doc), "desktop_sequence")
    rng = random.Random(inp.SEED)
    return dict(
        gop=inp.gop_cases(lib, rng),
        raw=inp.raw_cases(lib, rng),
        thp=inp.thp_cases(lib, rng),
        physical=desk.extra_series(lib),
        fixture_digest=rec.digest(rec.encode(output).encode("utf8")),
    )


class GpuState(c.Structure):
    scalars = "stage mapped prepared synced_back active queue requested submits completed_queues successful_ends failed_ends presentation_requests present_calls synthetic_acks discarded timeouts steps".split()
    _fields_ = (
        [(name, U) for name in scalars]
        + [(name, L) for name in ("last_command", "intent_command", "pending_fence")]
        + [("last_fence", L * 2), ("sizes", L * 8)]
    )


def graphics(lib):
    need(c.sizeof(GpuState) == 176 and c.sizeof(mali.Event) == 80, "gpu_layout")
    step = lib.connect("jhmb_step", P(GpuState), P(mali.Event))
    finish = lib.connect("jhmb_finish", P(GpuState))
    classify = lib.connect("jhmb_alias_contract", *[U] * 7)

    def replay(events, n, metrics, slots):
        need(n <= 1024 and slots == 11, "gpu_input")
        state = GpuState()
        code = 0
        for ev in events:
            prev = bytes(state)
            code = step(c.byref(state), c.byref(ev))
            if code:
                need(prev == bytes(state), "partial_gpu_state")
                break
        if not code:
            code = finish(c.byref(state))
        metrics[:] = [
            state.steps,
            state.submits,
            state.completed_queues,
            state.successful_ends,
            state.failed_ends,
            state.presentation_requests,
            state.present_calls,
            state.synthetic_acks,
            state.discarded,
            state.timeouts,
            int(state.stage == 13),
        ]
        return code

    return mali.suite(replay, classify)


def wireless(lib):
    lib.connect("jh_radio_init", P(radio.Config), P(radio.State))
    lib.connect("jh_radio_uart_issues", U, P(radio.Uart), returns=U)
    lib.connect("jh_radio_decode", P(B), U, P(radio.Event))
    lib.connect("jh_radio_step", P(radio.State), P(B), U, P(radio.Receipt))
    doc = rec.parse_json((radio.r.FIX / "dual-hid.json").read_bytes())
    mirror = radio.Mirror(lib)
    state = radio.r.replay(doc, mirror)
    need(state == radio.r.replay(doc), "radio")
    radio.hard_bounds(lib, doc)
    return dict(
        steps=len(state["trace"]),
        uart=radio.check_uart(lib, doc),
        decoder=radio.check_decoder(lib, doc),
        ownership=radio.check_ownership(lib, doc),
        grid=radio.state_grid(lib, doc),
        inputs=radio.extra_records(lib, doc),
    )


def charging(lib):
    lib.connect("jh_power_decode", U, P(power.Offer))
    lib.connect("jh_pps_check", U, P(power.Point))
    lib.connect("jh_contract_check", P(U), U, U, U, U, P(power.Point))
    lib.connect("jh_fixed5_overlap", U, U, U, U, returns=U)
    lib.connect("jh_pd_session_step", P(pd.State), P(pd.Item), P(B), U)
    doc = rec.parse_json((pd.p.FIX / "synthetic.json").read_bytes())
    obs = pd.p.review(doc, pd.Observer(lib))
    need(obs == pd.p.review(doc), "power")
    checks = 0
    for i, (word, *point) in enumerate(power.samples(random.Random(power.SEED))):
        offer = power.Offer()
        try:
            expected = power.p.decode(word)
            code = int(expected is not None)
        except ValueError:
            expected = None
            code = -1
        need(
            lib.jh_power_decode(word, c.byref(offer)) == code
            and tuple(getattr(offer, k) for k, _ in power.Offer._fields_) == (expected or (0,) * 5),
            "offer",
        )
        try:
            expected = power.p.compare(word, *point)
        except ValueError:
            expected = -1
        need(expected == lib.jh_pps_check(word, c.byref(power.Point(*point))), "pps")
        checks += 1
        if i >= 4095:
            break
    return dict(
        sample_checks=checks,
        contracts=power.saved_requests(lib),
        events=charge_native.exercise(lib),
        matrix=pd.matrix_checks(lib, doc),
        sop=pd_capture.native(lib),
    )


def dtb_table(lib):
    return table_route_native.run(lib)


def hob(lib):
    return hob_review_native.run(lib)


def digitizer(lib):
    return digitizer_native.run(lib)


def exercise(lib, names):
    board = Board(lib, names)
    cases = {}
    for module in (
        memory,
        hob,
        dtb_table,
        span_bounds.check_controls,
        platform,
        storage,
        display,
        digitizer,
        graphics,
        wireless,
        sound,
        charging,
    ):
        cases[module.__name__] = module(board)
        print(module.__name__, sum(board.counts.values()), flush=True)
    need(
        set(board.counts) == set(names) and min(board.counts.values()) > 0,
        "missing_board_calls_" + str(sorted(set(names) - set(board.counts))),
    )
    return dict(calls=dict(board.counts), comparisons=cases)


def main():
    target = host.REPORT
    empty = dict(
        device_verified=False, target_execution=False, bootable=False, scope="synthetic host events"
    )
    rec.publish(target, "matrix", dict(**empty, status="incomplete"), "# 整板联调未完成\n")
    _, names = host.verify_artifacts()
    first, second = host.libraries()
    x, y = (exercise(lib, names) for lib in (first, second))
    need(x == y, "compiler_disagreement")
    evidence = rec.parse_json((target / "summary.json").read_bytes())
    report = dict(
        **empty,
        status="host-verified",
        calls_per_build=sum(x["calls"].values()),
        unique_functions=len(x["calls"]),
        checks_per_build=x["comparisons"],
        calls_by_name=x["calls"],
        compilers=list(host.VENDORS),
        disagreements=0,
        dll_sha256=evidence["dll_sha256"],
        board_files=evidence["drivers"],
    )
    lines = [
        "# 双编译器整板回放",
        "",
        f"在两份分别由 MSVC 与 Clang 构建的 Windows x64 动态库中，对各自的全部 {len(names)} 个公共接口进行调用。"
        f"每套累计 {report['calls_per_build']:,} 次，逐模块对照独立参考，调用分布和检查结果一致。"
        "次数是主机调用数，不能当作独立单元测试数或实机验证数。",
        "",
        "包含启动及低地址内存、CPU 与日志、存储、显示与输入、G925 接口模拟、无线、音频和充电。"
        "没有执行目标机器码、连接硬件或触发系统功能。",
        "",
        "| C 接口 | 每套调用次数 |",
        "|---|---:|",
    ]
    lines.extend(f"| {key} | {x['calls'][key]:,} |" for key in names)
    rec.publish(target, "matrix", report, "\n".join(lines + ["", "[核对记录](matrix.json)", ""]))
    print("whole-board comparison", len(names), report["calls_per_build"], flush=True)


if __name__ == "__main__":
    main()
