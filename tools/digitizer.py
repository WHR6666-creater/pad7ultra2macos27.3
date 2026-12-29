"""Descriptor-driven, memory-only HID Digitizers comparison for O80."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from pathlib import Path
import random

if __package__:
    from . import digitizer_descriptor as hid, input_pogo as pogo, input_replay as thp
    from .os_records import digest, parse_json, publish, read_bytes
else:
    import digitizer_descriptor as hid
    import input_pogo as pogo
    import input_replay as thp
    from os_records import digest, parse_json, publish, read_bytes

ROOT=Path(__file__).resolve().parents[1]
REPORT=ROOT/"reports/digitizer"
POGO=ROOT/"fixtures/input/pogo-synthetic.json"
SCREEN,PAD=hid.SCREEN,hid.PAD
check,uint=hid.check,hid.uint
SEED=0x7997f


def snapshot(kind,data):
    check(type(data) is dict and len(data)<=hid.LIMITS[hid.profile(kind)],"point_count")
    for identity,coordinate in data.items():
        check(type(coordinate) is tuple and len(coordinate)==3,"coordinate")
        x,y,pressure=coordinate
        if kind==SCREEN:
            check(uint(identity,20,1) and uint(x,65535) and uint(y,65535) and uint(pressure,0),"screen")
        else:
            check(uint(identity,255) and uint(x,3683) and uint(y,2175) and uint(pressure,65535),"pad")


def screen_state(previous,batch):
    snapshot(SCREEN,previous)
    current={}
    seen=set()
    check(type(batch) is dict and type(batch.get("events")) is list and
          uint(batch.get("active"),10) and len(batch["events"])<=20 and
          uint(batch.get("sequence"),(1<<64)-1,1),"batch")
    w,h=batch.get("width"),batch.get("height")
    check(type(w) is type(h) is int and (w,h) in ((3200,2136),(2136,3200)),"geometry")
    for record in batch["events"]:
        check(type(record) is dict,"logical_point")
        key=record.get("id")
        check(uint(key,20,1) and key not in seen,"identity")
        seen.add(key)
        x,y=record.get("x_absolute"),record.get("y_absolute")
        check(uint(x,65535) and uint(y,65535) and uint(record.get("x"),w-1) and uint(record.get("y"),h-1)
              and x==thp.project(record["x"],1,w,65536) and y==thp.project(record["y"],1,h,65536),
              "absolute")
        value=(x,y,0)
        if record.get("touching") is False:
            check(previous.get(key)==value and record.get("phase")=="up","release")
        else:
            phase="down" if key not in previous else "hold" if value==previous[key] else "move"
            check(record.get("touching") is True and record.get("phase")==phase,"phase")
            current[key]=value
    check(previous.keys()<=seen and len(current)==batch["active"],"incomplete")
    return current


def pad_state(state):
    check(isinstance(state,pogo.State) and uint(state.linked,1) and uint(state.covered,1) and
          uint(state.pad_buttons,3) and type(state.fingers) is tuple and len(state.fingers)<=3,"pad_state")
    check((state.linked and not state.covered) or (not state.fingers and not state.pad_buttons),"inactive")
    current={}
    for p in state.fingers:
        check(type(p) is tuple and len(p)==4 and uint(p[0],255) and p[0] not in current,"pad_slot")
        current[p[0]]=p[1:]
    snapshot(PAD,current)
    return current


def groups(kind,old,now):
    snapshot(kind,old)
    snapshot(kind,now)
    up=[(k,0,*old[k][:2],0) for k in sorted(old.keys()-now.keys())]
    active=[(k,1,*now[k]) for k in sorted(now)]
    if len(up)+len(active)<=hid.LIMITS[kind]:
        return [up+active]
    return [up+[a for a in active if a[0] in old],active]


def encode(layout,old,now,tick,buttons=0):
    kind=layout.kind
    check(uint(tick,65535) and uint(buttons,3 if kind==PAD else 0),"timing_or_buttons")
    width=hid.PACKED[kind]
    packets=[]
    for group in groups(kind,old,now):
        for pos in range(0,max(1,len(group)),width):
            info={"count":len(group) if not pos else 0,"tick":tick}
            if kind==PAD:
                info.update(button1=buttons&1,button2=buttons>>1)
            fields=[info]
            for index in range(pos,pos+width):
                identity,tip,x,y,p=group[index] if index<len(group) else (0,0,0,0,0)
                entry={"id":identity,"tip":tip,"x":x,"y":y}
                if kind==PAD:
                    entry["pressure"]=p
                fields.append(entry)
            packets.append(layout.encode(fields))
    return packets


def decode(layout,packets,previous=None,expected=None):
    """Decode one bounded sample. The outer packet list is supplied by a log."""
    check(type(packets) is list and 1<=len(packets)<=4,"packet_count")
    capacity=hid.PACKED[layout.kind]
    frames=[]
    header=None
    rows=[]
    remaining=0
    for packet in packets:
        top,*slots=layout.decode(packet)
        buttons=top.get("button1",0)+2*top.get("button2",0)
        if header is None:
            header=top["tick"],buttons
        check(header==(top["tick"],buttons),"time_or_buttons")
        if remaining:
            check(not top["count"],"continuation")
        else:
            check(len(frames)<2,"group_count")
            rows=[]
            remaining=top["count"]
        consumed=min(remaining,capacity)
        for slot in slots[:consumed]:
            pos=slot["id"],slot["tip"],slot["x"],slot["y"],slot.get("pressure",0)
            check((layout.kind==PAD or pos[0]) and (pos[1] or not pos[-1]),"slot")
            rows.append(pos)
        check(all(not any(slot.values()) for slot in slots[consumed:]),"unused_slot")
        remaining-=consumed
        if not remaining:
            check(len({p[0] for p in rows})==len(rows) and rows==sorted(rows,key=lambda p:(p[1],p[0])),
                  "group_order")
            frames.append(rows)
    check(not remaining,"truncated_group")
    released=[p for p in frames[0] if not p[1]]
    live=[p for p in frames[-1] if p[1]]
    now={k:(x,y,p) for k,_,x,y,p in live}
    old={k:(x,y,p) for k,_,x,y,p in frames[0]}
    check(groups(layout.kind,old if previous is None else previous,now)==frames,"transition")
    if expected is not None:
        snapshot(layout.kind,expected)
        check(now==expected,"source_snapshot")
    return {"scan_tick":header[0],"buttons":header[1],"groups":len(frames),
            "active":len(live),"count":len(released)+len(live),"points":released+live}


def matrices(seed):
    """All coordinates below are artificial grid contacts, never host events."""
    ten=[[1,2*i,250] for i in range(10)]
    replaced=[[49,2*i,250] for i in range(10)]
    corners=[[0,0,400],[0,75,500],[50,0,600],[50,75,700]]
    yield from ([],corners,corners,[],ten,ten,replaced,ten[:5]+replaced[5:],[],[[1,1,200]],[[1,2,200]],[])
    rng=random.Random(seed)
    for count in range(80):
        cells=rng.sample(range(26*38),count%11)
        yield [[(i//38)*2,(i%38)*2,rng.randrange(200,65536)] for i in cells]
    yield []


def cover_states():
    fixture=parse_json(read_bytes(POGO))
    check(pogo.replay(fixture)["status"]=="evaluated","pogo_fixture")
    logical=pogo.Cover()
    for record in fixture["records"]:
        raw=bytes.fromhex(record.get("frame_hex",""))
        logical.step(raw,event=record["event"])
        yield logical.state,record["event"],raw
    low=(0,0,0,0)
    high=(255,3683,2175,65535)
    mid=(120,2047,2048,500)
    for buttons,fingers in ((1,(low,high,mid)),(2,(high,mid,low)),(3,(high,(1,3,4,2),(2,4,3,1))),
                           (0,((3,256,255,12),(4,1,2,256),(5,0,2,99))),(0,())):
        yield pogo.State(linked=1,pad_buttons=buttons,fingers=fingers),None,b""
    rng=random.Random(SEED)
    for n in range(48):
        contacts=tuple((k,rng.randrange(3684),rng.randrange(2176),rng.randrange(65536))
                       for k in rng.sample(range(256),n%4))
        yield pogo.State(linked=1,pad_buttons=n%4,fingers=contacts),None,b""
    yield pogo.State(covered=1),None,b""


def count_sample(counts,layout,old,now,packets,decoded,tick,buttons):
    check(decoded["active"]==len(now) and decoded["scan_tick"]==tick and
          decoded["buttons"]==buttons and decoded["count"]==len(old.keys()|now.keys()),"count")
    counts["samples"]+=1
    counts["packets"]+=len(packets)
    counts["continuations"]+=len(packets)-decoded["groups"]
    counts["two_groups"]+=int(decoded["groups"]==2)
    counts["released"]+=len(old.keys()-now.keys())
    counts["held_or_moved"]+=len(now.keys()&old.keys())
    counts["new"]+=len(now.keys()-old.keys())
    counts["peak_active"]=max(counts["peak_active"],len(now))
    counts["peak_records"]=max(counts["peak_records"],decoded["count"])
    check(decoded["groups"]==1 or decoded["count"]>hid.LIMITS[layout.kind],"split")


def suite(observer=None):
    result={"kind":"synthetic","status":"host-verified","board":"O80","build":"26C62",
            "device_verified":False,"driver_registered":False,"darwin_hid_live":False,
            "system_input_events":0,"device_io":0,"gesture_verified":False,
            "actual_scan_rate_hz":None,"physical_dimensions_mm":None,
            "pogo_sha256":digest(read_bytes(POGO)),"seed":SEED}
    for kind,name in ((SCREEN,"touchscreen"),(PAD,"touchpad")):
        descriptor=hid.descriptor(kind)
        layout=hid.parse(descriptor)
        feature=layout.encode([{"maximum":hid.LIMITS[kind]}],True)
        if observer:
            observer.profile(layout,descriptor,feature)
        counts=Counter()
        if kind==SCREEN:
            for rotation in thp.ROTATIONS:
                config=thp.Tuning(rotation,100,1,1,125)
                tracker=thp.Tracker(config)
                old={}
                if observer:
                    observer.reset(config)
                for seq,samples in enumerate(matrices(SEED+rotation),1):
                    tick=(65369+seq*83)%65536
                    batch=tracker.frame(seq,samples)
                    now=screen_state(old,batch)
                    packets=encode(layout,old,now,tick)
                    view=decode(layout,packets,old,now)
                    count_sample(counts,layout,old,now,packets,view,tick,0)
                    if observer:
                        observer.screen(seq,samples,tick,batch,packets,view)
                    old=now
                check(not old,"unreleased_contact")
        else:
            old={}
            if observer:
                observer.reset(None)
            for seq,(state,event,raw) in enumerate(cover_states(),1):
                tick=(65435+seq*100)%65536
                now=pad_state(state)
                packets=encode(layout,old,now,tick,state.pad_buttons)
                view=decode(layout,packets,old,now)
                count_sample(counts,layout,old,now,packets,view,tick,state.pad_buttons)
                if observer:
                    observer.pad(seq,state,event,raw,tick,packets,view)
                old=now
            check(not old,"pad_release")
        result[name]={"counts":dict(counts),"layout":asdict(layout),"descriptor_hex":descriptor.hex(),
                      "feature_hex":feature.hex(),"max_active":hid.LIMITS[kind],
                      "descriptor_sha256":digest(descriptor),"descriptor_bytes":len(descriptor)}
    return result


def render(result):
    lines=["# O80 多指报告的离线核对","",
           "使用合成样本及既有键盘盖测试向量。没有设备访问、驱动注册或系统输入。","",
           "| 路径 | 描述符字节 | 每包字节 | 最大接触数 | 样本 | 分包续段 | 两组交替 | 抬起 |",
           "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name,title in (("touchscreen","GT7997F 屏幕"),("touchpad","WN8030 触控板")):
        row=result[name]
        counts=row["counts"]
        lines.append(f'| {title} | {row["descriptor_bytes"]} | {row["layout"]["input_bytes"]} | '
                     f'{row["max_active"]} | {counts["samples"]} | {counts["continuations"]} | '
                     f'{counts["two_groups"]} | {counts["released"]} |')
    return "\n".join(lines+["","两组只用于同一扫描中旧指离开和新指加入超过上限的离线表示。"
                            "分组、物理尺寸、实际刷新率、系统手势和休眠后输入均未上机验证。",""])


if __name__=="__main__":
    publish(REPORT,"summary",{"status":"blocked","device_verified":False},"# 描述符尚未核对\n")
    result=suite()
    publish(REPORT,"summary",result,render(result))
    print("Digitizers",result["touchscreen"]["counts"],result["touchpad"]["counts"])
