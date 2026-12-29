"""Offline, deterministic MT6639 event replay for synthetic traces only."""
import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from drivers.radio.mt6639 import Denied, Radio, require
from tools.os_records import parse_json, publish, read_bytes


def replay(doc):
    require(isinstance(doc, dict) and set(doc) == {"config", "events"}, "input.fields")
    radio = Radio(doc["config"])
    events, trace = doc["events"], []
    require(isinstance(events, list) and 0 < len(events) <= 2048, "input.events")
    for index, event in enumerate(events):
        require(isinstance(event, dict) and isinstance(event.get("op"), str)
                and event["op"] in Radio.EVENTS, "input.op")
        args = dict(event)
        expected, op = args.pop("expect", "ok"), args.pop("op")
        before = radio.snapshot()
        ticket, verdict = None, "ok"
        try:
            ticket = radio.step(op, **args)
        except Denied as error:
            require(before == radio.snapshot(), "rejected_event_mutated_state")
            verdict = str(error)
        require(verdict == expected, f"unexpected.event_{index}.{verdict}")
        trace.append({"op": op, "verdict": verdict, "ticket": ticket, **radio.snapshot()})
    return {"kind": "synthetic", "level": "host-verified", "trace": trace,
            "rejected": sum(row["verdict"] != "ok" for row in trace), "device_verified": False,
            "blocked": ["O80 供电与唤醒时序", "UART 运行模式", "动态 DMA 区域归属与地址转换",
                        "26C62 驱动 ABI"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("fixtures/radio/dual.json"))
    parser.add_argument("--out", type=Path, default=Path("reports/radio"))
    args = parser.parse_args()
    try:
        result = replay(parse_json(read_bytes(args.input)))
    except (ValueError, OSError, TypeError, RecursionError) as error:
        result = {"device_verified": False, "level": "implemented",
                  "blocked": [str(error) if isinstance(error, Denied) else "bad.input"]}
    lines = ["# MT6639 双无线离线重放", "", "仅接受合成事件，无硬件访问。结果为 " + result["level"] + "。", "",
             "| 事件 | 结果 | 阶段 | 共享占用 | DMA 票号 |", "| --- | --- | --- | ---: | --- |"]
    for row in result.get("trace", []):
        lines.append(f"| {row['op']} | {row['verdict']} | {row['phase']} | {row['shared_holds']} | {row['dma'] or '—'} |")
    lines += ["", "仍需核验 " + "、".join(result["blocked"]) + "。"]
    publish(args.out, "replay", result, "\n".join(lines) + "\n")
    print(result["level"], len(result.get("trace", [])), "events,", result.get("rejected", 0), "denied")
    return 0 if "trace" in result else 2


if __name__ == "__main__":
    raise SystemExit(main())
