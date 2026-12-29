"""Passive, bounded audit of an existing SPR PPS contract after Source_Capabilities.

No packet encoder, transport, charging control, live discovery or active policy.
The timer reference is USB PD R3.0 v2.0 + ECNs (2020), sections 6.6.19,
8.3.2.2.3, table 6-61. Time comparisons are diagnostics, not certification.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re

if __package__:
    from . import pd_session as session, pps_audit as pd
    from .os_records import digest, parse_json, publish, read_bytes
else:
    import pd_session as session
    import pps_audit as pd
    from os_records import digest, parse_json, publish, read_bytes

ROOT = session.ROOT
REPORT = ROOT / "reports/pps-refresh"
PROFILE = "USB-PD-R3.0-v2.0-ECN-2020"
FORMAT = "decoded-sop-spr-ready-v1"
SECOND = 1_000_000_000
SINK_MAX = 10 * SECOND
SOURCE_MIN, SOURCE_MAX = 12 * SECOND, 15 * SECOND
HEADER = {"schema_version": 1, "timer_reference": PROFILE, "format": FORMAT}
INPUT = {"kind", "anchor", "uncertainty_ns", "source_ready_rx_eop_ns", "continuous", "events"}
COMMON = {"sequence", "at_ns", "capture_id", "stream", "anchor_sha256", "attempt", "op"}
PACKET = {"frame", "revision", "message_id", "power_role", "data_role", "type_code", "objects"}
STATUS = {"protocol", "mv", "ma", "source_ready_rx_eop_ns", "receipt_sha256", "vbus_present"}
STOP = ("new_source_caps","capture_gap","other_ams","soft_reset","hard_reset","protection",
        "detach","role_lost","response_timeout","transition_timeout","get_pps_status")
CONTROL = {3:"accept", 4:"reject", 6:"ps_rdy", 12:"wait", 16:"not_supported"}


def need(ok, reason):
    if not ok:
        raise ValueError("refresh." + reason)


def exact(item, keys, name):
    need(type(item) is dict and item.keys() == set(keys), name)


def blank():
    return {**HEADER, "kind":"template", "anchor":None, "uncertainty_ns":None,
            "continuous":None, "source_ready_rx_eop_ns":None, "events":[]}


def interval(start, stop, uncertainty, source=False):
    """Conservative two-edge uncertainty. Neither a device timer nor a timeout trigger."""
    if start is None:
        return {"elapsed_ns":None, "reference":"missing_origin"}
    delta=stop-start
    need(delta >= 0, "interval")
    if uncertainty is None:
        return {"elapsed_ns":delta,"reference":"unknown_precision"}
    lower=max(0,delta-2*uncertainty)
    upper=delta+2*uncertainty
    minimum,maximum=(SOURCE_MIN,SOURCE_MAX) if source else (0,SINK_MAX)
    if lower > maximum:
        result="above"
    elif upper < minimum:
        result="below"
    elif minimum <= lower and upper <= maximum:
        result="within"
    else:
        result="uncertain_boundary"
    return {"elapsed_ns":delta,"lower_ns":lower,"upper_ns":upper,"reference":result}


def point(protocol,mv,ma):
    return {"protocol":protocol, "mv":mv, "ma":ma, "nominal_mw":mv*ma//1000}


def saved_point(word, capabilities, cable, marker, pdp):
    """Interpret an existing observed RDO against the last observed capabilities."""
    need(type(word) is str and re.fullmatch(r"0x[0-9a-fA-F]{8}",word), "saved_object")
    idx=(int(word,16)>>28)&7
    need(1 <= idx <= len(capabilities), "object_position")
    raw=capabilities[idx-1]
    selected=pd.decode(raw)
    need(selected is not None,"unsupported_supply")
    if selected[0]==1:
        _,mv,ma=pd.fixed_trace(word,selected,cable,marker,pdp)
        return point("pd_fixed",mv,ma)
    _,mv,ma=pd.decode_saved_request(word)
    need(pd.compare(raw,cable,int(marker),pdp,mv,ma)==0, "outside_last_offer")
    return point("pps",mv,ma)


def receipt(items):
    """Bind a controller observation to its normalized records, including retries."""
    return pd.energy_digest(items)


def source_origin(value, ready, status):
    need(value is None or session.valid(value,ready,status),"source_clock")
    return value


def compare_point(first,last,same_object):
    if last["protocol"]=="pd_fixed":
        return "fixed_exit"
    if first==last:
        return "identical_refresh" if same_object else "same_point_changed_object"
    if first["nominal_mw"]==last["nominal_mw"]:
        return "new_point_same_watts"
    return "lower_pps" if last["nominal_mw"]<first["nominal_mw"] else "higher_pps"


class Audit:
    def __init__(self,doc):
        anchor=doc["anchor"]
        need(type(anchor) is dict and anchor.get("kind")==doc["kind"],"anchor_kind")
        # Preserve the older complete-transaction parser and all of its checks.
        session.review(anchor)
        cap=anchor["capture"]
        items=cap["events"]
        need(len(items)>=3 and items[-2]["op"]=="exchange" and items[-1]["op"]=="status",
             "anchor_sequence")
        attach,transaction,observation=items[0],items[-2],items[-1]
        self.cable,self.marker=attach["cable_ma"],attach["marker_5a"]
        self.pdp=transaction["pdp_mw"]
        record=transaction["sop_hex"]
        evidence=session.sop.from_hex(record,self.cable,self.marker,self.pdp)
        revision,self.source_role,_,sink_id,source_id=session.role_ids(bytes.fromhex(record))
        need(revision==2 and evidence["protocol"]=="pps","pps_anchor")
        self.capabilities=evidence["source_words"]
        self.point=point("pps",evidence["mv"],evidence["ma"])
        self.word=evidence["request_word"]
        self.anchor_hash=pd.energy_digest(anchor)
        self.capture=cap["capture_id"]
        self.stream=cap["stream"]
        self.sequence=observation["sequence"]
        self.latest=observation["begin_ns"]
        self.sink_ready=transaction["end_ns"]
        need(self.latest>self.sink_ready,"anchor_status_time")
        self.request_at=transaction["request_ns"]
        self.error=doc["uncertainty_ns"]
        self.source_ready=source_origin(doc["source_ready_rx_eop_ns"],self.sink_ready,self.latest)
        self.ids={"source":source_id,"sink":sink_id}
        self.state="ready"
        self.terminal=None
        self.source_interval=None
        self.quiet_tail=None
        self.outcomes=[]
        self.pending=None
        self.previous=None
        self.packets=[]
        self.attempt=0
        self.repeats=0

    def packet(self,row):
        exact(row,COMMON|PACKET,"packet")
        need(row["frame"]=="SOP" and session.valid(row["revision"],2,2) and
             session.valid(row["type_code"],0,31) and session.valid(row["message_id"],0,7) and
             session.valid(row["data_role"],0,1) and type(row["objects"]) is list,"header")
        objects=row["objects"]
        if objects:
            need(row["type_code"]==2 and len(objects)==1,"request_type")
            kind="request"
        else:
            kind=CONTROL.get(row["type_code"])
            need(kind is not None,"unsupported_control")
        sender="sink" if kind=="request" else "source"
        role=self.source_role if sender=="source" else 1-self.source_role
        need(row["power_role"]==sender and row["data_role"]==role,"direction")
        signature={k:row[k] for k in (*PACKET,"attempt")}
        if signature==self.previous:
            # A retransmission never starts another attempt or refreshes a clock.
            self.repeats+=1
            self.packets.append(row)
            return
        need(row["message_id"]==(self.ids[sender]+1)%8,"message_id")
        self.ids[sender]=row["message_id"]
        self.previous=signature
        if kind=="request":
            need(self.state=="ready" and row["attempt"]==self.attempt+1,"request_order")
            candidate=saved_point(objects[0],self.capabilities,self.cable,self.marker,self.pdp)
            self.attempt+=1
            self.pending=candidate
            self.pending_word=int(objects[0],16)
            self.outcomes.append({
                "attempt":self.attempt, "requested":candidate,
                "same_rdo":self.pending_word==self.word,
                "request_to_request_ns":row["at_ns"]-self.request_at,
                "sink_quiet":interval(self.sink_ready,row["at_ns"],self.error),
                "response":None,"ps_rdy":False,"controller_matched":False,
                "observed_change":None,"confirmed_point":None,"lower_nominal":None})
            self.request_at=row["at_ns"]
            self.source_ready=None
            self.state="waiting_response"
            self.packets=[row]
            return
        need(row["attempt"]==self.attempt and self.pending is not None,"response_order")
        item=self.outcomes[-1]
        self.packets.append(row)
        if kind=="ps_rdy":
            need(self.state=="waiting_ready","ps_rdy_order")
            item["ps_rdy"]=True
        else:
            need(self.state=="waiting_response","control_order")
            item["response"]=kind
            if kind=="accept":
                self.state="waiting_ready"
                return
        # WAIT, REJECT and NOT_SUPPORTED do not establish the requested point.
        self.sink_ready=row["at_ns"]
        self.state="waiting_status"

    def status(self,row):
        exact(row,COMMON|STATUS,"status")
        need(self.state=="waiting_status" and row["attempt"]==self.attempt and
             row["receipt_sha256"]==receipt(self.packets),"status_binding")
        item=self.outcomes[-1]
        expected=self.pending if item["ps_rdy"] else self.point
        need(row["vbus_present"] is True and all(type(row[k]) is type(expected[k]) and
             row[k]==expected[k] for k in ("protocol","mv","ma")),"controller_mismatch")
        self.source_ready=source_origin(row["source_ready_rx_eop_ns"],self.sink_ready,row["at_ns"])
        item["controller_matched"]=True
        item["confirmed_point"]=expected
        if item["ps_rdy"]:
            item["observed_change"]=compare_point(self.point,self.pending,item["same_rdo"])
            item["lower_nominal"]=self.pending["nominal_mw"]<self.point["nominal_mw"]
            self.point,self.word=self.pending,self.pending_word
        else:
            item["observed_change"]="old_point_after_negative_response"
            item["lower_nominal"]=False
        self.pending=None
        self.packets=[]
        self.previous=None
        self.state="fixed_exit" if self.point["protocol"]=="pd_fixed" else "ready"

    def stop(self,row):
        op=row["op"]
        need(op in STOP and row["attempt"]==self.attempt,"termination")
        exact(row,COMMON|({"initiator"} if op=="hard_reset" else set()),"end_fields")
        if op=="response_timeout":
            need(self.state=="waiting_response","timeout_phase")
        if op=="transition_timeout":
            need(self.state=="waiting_ready","timeout_phase")
        if op=="hard_reset":
            need(row["initiator"] in ("source","sink","unknown"),"reset_origin")
            if row["initiator"]=="source" and self.state=="ready":
                self.source_interval=interval(self.source_ready,row["at_ns"],self.error,True)
        if self.state=="ready" and op!="capture_gap":
            self.quiet_tail=interval(self.sink_ready,row["at_ns"],self.error)
        self.terminal=op

    def step(self,row):
        need(type(row) is dict and COMMON<=row.keys(),"event")
        need(self.terminal is None,"after_stop")
        need(session.valid(row["sequence"],1) and row["sequence"]==self.sequence+1 and
             session.valid(row["stream"],1) and row["stream"]==self.stream and
             row["capture_id"]==self.capture and row["anchor_sha256"]==self.anchor_hash and
             session.valid(row["attempt"],0,4096),"identity")
        need(session.valid(row["at_ns"],self.latest+1,session.DAY_NS),"clock")
        self.latest,self.sequence=row["at_ns"],row["sequence"]
        op=row["op"]
        if op=="packet":
            self.packet(row)
        elif op=="status":
            self.status(row)
        else:
            self.stop(row)


def initial():
    return {**session.base(),"timer_reference":PROFILE,"format":FORMAT,
            "sink_max_ns":SINK_MAX,"source_range_ns":[SOURCE_MIN,SOURCE_MAX],
            "verified_pps_persistence":None,"source_timeout_cause":None,
            "packets_transmitted":0,"power_policy_changed":False}


def review(doc):
    exact(doc,HEADER.keys()|INPUT,"document")
    need(all(type(doc[k]) is type(v) and doc[k]==v for k,v in HEADER.items()),"profile")
    if doc["kind"]=="template":
        need(doc==blank(),"template")
        return {**initial(),"kind":"template","record_valid":True,
                "attempts":[],"blocked":["no_device_record"]}
    need(doc["kind"] in ("synthetic","observation") and doc["continuous"] is True and
         type(doc["events"]) is list and len(doc["events"])<=4096,"continuity")
    need(doc["uncertainty_ns"] is None or session.valid(doc["uncertainty_ns"],0,session.DAY_NS),
         "precision")
    audit=Audit(doc)
    original=audit.point
    for item in doc["events"]:
        audit.step(item)
    rows=audit.outcomes
    blocked=["synthetic_only" if doc["kind"]=="synthetic" else "manual_review",
             "no_physical_measurement","not_compliance_test"]
    if not audit.terminal and audit.state!="fixed_exit":
        blocked.append("no_terminal_evidence")
    if audit.pending is not None:
        blocked.append(audit.state)
    if audit.terminal=="capture_gap":
        blocked.append("missing_events")
    if any(item["sink_quiet"]["reference"]!="within" for item in rows):
        blocked.append("timing_review")
    if audit.quiet_tail and audit.quiet_tail["reference"]=="above":
        blocked.append("long_silent_tail")
    if audit.source_interval and audit.source_interval["reference"]!="within":
        blocked.append("source_clock_review")
    return {**initial(),"kind":doc["kind"],"record_valid":True,"blocked":blocked,
            "anchor_contract":original,"attempts":rows,"last_stage":audit.state,
            "terminal_event":audit.terminal,"adjacent_retries":audit.repeats,
            "source_reset_interval":audit.source_interval,"sink_quiet_tail":audit.quiet_tail,
            "identical_confirmed":sum(r["observed_change"]=="identical_refresh" for r in rows),
            "identical_within_reference":sum(r["observed_change"]=="identical_refresh" and
                                             r["sink_quiet"]["reference"]=="within" for r in rows),
            "negative_responses":sum(r["response"] in ("wait","reject","not_supported") for r in rows),
            "lower_confirmed":sum(r["lower_nominal"] is True for r in rows),
            "fixed_exit_recorded":audit.state=="fixed_exit"}


def render(data):
    lines=["# 华为 HW-200500C02 的 PPS 重复协商",""]
    if not data["record_valid"]:
        return "\n".join(lines+["记录未通过检查，先前报告失效。",""])
    lines+=[{"template":"尚无本机记录。","synthetic":"本表仅含合成回放。",
             "observation":"脱敏记录的内部一致性已复核，来源仍需人工核实。"}[data["kind"]],"",
            "O80 的 65 W PPS、端口实收、电池充入与持续时间均未知。"
            "只在已建立 PPS 且没有其他业务的片段内，按 USB PD 3.0 v2.0 + ECNs 对照计时。",
            "接收端静默间隔按 10 秒上限对照。供电端另有 12 至 15 秒参考窗口。"
            "没有据此认定保护、断电或任何设备故障。",""]
    if data["attempts"]:
        lines+=["| 尝试 | 所选协议 | 名义上限 W | 静默间隔 ms | 参考范围 | 响应 | PS_RDY | 独立状态匹配 | 变化 |",
                "|---:|---|---:|---:|---|---|---|---|---|"]
        for row in data["attempts"]:
            req=row["requested"]
            quiet=row["sink_quiet"]
            observed={"identical_refresh":"原请求再次确认","old_point_after_negative_response":"保留上一档",
                      "lower_pps":"PPS 降档","higher_pps":"PPS 升档","fixed_exit":"退出到固定 PD",
                      "same_point_changed_object":"同档对象有变","new_point_same_watts":"同功率异档",
                      None:"未确认"}[row["observed_change"]]
            ref={"within":"范围内","unknown_precision":"精度未知","uncertain_boundary":"跨边界",
                 "above":"高于参考值"}[quiet["reference"]]
            lines.append(f'| {row["attempt"]} | {req["protocol"]} | {req["nominal_mw"]/1000:g} | '
                         f'{quiet["elapsed_ns"]/1e6:g} | {ref} | {row["response"] or "—"} | '
                         f'{"有" if row["ps_rdy"] else "无"} | '
                         f'{"是" if row["controller_matched"] else "否"} | {observed} |')
        lines+=["",f'相同请求再次确认 {data["identical_confirmed"]} 次，'
                f'其中静默间隔在参考范围内 {data["identical_within_reference"]} 次。'
                f'相邻重传 {data["adjacent_retries"]} 条。拒绝、等待或不支持共 {data["negative_responses"]} 次。',""]
    if data["kind"]!="template":
        lines+=[f'片段结束记录为 {data["terminal_event"] or "无"}。'
                "重复确认发生在同次连接内，无法代替实测或多次插拔验收。",""]
    lines+=["没有生成或发送设备指令，没有改变充电保护。",""]
    return "\n".join(lines)


def run_file(path,folder,example=False):
    try:
        if path is not None:
            raw=read_bytes(path)
            doc=parse_json(raw)
        elif example:
            if __package__:
                from .pps_refresh_examples import example_record
            else:
                from pps_refresh_examples import example_record
            doc=example_record()
        else:
            doc=blank()
        out=review(doc)
        out["input_sha256"]=digest(raw) if path is not None else pd.energy_digest(doc)
    except (ValueError,KeyError,TypeError,IndexError,OSError,OverflowError,RecursionError) as exc:
        why=str(exc)
        if not re.fullmatch(r"(?:refresh|session|pps|pd|input|energy|charge|json)\.[a-z_0-9]+",why):
            why="refresh.invalid"
        out={**initial(),"record_valid":False,"blocked":[why]}
    publish(folder,"summary",out,render(out))
    return out


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--input",type=Path)
    group.add_argument("--synthetic",action="store_true")
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    folder=args.out or (ROOT/"reports/private/pps-refresh" if args.input else
                        REPORT/"synthetic" if args.synthetic else REPORT)
    if args.input and args.input.resolve() in {(folder/f"summary.{ext}").resolve() for ext in ("md","json")}:
        parser.error("input must be separate")
    out=run_file(args.input,folder,args.synthetic)
    print("PPS offline refresh",out.get("kind","invalid"),"attempts",len(out.get("attempts",[])),
          "device_verified",out["device_verified"])
    return 0 if out["record_valid"] else 2


if __name__=="__main__":
    raise SystemExit(main())
