"""Direct C vs Python comparison over saved synthetic PD transactions only."""
from collections import Counter
from copy import deepcopy
import ctypes as ct
import os
from pathlib import Path
import shutil
import subprocess

if __package__:
    from . import charge_native, input_analyze, pd_session as p
else:
    import charge_native
    import input_analyze
    import pd_session as p

ROOT = p.ROOT
BUILD = ROOT/"build/pd-session"
SOURCES = tuple("drivers/power/Jinghu"+key+".c" for key in ("Pps","Charge","PdCapture","PdSession"))
TARGETS = ("arm64-apple-darwin","arm64e-apple-darwin")
U,V,I,B,P = ct.c_uint32,ct.c_uint64,ct.c_int32,ct.c_uint8,ct.POINTER


def fields(names,t=U):
    return [(k,t) for k in names.split()]


class Item(ct.Structure):
    _fields_ = fields("begin_ns request_ns accept_ns end_ns",V) + fields(
        "stream sequence op generation cable_ma marker_5a pdp_mw kind mv ma usb_mw") + [("battery_mw",I)]


class State(ct.Structure):
    _fields_ = [("charge",charge_native.State),("end_ns",V)] + fields(
        "stream sequence generation has_ids revision source_role last_source last_sink status_seen ended fault")


def check(ok,phrase):
    if not ok:
        raise AssertionError(phrase)


def env():
    return dict(os.environ,TMP=str(BUILD),TEMP=str(BUILD),TMPDIR=str(BUILD))


def build():
    BUILD.mkdir(parents=True,exist_ok=True)
    if os.name=="nt":
        cmd=r"""@echo off
setlocal
where cl.exe >nul 2>&1
if errorlevel 1 (
  call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
  if errorlevel 1 exit /b 1
)
cl.exe /nologo /std:c11 /W4 /WX /O2 /LD ..\..\drivers\power\JinghuPps.c ..\..\drivers\power\JinghuCharge.c ..\..\drivers\power\JinghuPdCapture.c ..\..\drivers\power\JinghuPdSession.c /link /OUT:session.dll /EXPORT:jh_pd_session_step /EXPORT:jh_fixed5_overlap
exit /b %ERRORLEVEL%
"""
        (BUILD/"compile.cmd").write_text(cmd,"ascii")
        command=["cmd.exe","/d","/c","compile.cmd"]
        path=BUILD/"session.dll"
    else:
        path=BUILD/"session.so"
        command=["cc","-std=c11","-O2","-fPIC","-shared","-Wall","-Wextra","-Wconversion","-Werror",
                 *(str(ROOT/k) for k in SOURCES),"-o",str(path)]
    subprocess.run(command,cwd=BUILD,env=env(),check=True,timeout=90)
    lib=ct.CDLL(str(path))
    lib.jh_pd_session_step.argtypes=(P(State),P(Item),P(B),U)
    lib.jh_fixed5_overlap.argtypes=(U,U,U,U)
    lib.jh_fixed5_overlap.restype=U
    return lib


def analyze():
    binary=shutil.which("clang-tidy")
    if not binary and os.name=="nt":
        binary=str(Path(os.environ["ProgramFiles"])/
                   "Microsoft Visual Studio/2022/Community/VC/Tools/Llvm/x64/bin/clang-tidy.exe")
    if not binary:
        raise FileNotFoundError("clang-tidy")
    inc=BUILD/"headers"
    inc.mkdir(parents=True,exist_ok=True)
    (inc/"stdint.h").write_text(input_analyze.SHIM,"ascii")
    (inc/"stddef.h").write_text("#define NULL ((void*)0)\n","ascii")
    for target in TARGETS:
        subprocess.run([binary,"--quiet","--config={}","--checks="+input_analyze.CHECKS,
                        "--warnings-as-errors=*",*SOURCES,"--","-std=c11","-target",target,
                        "-ffreestanding","-nostdinc","-Ibuild/pd-session/headers",
                        "-Wall","-Wextra","-Wconversion","-Werror"],
                       cwd=ROOT,env=env(),check=True,timeout=90)


def as_item(event):
    v=Item()
    for key,_ in Item._fields_:
        if key in event and key!="op":
            setattr(v,key,event[key])
    v.op=p.OPS.index(event["op"])
    v.end_ns=event.get("end_ns",v.begin_ns)
    v.kind=p.PROTOCOLS.index(event.get("protocol"))
    v.usb_mw=event.get("usb_input_mW",0)
    v.battery_mw=event.get("battery_mW",0)
    return v


def apply(lib,state,item,raw):
    data=(B*len(raw)).from_buffer_copy(raw) if raw else None
    before=bytes(item)
    code=lib.jh_pd_session_step(state,item,data,len(raw))
    check(bytes(item)==before and (not raw or raw==bytes(data)),"mutation")
    if code:
        invalid(state,code)
    return code


def invalid(state,code):
    charge=state.charge
    check(state.ended and state.fault==code and charge.phase==charge_native.FAULT and
          not any((charge.observed_mw,charge.sample_valid,charge.battery_mw,charge.usb_mw,
                   charge.kind,charge.mv,charge.ma,charge.count,state.status_seen)),"stale contract")


def compare_state(model,state):
    charge=state.charge
    check((model.stream,model.order,model.last,model.generation,model.phase,model.ended,model.protected)==
          (state.stream,state.sequence,state.end_ns,state.generation,p.PHASES[charge.phase],
           state.ended,charge.protection_latched),"session state")
    if model.active:
        active=model.active
        check((charge.kind,charge.mv,charge.ma,charge.observed_mw,state.status_seen)==
              (p.PROTOCOLS.index(active["protocol"]),active["mv"],active["ma"],active["nominal_mw"],
               active["controller_status_ns"] is not None),"point")
    else:
        check(not any((charge.observed_mw,charge.kind,charge.mv,charge.ma,charge.count,state.status_seen)),
              "point not cleared")
    check((charge.sample_valid,charge.usb_mw,charge.battery_mw)==
          (model.meter is not None,*(model.meter or (0,0))),"meter drift")
    check(bool(state.has_ids)==(model.previous_ids is not None),"message continuity")
    if model.previous_ids is not None:
        check((state.revision,state.source_role,state.last_source,state.last_sink)==model.previous_ids,
              "message identity")


class Observer:
    def __init__(self,lib):
        self.lib=lib
        self.state=State()
        self.steps=0

    def compare(self,model,event):
        item=as_item(event)
        blob=bytes.fromhex(event.get("sop_hex",""))
        code=apply(self.lib,self.state,item,blob)
        check(code==0,(code,event["op"],event["sequence"]))
        compare_state(model,self.state)
        self.steps+=1


def one_change(lib,original,pre,ev,counts):
    model=deepcopy(original)
    state=State.from_buffer_copy(pre)
    try:
        model.step(ev)
        accepted=True
    except ValueError:
        accepted=False
    actual=apply(lib,state,as_item(ev),bytes.fromhex(ev.get("sop_hex","")))
    check((actual==0)==accepted,("disagreement",ev["op"],ev["sequence"],actual))
    if accepted:
        compare_state(model,state)
    else:
        check(apply(lib,state,as_item(ev),bytes.fromhex(ev.get("sop_hex","")))==10,"fault latch")
    counts["accepted" if accepted else "rejected"]+=1


def mutations(lib,doc):
    capture=doc["capture"]
    mirror=Observer(lib)
    model=p.Session(capture)
    frames,changes=Counter(),Counter()
    for event in capture["events"]:
        old=bytes(mirror.state)
        for key,value in (("sequence",event["sequence"]+1),("stream",0)):
            one_change(lib,model,old,{**event,key:value},changes)
        op=event["op"]
        if op=="exchange":
            blob=bytes.fromhex(event["sop_hex"])
            for size in range(len(blob)):
                one_change(lib,model,old,{**event,"sop_hex":blob[:size].hex()},frames)
            for bit in range(len(blob)*8):
                b=bytearray(blob)
                b[bit//8]^=1<<(bit%8)
                one_change(lib,model,old,{**event,"sop_hex":bytes(b).hex()},frames)
            for key,value in (("generation",0),("pdp_mw",1),("accept_ns",event["request_ns"])):
                one_change(lib,model,old,{**event,key:value},changes)
        if op=="status":
            for key,value in (("mv",12001),("ma",5000),("generation",0)):
                one_change(lib,model,old,{**event,key:value},changes)
        if op=="meter":
            for key,value in (("end_ns",event["begin_ns"]),("generation",0),("usb_input_mW",100000),
                              ("battery_mW",100000),("end_ns",event["end_ns"]+1)):
                one_change(lib,model,old,{**event,key:value},changes)
        model.step(event)
        mirror.compare(model,event)
    return {"sop_variants":dict(frames),"timeline_variants":dict(changes)}


def matrix_checks(lib,doc):
    original=doc["capture"]["events"][:5]
    matrix=p.parse_json(p.read_bytes(p.sop.SOURCE))
    p.sop.inspect(matrix)
    for case in matrix["cases"]:
        row=deepcopy(doc)
        sample=deepcopy(original)
        row["capture"]["events"]=sample
        sample[0].update(cable_ma=case["cable_ma"],marker_5a=case["marker_5a"])
        sample[1].update(sop_hex=case["trace_hex"],pdp_mw=case["pdp_mw"])
        sample[2].update(protocol=case["protocol"],mv=case["mv"],ma=case["ma"])
        for item in sample[2:]:
            item["exchange_sha256"]=p.digest(bytes.fromhex(case["trace_hex"]))
        result=p.review(row,Observer(lib))
        check(result["contracts"][0]["meter_duration_ms"]==300,"matrix sample")
    return len(matrix["cases"])


def boundary(lib,doc):
    state=State()
    fn=lib.jh_pd_session_step
    check(fn(None,None,None,0)==1 and fn(state,None,None,0)==1, "null")
    invalid(state,1)
    evt=doc["capture"]["events"]
    live=State()
    for item in evt[:5]:
        check(not apply(lib,live,as_item(item),bytes.fromhex(item.get("sop_hex",""))),"setup")
    # A protection stamp with broken order is still fail-closed.
    trip=Item(stream=live.stream,sequence=live.sequence+2,op=p.OPS.index("protection"))
    check(apply(lib,live,trip,b"")==2 and live.charge.protection_latched,"protection lost")
    for field in ("kind","generation","accept_ns","mv","ma","battery_mw","usb_mw"):
        ev=as_item(evt[0])
        setattr(ev,field,1)
        check(apply(lib,State(),ev,b"")==4,"foreign field")
    source=int(p.charge_paths.load_matrix()["source_words"][0],16)
    check(lib.jh_fixed5_overlap(source,p.STATIC_SINK,p.WOA_MAX_MV,p.WOA_MAX_MA)==p.static_overlap()["ma"],
          "static overlap")


def main():
    p.publish(p.REPORT,"native",{"status":"blocked","device_verified":False},"# 原生会话检查未完成\n")
    lib=build()
    blob=p.read_bytes(p.FIX/"synthetic.json")
    doc=p.parse_json(blob)
    mirror=Observer(lib)
    full=p.review(doc,mirror)
    check(full==p.review(doc),"different summary")
    stats=mutations(lib,doc)
    points=matrix_checks(lib,doc)
    boundary(lib,doc)
    analyze()
    report={"status":"host-verified","device_verified":False,"kind":"synthetic","hardware_commands":0,
            "events":mirror.steps,"contracts":len(full["contracts"]),"profiles":points,
            "fixture_sha256":p.digest(blob),"targets_static_only":list(TARGETS), **stats,
            "sources":{s:p.digest((ROOT/s).read_bytes()) for c in SOURCES for s in [c,c[:-1]+"h"]}}
    lines=["# PD 会话原生对照","","仅处理合成数据，实机仍未验证。","",
           f'共 {mirror.steps} 个时序事件、{len(full["contracts"])} 次完整协商及 {points} 个独立对照点。',""]
    for key,label in (("sop_variants","存档 SOP 片段"),("timeline_variants","时序与测量")):
        counts=stats[key]
        lines.append(f'- {label}逐项改动 {sum(counts.values())} 组，其中 {counts.get("rejected",0)} 组按预期拒绝。')
    lines+=["","核对 C 与 Python 各步状态，另查错误后证据清除、旧状态失效及保护锁定。"
            "两个 Apple 目标只做静态检查。没有设备命令，也未链接 Apple SDK。",""]
    p.publish(p.REPORT,"native",report,"\n".join(lines))
    print("PD session",mirror.steps,"events",points,"profiles",stats)


if __name__=="__main__":
    main()
