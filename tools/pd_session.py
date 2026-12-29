"""Review one redacted HW-200500C02 USB-C connection across multiple contracts.

Only consumes existing normalized SOP excerpts, status records and meter bins.
No packet generation, interface access, charging controls or extrapolation.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import struct

if __package__:
    from . import charge_paths, energy_audit as energy, pd_capture as sop, pps_audit as pd
    from .os_records import digest, parse_json, publish, read_bytes
else:
    import charge_paths
    import energy_audit as energy
    import pd_capture as sop
    import pps_audit as pd
    from os_records import digest, parse_json, publish, read_bytes

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "fixtures/pd-session"
REPORT = ROOT / "reports/pd-session"
HEADER = {"schema_version": 1, "model": pd.MODEL, "port": "USB-C", "target": energy.TARGET,
          "clock":"elapsed_including_suspend_ns", "format":sop.FORMAT, "protection_policy":"oem_unchanged"}
OPS = (None,"attach","exchange","status","meter","protection","released","reset","expired","role_lost","detach")
PHASES = ("offline","attached","caps","pending","accepted","observed","inhibited","discontinuity")
PROTOCOLS = (None,"pd_fixed","pps")
DAY_NS = 86_400_000_000_000
COMMON = {"capture_id","stream","sequence","op","begin_ns"}
FIELDS = {
    "attach": {"cable_ma","marker_5a"},
    "exchange": {"generation","request_ns","accept_ns","end_ns","pdp_mw","sop_hex"},
    "status": {"generation","exchange_sha256","protocol","mv","ma"},
    "meter": {"generation","exchange_sha256","end_ns","usb_input_mW","battery_mW",
              "battery_direction","battery_temp_mC","charge_permille"},
}
# From the static board evidence in docs/charge.md. Never fed into a live policy.
STATIC_SINK, WOA_MAX_MV, WOA_MAX_MA = 0x000190C8, 5500, 3000


def need(condition, why):
    if not condition:
        raise ValueError("session."+why)


def fields(row, keys, reason):
    need(type(row) is dict and row.keys() == set(keys), reason)


def valid(n, minimum=0, maximum=(1 << 32)-1):
    return type(n) is int and minimum <= n <= maximum


def static_overlap():
    source = int(charge_paths.load_matrix()["source_words"][0],16)
    src, board = pd.decode(source), pd.decode(STATIC_SINK)
    need(src and board and src[:3] == board[:3] == (1,5000,5000) and
         src[3] == pd.FIXED[5000] and board[3] == 2000, "reference")
    return {"kind":"static_comparison_only","mv":5000,"ma":min(src[3],board[3],WOA_MAX_MA),
            "source_ma":src[3],"static_sink_ma":board[3],"woa_ceiling_mv":WOA_MAX_MV,
            "woa_ceiling_ma":WOA_MAX_MA,"active_contract_mw":None,"measured_input_mw":None,
            "fixed_12v_max_ma":pd.FIXED[12000],"pps_12v_max_ma":pd.FACTS["max_ma"],
            "twelve_volt_five_amp_in_reference":False}


def role_ids(raw):
    """Additional continuity constraints for unbroken, already parsed SOP series."""
    packets = []
    at = 0
    while at < len(raw):
        size = raw[at]+1
        need(4 <= size <= 32 and at+size <= len(raw),"packet_bounds")
        part = raw[at:at+size]
        if not packets or packets[-1] != part:
            packets.append(part)
        at += size
    need(len(packets)==4,"packet_count")
    headers = [struct.unpack_from("<H",packet,2)[0] for packet in packets]
    roles = [(h>>5)&1 for h in headers]
    need(roles == [roles[0],1-roles[0],roles[0],roles[0]],"data_roles")
    return (headers[0]>>6)&3, roles[0], (headers[0]>>9)&7, (headers[1]>>9)&7, (headers[3]>>9)&7


def window_summary(row):
    samples = row["samples"]
    out = {k:v for k,v in row.items() if k!="samples"}
    durations = [(s["end_ns"]-s["begin_ns"])//1_000_000 for s in samples]
    total = sum(durations)
    out.update(meter_intervals=len(samples),meter_duration_ms=total,mean_usb_w=None,
               mean_battery_charge_w=None,mean_battery_discharge_w=None,net_battery_uj=None,
               positive_net_charge=None,unmetered_ns=None,all_intervals_have_input=None,
               longest_adjacent_meter_ms=None)
    if not samples:
        return out
    usb = sum(s["usb_input_mW"]*t for s,t in zip(samples,durations))
    charge = sum(max(s["battery_mW"],0)*t for s,t in zip(samples,durations))
    drain = sum(max(-s["battery_mW"],0)*t for s,t in zip(samples,durations))
    last, run, longest = None,0,0
    for s,t in zip(samples,durations):
        run = (run if s["begin_ns"] == last else 0) + t
        longest = max(longest,run)
        last = s["end_ns"]
    out.update(mean_usb_w=round(usb/total/1000,9),mean_battery_charge_w=round(charge/total/1000,9),
               mean_battery_discharge_w=round(drain/total/1000,9),net_battery_uj=charge-drain,
               positive_net_charge=charge>drain,all_intervals_have_input=all(s["usb_input_mW"]>0 for s in samples),
               unmetered_ns=row["closed_ns"]-row["ready_ns"]-total*1_000_000,
               longest_adjacent_meter_ms=longest)
    return out


class Session:
    def __init__(self,capture):
        self.cid = capture["capture_id"]
        self.stream = capture["stream"]
        need(valid(self.stream,1),"stream")
        self.phase = "offline"
        self.order = self.last = self.generation = 0
        self.marker = self.cable = self.previous_ids = None
        self.active = self.meter = None
        self.protected = self.ended = False
        self.windows = []
        self.timeline = []

    def close(self, reason, when):
        if self.active is not None:
            self.active.update(closed_ns=when,close_reason=reason)
        self.active = self.meter = None

    def exchange(self, item):
        need(self.phase in ("attached","observed") and not self.protected,"inhibited")
        need(valid(item["generation"],1) and item["generation"] == self.generation+1,"generation")
        need(valid(item["request_ns"],0,DAY_NS),"request_time")
        need(valid(item["accept_ns"],0,DAY_NS) and item["begin_ns"] < item["request_ns"] <
             item["accept_ns"] < item["end_ns"],"handshake_order")
        evidence = sop.from_hex(item["sop_hex"], self.cable, self.marker, item["pdp_mw"])
        raw = bytes.fromhex(item["sop_hex"])
        revision, role, source, sink, last = role_ids(raw)
        if self.previous_ids is not None:
            rev, prior_role, old_source, old_sink = self.previous_ids
            need((revision,role)==(rev,prior_role) and source==(old_source+1)%8 and
                 sink==(old_sink+1)%8,"message_continuity")
        prior = self.active
        change = "first_or_recovered"
        if prior is not None:
            change = ("lower" if evidence["nominal_mw"] < prior["nominal_mw"] else
                      "higher" if evidence["nominal_mw"] > prior["nominal_mw"] else "same_watts")
        self.close("new_source_caps",item["begin_ns"])
        self.previous_ids = (revision,role,last,sink)
        self.generation += 1
        self.active = {k:evidence[k] for k in ("protocol","mv","ma","nominal_mw","trace_sha256","duplicates")}
        self.active.update(generation=self.generation,change=change,ready_ns=item["end_ns"],
                           controller_status_ns=None, samples=[],closed_ns=None,close_reason=None)
        self.windows.append(self.active)
        self.phase = "observed"

    def readings(self, item):
        need(self.phase=="observed" and self.active is not None,"no_contract")
        need(valid(item["generation"],1) and item["generation"] == self.generation and
             item["exchange_sha256"]==self.active["trace_sha256"], "stale_measurement")
        if item["op"]=="status":
            need(all(type(item[k]) is type(self.active[k]) and item[k]==self.active[k]
                     for k in ("protocol","mv","ma")),"status_conflict")
            if self.active["controller_status_ns"] is None:
                self.active["controller_status_ns"]=item["begin_ns"]
            return
        need(self.active["controller_status_ns"] is not None,"missing_status")
        duration = item["end_ns"]-item["begin_ns"]
        need(duration>0 and duration%1_000_000==0,"meter_duration")
        usb, battery = item["usb_input_mW"],item["battery_mW"]
        need(valid(usb,0,self.active["nominal_mw"]) and valid(battery,-energy.MAX_RAW,usb),"meter_power")
        direction = "charge" if battery>0 else "discharge" if battery<0 else "idle"
        need(item["battery_direction"]==direction and valid(item["charge_permille"],0,1000)
             and (item["battery_temp_mC"] is None or
                  valid(item["battery_temp_mC"],-273150,energy.MAX_RAW)), "meter_context")
        self.active["samples"].append(item)
        self.meter=(usb,battery)

    def step(self, item):
        need(type(item) is dict and item.get("op") in OPS[1:],"op")
        op=item["op"]
        fields(item,COMMON|FIELDS.get(op,set()),"event_fields")
        need(not self.ended and valid(item["sequence"],1) and item["sequence"]==self.order+1 and
             item["capture_id"]==self.cid and valid(item["stream"],1) and item["stream"]==self.stream,
             "identity_or_end")
        first, last = item["begin_ns"], item.get("end_ns",item["begin_ns"])
        need(valid(first,self.last,DAY_NS) and valid(last,first,DAY_NS),"time_overlap")
        need((op=="attach") == (self.order==0), "attachment")
        if op=="attach":
            self.cable, self.marker = item["cable_ma"],item["marker_5a"]
            need(valid(self.cable) and self.cable in (3000,5000) and type(self.marker) is bool
                 and (not self.marker or self.cable==5000),"cable")
            self.phase="attached"
        elif op=="exchange":
            self.exchange(item)
        elif op in ("status","meter"):
            self.readings(item)
        else:
            self.close(op,first)
            if op=="protection":
                self.protected=True
            if op=="released":
                need(self.protected,"unexpected_release")
                self.protected=False
            if op=="reset":
                self.previous_ids=None
            self.ended=op in ("detach","role_lost")
            self.phase="offline" if self.ended else "inhibited" if self.protected else "attached"
        self.last, self.order=last,item["sequence"]
        self.timeline.append({"sequence":self.order,"op":op,"phase":self.phase,
             "generation":self.generation,"protection_latched":self.protected,
             "active_nominal_mw":self.active["nominal_mw"] if self.active else None,
             "status_seen":self.active is not None and self.active["controller_status_ns"] is not None,
             "meter_valid":self.meter is not None})


def base():
    return {"schema_version":1,"status":"blocked","device_verified":False,
            "verified_protocol":None,"verified_5v_contract":None,"verified_65w_pd":None,
            "verified_65w_pps":None,"measured_input_mw":None,"measured_battery_mw":None,
            "hardware_commands":0,"model":pd.MODEL,"port":"USB-C","target":dict(energy.TARGET)}


def review(doc,observer=None):
    fields(doc,{*HEADER,"kind","capture"},"document")
    need(all(type(doc[k]) is type(v) and doc[k]==v for k,v in HEADER.items()) and
         all(type(doc["target"][k]) is type(v) for k,v in energy.TARGET.items()), "identity")
    kind,capture=doc["kind"],doc["capture"]
    need(kind in ("template","synthetic","observation") and (kind=="template")== (capture is None),"kind")
    out={**base(),"record_valid":True,"kind":kind,"static":static_overlap(),"contracts":[],"timeline":[],
         "blocked":["manual_review" if kind=="observation" else "no_device_evidence","runtime_policy_unknown"]}
    if capture is None:
        return out
    fields(capture,{"capture_id","at_utc","log_sha256","firmware_sha256","stream","events"},"capture_fields")
    energy.check_source(capture,kind)
    events=capture["events"]
    need(type(events) is list and 1<=len(events)<=4096,"event_count")
    need(observer is None or kind=="synthetic","observer")
    session=Session(capture)
    for event in events:
        session.step(event)
        if observer:
            observer.compare(session,event)
    if not session.ended:
        session.close("end_of_record",session.last)
        out["blocked"].append("no_terminal_record")
    contracts=[window_summary(row) for row in session.windows]
    if any(w["controller_status_ns"] is None or not w["meter_intervals"] for w in contracts):
        out["blocked"].append("missing_status_or_meter")
    out.update(contracts=contracts,timeline=session.timeline,terminal_record=session.ended,
               final_phase=session.phase,protection_latched=session.protected,
               lower_contracts=sum(x["change"]=="lower" for x in contracts),
               observed_protocol_labels=sorted({x["protocol"] for x in contracts}))
    return out


def fmt(x):
    return "未知" if x is None else f"{x:g}"


def render(out):
    if not out["record_valid"]:
        return "# 同次充电记录\n\n记录未通过校验，先前协商和测量结果失效。\n"
    label={"template":"无实机记录","synthetic":"全部为人工构造的离线测试数据",
           "observation":"脱敏记录，待人工核实"}[out["kind"]]
    static=out["static"]
    lines=["# 华为 HW-200500C02 同次连接审计","",f"**{label}。**","",
           "O80 原生 macOS 27.3 / 26C62 的实际兼容协议、持续 USB 输入和电池充入功率均未知。","",
           f'USB-C 固定 5 V 的静态交集为 {static["ma"]/1000:g} A，仅用于对照。5 V 供电本身无法证明存在 PD 协商。'
           f'12 V 固定档资料上限为 {static["fixed_12v_max_ma"]/1000:g} A，'
           f'PPS 资料上限为 {static["pps_12v_max_ma"]/1000:g} A。两项都不覆盖 12 V × 5 A。']
    if out["contracts"]:
        lines += ["","| 代次 | 协议 | 协商点 | 上限 W | 控制器状态 | 计量 ms | USB 均值 W | 电池充入 W | 电池放出 W | 结束原因 |",
                  "|---:|---|---|---:|---|---:|---:|---:|---:|---|"]
        terms={"new_source_caps":"新能力表","protection":"保护","reset":"复位","expired":"超时",
               "role_lost":"角色丢失","detach":"断开","end_of_record":"记录结束"}
        for w in out["contracts"]:
            protocol=charge_paths.LABELS[w["protocol"]]
            status="有对应记录" if w["controller_status_ns"] is not None else "缺失"
            lines.append(f'| {w["generation"]} | {protocol} | {w["mv"]/1000:g} V × {w["ma"]/1000:g} A | '
                         f'{w["nominal_mw"]/1000:g} | {status} | {w["meter_duration_ms"]} | '
                         f'{fmt(w["mean_usb_w"])} | {fmt(w["mean_battery_charge_w"])} | '
                         f'{fmt(w["mean_battery_discharge_w"])} | {terms[w["close_reason"]]} |')
        lines += ["",f'同一次连接内有 {out["lower_contracts"]} 次直接降档。'
                  "新能力表和退出事件会清除旧的计量状态。不同档位不相加，同次重协商也不计为重复实机验证。"]
    lines+=["","只读取已保存的记录，不发送数据、不调整电流、不更改厂商保护策略。",""]
    return "\n".join(lines)


def run_file(path,out):
    try:
        raw=read_bytes(path)
        result=review(parse_json(raw))
        result["input_sha256"]=digest(raw)
    except (ValueError,TypeError,KeyError,IndexError,RecursionError,OverflowError,OSError) as exc:
        reason=str(exc)
        if not re.fullmatch(r"(?:session|charge|pd|pps|energy|input|json)\.[a-z_0-9]+",reason):
            reason="session.invalid"
        result={**base(),"record_valid":False,"blocked":[reason]}
    publish(out,"summary",result,render(result))
    return result


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input",type=Path)
    ap.add_argument("--out",type=Path)
    args=ap.parse_args()
    src=args.input or FIX/"blank.json"
    out=args.out or (ROOT/"reports/private/pd-session" if args.input else REPORT)
    if src.resolve() in ((out/"summary.json").resolve(),(out/"summary.md").resolve()):
        ap.error("separate input and output required")
    result=run_file(src,out)
    print("PD session",result.get("kind","invalid"),"contracts",len(result.get("contracts",[])),
          "device_verified",result["device_verified"])
    return 0 if result["record_valid"] else 2


if __name__=="__main__":
    raise SystemExit(main())
