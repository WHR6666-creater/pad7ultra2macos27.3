"""Synthetic MT6639, split-resource and anonymous keyboard/mouse replay.

JHR1 is a local test record. Nothing in this module contacts a radio, opens a
serial port, reads firmware or injects input into the host operating system.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from pathlib import Path
import re
import struct
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from drivers.radio.mt6639 import Denied, Radio, require
from tools.acceptance import TARGET
from tools.os_records import digest, parse_json, publish, read_bytes

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "fixtures/radio-native"
REPORT = ROOT / "reports/radio-native"
CORE = ROOT / "fixtures/radio/dual.json"
MAX32, MAX64 = (1 << 32) - 1, (1 << 64) - 1
PROOFS = ("rail", "clk32k", "pcie", "endpoint", "uart_mode", "dma_translation",
          "wake_wifi", "wake_bt", "sleep_contract")
CLIENTS = (None, "wifi", "bt")
DEVICES = (None, "keyboard", "mouse")
PHASES = ("off", "active", "quiescing", "asleep", "waking", "quarantined")
CODES = ("ok", "record.argument", "record.size_or_magic", "record.fields", "record.generation",
         "fault.latched", "stale.ticket", "sleep.raced", "sleep.unconfirmed", "wake.unarmed",
         "resume.unconfirmed", "power.transition", "start.busy", "dma.not_synchronized", "dma.busy",
         "wake.incomplete", "evidence.missing", "start.duplicate", "bt.standalone_unproven",
         "dma.wrong_client", "dma.length", "dma.not_published", "reset.peer_active", "power.peer_active",
         "hid.duplicate", "hid.stale", "hid.packet", "ticket.exhausted", "config.invalid")
OPS = (None, "start", "ready", "stop", "reset", "submit", "complete", "arm", "quiesce",
       "sleep", "wake", "resume", "fault", "timeout", "hid_attach", "hid_report", "hid_detach")
BOOL_FIELDS = {"submit": ("published",), "complete": ("synchronized",),
               "sleep": ("idle", "firmware_owns"), "resume": ("host_owns", "links_ok")}
HID_FIELDS = {"hid_attach": {"client","ticket","device"},
              "hid_report": {"client","ticket","device","session","data_hex"},
              "hid_detach": {"client","ticket","device","session"}}
EVENTS = {**Radio.EVENTS, **HID_FIELDS}
WIRE = struct.Struct("<4sBBBBIIQQ8s")
BAUD = (3_000_000, 4_000_000, 12_000_000)  # published candidates only, no selected board default


def number(v, low=0, high=MAX64):
    return type(v) is int and low <= v <= high


def fields(obj, names, reason):
    require(type(obj) is dict and obj.keys() == set(names), reason)


def uart_issues(stream, pair):
    fields(pair, ("host","peer"), "uart.fields")
    require(number(stream, 1, MAX32), "uart.stream")
    a, b = pair["host"], pair["peer"]
    for row in (a,b):
        fields(row, ("stream","stage","baud","hardware_flow"), "uart.fields")
        require(number(row["stream"], 0, MAX32) and number(row["baud"], 0, MAX32)
                and row["stage"] in ("boot", "declared", "runtime", "unknown")
                and type(row["hardware_flow"]) is bool, "uart.record")
    return (int(a["stream"] != stream or b["stream"] != stream)
            | 2 * int(a["stage"] != "runtime" or b["stage"] != "runtime")
            | 4 * int(a["baud"] != b["baud"] or a["baud"] not in BAUD)
            | 8 * int(not (a["hardware_flow"] and b["hardware_flow"])))


def encode(event, stream, position):
    require(type(event) is dict and type(event.get("op")) is str and
            event["op"] in EVENTS, "record.fields")
    op = event["op"]
    fields(event, {"op", *EVENTS[op]}, "record.fields")
    require(number(stream,1,MAX32) and number(position,1,MAX32), "record.fields")
    client = event.get("client")
    require(client in (CLIENTS[1:] if "client" in event else (None,)), "record.fields")
    ticket = event.get("ticket", 0)
    require(number(ticket,int("ticket" in event)), "record.fields")
    value = event.get("length",event.get("session",0))
    require(number(value,int("session" in event)), "record.fields")
    payload, flags = b"", 0
    if op in HID_FIELDS:
        require(client == "bt" and event["device"] in DEVICES[1:], "record.fields")
        flags = DEVICES.index(event["device"])
        if op == "hid_report":
            size = 16 if flags == 1 else 8
            data = event["data_hex"]
            require(type(data) is str and len(data) == size and re.fullmatch("[0-9a-fA-F]+",data),
                    "record.fields")
            payload = bytes.fromhex(data)
    else:
        for bit, key in enumerate(BOOL_FIELDS.get(op, ())):
            require(type(event[key]) is bool, "record.fields")
            flags |= int(event[key]) << bit
    return WIRE.pack(b"JHR1", OPS.index(op), CLIENTS.index(client), flags, len(payload),
                     stream, position, ticket, value, payload)


def decode(record):
    require(type(record) is bytes and len(record) == WIRE.size and record[:4] == b"JHR1",
            "record.size_or_magic")
    _, opcode, who, flags, count, stream, pos, ticket, value, data = WIRE.unpack(record)
    require(0 < opcode < len(OPS) and who < len(CLIENTS), "record.fields")
    op = OPS[opcode]
    event = {"op": op}
    if "client" in EVENTS[op]:
        event["client"] = CLIENTS[who]
    if "ticket" in EVENTS[op]:
        event["ticket"] = ticket
    if op == "submit":
        event["length"] = value
    if op in HID_FIELDS:
        require(flags in (1,2), "record.fields")
        event["device"] = DEVICES[flags]
        if "session" in EVENTS[op]:
            event["session"] = value
        if op == "hid_report":
            event["data_hex"] = data[:count].hex()
    else:
        for bit, key in enumerate(BOOL_FIELDS.get(op, ())):
            event[key] = bool(flags & (1 << bit))
    # Round-trip verifies reserved bytes, unused operands and all flag ranges.
    require(encode(event, stream, pos) == record, "record.fields")
    return event, stream, pos


def hid_values(data):
    """Anonymous eight-byte keyboard or four-byte relative mouse test subset."""
    if len(data) == 8:
        keys = [k for k in data[2:] if k]
        require(not data[1] and all(0x3a <= k <= 0x45 for k in keys)
                and len(keys) == len(set(keys)), "hid.packet")
        return {"keys": sum(1 << (k - 0x3a) for k in keys), "modifiers": data[0]}, (0,0,0)
    require(len(data) == 4 and data[0] < 32, "hid.packet")
    return {"buttons": data[0]}, struct.unpack("<bbb",data[1:])


class Oracle:
    """Serialized validation with original Python Radio as the control oracle."""
    def __init__(self, cfg, stream, uart):
        self.stream = stream
        self.uart_issues = uart_issues(stream,uart)
        self.radio = Radio(deepcopy(cfg))
        if self.uart_issues:
            self.radio.proofs = self.radio.proofs.difference({"uart_mode"})
        self.position = self.hid_serial = 0
        self.connections = {"keyboard":0, "mouse":0}
        self.held = {"keys":0, "modifiers":0, "buttons":0}

    def snapshot(self):
        return {**self.radio.snapshot(), **self.connections, **self.held,
                "stream":self.stream, "position":self.position, "uart_issues":self.uart_issues,
                "hid_serial":self.hid_serial}

    def _hid(self, event):
        s = self.radio.snapshot()
        require(s["phase"] != "quarantined", "fault.latched")
        require(s["phase"] == "active" and s["starting"] is None, "power.transition")
        require(s["leases"].get("bt") == event["ticket"], "stale.ticket")
        device = event["device"]
        token = self.connections[device]
        if event["op"] == "hid_attach":
            require(not token, "hid.duplicate")
            require(self.hid_serial < MAX64, "ticket.exhausted")
            self.hid_serial += 1
            self.connections[device] = self.hid_serial
            return self.hid_serial, (0,0,0)
        require(token == event["session"], "hid.stale")
        if event["op"] == "hid_detach":
            self.connections[device] = 0
            data = bytes(8 if device == "keyboard" else 4)
        else:
            data = bytes.fromhex(event["data_hex"])
        changes, motion = hid_values(data)
        self.held.update(changes)
        return 0, motion

    def feed(self, record):
        event, stream, position = decode(record)
        require(stream == self.stream and position == self.position + 1, "record.generation")
        before = self.held.copy()
        motion = (0,0,0)
        if event["op"] in HID_FIELDS:
            ticket, motion = self._hid(event)
        else:
            ticket = self.radio.step(**event) or 0
            if (event["op"] in ("quiesce","fault","timeout") or
                    (event["op"] == "stop" and event["client"] == "bt")):
                self.connections = dict.fromkeys(self.connections,0)
                self.held = dict.fromkeys(self.held,0)
        self.position = position
        result = {"ticket":ticket, "dx":motion[0], "dy":motion[1], "wheel":motion[2]}
        for field, old in before.items():
            result[field+"_down"] = self.held[field] & ~old
            result[field+"_up"] = old & ~self.held[field]
        return result


def attempt(oracle, raw):
    before = oracle.snapshot()
    try:
        return "ok", oracle.feed(raw)
    except Denied as error:
        require(oracle.snapshot() == before, "state.changed")
        return str(error), None


def replay(doc, observer=None):
    fields(doc, {"schema_version","kind","target","stream","config","uart","events"}, "document")
    fields(doc["target"], TARGET, "target")
    require(number(doc["schema_version"],1,1) and doc["kind"] == "synthetic" and doc["target"] == TARGET
            and all(type(doc["target"][k]) is type(v) for k,v in TARGET.items()), "target")
    events = doc["events"]
    require(type(events) is list and 0 < len(events) <= 4096, "events")
    oracle = Oracle(doc["config"],doc["stream"],doc["uart"])
    if observer:
        observer.begin(doc,oracle)
    trace = []
    for index, item in enumerate(events,1):
        require(type(item) is dict, "event")
        event = dict(item)
        expected = event.pop("expect","ok")
        require(expected in CODES, "expected")
        raw = encode(event,oracle.stream,oracle.position+1)
        outcome, receipt = attempt(oracle,raw)
        require(outcome == expected, "unexpected.outcome")
        if observer:
            observer.compare(raw,outcome,receipt,oracle)
        snap = oracle.snapshot()
        trace.append(dict(index=index,op=event["op"],outcome=outcome,phase=snap["phase"],
                          holds=snap["shared_holds"],dma=snap["dma"],cycle=snap["cycle"],
                          keyboard=bool(snap["keyboard"]), mouse=bool(snap["mouse"]),
                          pressed=sum((receipt or {}).get(k+"_down",0).bit_count() for k in oracle.held),
                          released=sum((receipt or {}).get(k+"_up",0).bit_count() for k in oracle.held),
                          motion=any((receipt or {}).get(k) for k in ("dx","dy","wheel"))))
    return {"schema_version":1,"kind":"synthetic","record_valid":True,"status":"blocked",
            "device_verified":False, "hardware_commands":0,"uart_issues":oracle.uart_issues,
            "negotiated_o80_baud":None, "wifi_verified":None, "bt_keyboard_verified":None,
            "bt_mouse_verified":None,"wake_verified":None, "trace":trace,
            "rejected":sum(x["outcome"]!="ok" for x in trace),
            "releases":sum(x["released"] for x in trace),
            "blocked":["no_device_evidence","real_dma_translation","uart_runtime","26C62_abi"]}


def render(data):
    if not data["record_valid"]:
        return "# MT6639 离线回放\n\n记录未通过检查，先前结果已失效。\n"
    lines = ["# MT6639 双无线与键鼠", "", "**合成测试。真实 UART 速率、连接、键鼠及唤醒情况均未知。**", "",
             f'共 {len(data["trace"])} 步，按预期拒绝 {data["rejected"]} 步，共释放 '
             f'{data["releases"]} 个按键、修饰键或鼠标按钮。没有运行设备命令。', "",
             "| 步 | 事件 | 结果 | 阶段 | 共享占用 | DMA 票 | 按下 | 释放 |",
             "|---:|---|---|---|---:|---:|---:|---:|"]
    for r in data["trace"]:
        lines.append(f'| {r["index"]} | {r["op"]} | {r["outcome"]} | {r["phase"]} | '
                     f'{r["holds"]} | {r["dma"] or "—"} | {r["pressed"]} | {r["released"]} |')
    return "\n".join(lines+[""])


def run_file(path, out):
    try:
        raw = read_bytes(path)
        report = replay(parse_json(raw))
        report["input_sha256"] = digest(raw)
    except (ValueError,KeyError,TypeError,RecursionError,OverflowError,OSError) as exc:
        reason = str(exc) if isinstance(exc,Denied) and re.fullmatch("[a-z_.]+",str(exc)) else "record.invalid"
        report = {"record_valid":False,"status":"blocked","device_verified":False,"blocked":[reason]}
    publish(out,"summary",report,render(report))
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input",type=Path,default=FIX/"dual-hid.json")
    ap.add_argument("--out",type=Path,default=REPORT)
    args = ap.parse_args()
    result = run_file(args.input,args.out)
    print("MT6639 synthetic events",len(result.get("trace",[])),"device_verified",False)
    return 0 if result["record_valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
