"""Host C differential checks. No firmware, controller, kernel or radio hooks."""
from collections import Counter
from copy import deepcopy
import ctypes as ct
import os
from pathlib import Path
import random
import shutil
import subprocess

if __package__:
    from . import radio_native as r, input_analyze
else:
    import radio_native as r
    import input_analyze

ROOT = r.ROOT
BUILD = ROOT/"build/radio-native"
SOURCE = "drivers/radio/JinghuRadio.c"
TARGETS = ("arm64-apple-darwin","arm64e-apple-darwin")
U,V,B,I,P = ct.c_uint32, ct.c_uint64, ct.c_uint8, ct.c_int32, ct.POINTER
SEED = 0x6639080


def fields(names, typ=U):
    return [(key,typ) for key in names.split()]


class Region(ct.Structure):
    _fields_ = fields("pa bus size",V)+fields("bank wifi_owner exclusive")


class Uart(ct.Structure):
    _fields_ = fields("host_stream peer_stream host_runtime peer_runtime host_baud peer_baud host_flow peer_flow")


class Config(ct.Structure):
    _fields_ = fields("stream proofs")+[("ranges",Region*3),("uart",Uart)]


class State(ct.Structure):
    _fields_ = fields("capacity serial wifi bt dma cycle hid_serial keyboard mouse",V)+fields(
        "stream proofs uart_issues position phase pending armed keys modifiers buttons")

    def public(self):
        return dict(phase=r.PHASES[self.phase], starting=r.CLIENTS[self.pending],
                    leases={k:getattr(self,k) for k in r.CLIENTS[1:] if getattr(self,k)},
                    shared_holds=int(bool(self.wifi))+int(bool(self.bt)),
                    armed=sorted(k for i,k in enumerate(r.CLIENTS[1:],1) if i&self.armed),
                    dma=self.dma or None,cycle=self.cycle or None,
                    **{k:getattr(self,k) for k in ("serial","stream","uart_issues","position","hid_serial",
                                                 "keyboard","mouse","keys","modifiers","buttons")})


class Event(ct.Structure):
    _fields_ = fields("ticket value",V)+fields("stream position op client flags used")+[("data",B*8)]


class Receipt(ct.Structure):
    _fields_ = fields("ticket",V)+fields("keys_down keys_up modifiers_down modifiers_up buttons_down buttons_up")+fields(
        "dx dy wheel",I)


def check(ok, why):
    if not ok:
        raise AssertionError(why)


def env():
    return dict(os.environ,TMP=str(BUILD),TEMP=str(BUILD),TMPDIR=str(BUILD))


def compile_host():
    BUILD.mkdir(parents=True,exist_ok=True)
    if os.name=="nt":
        command=r"""@echo off
setlocal
where cl.exe >nul 2>&1
if errorlevel 1 (
  call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
  if errorlevel 1 exit /b 1
)
cl.exe /nologo /std:c11 /W4 /WX /O2 /LD ..\..\drivers\radio\JinghuRadio.c /link /OUT:radio.dll /EXPORT:jh_radio_uart_issues /EXPORT:jh_radio_init /EXPORT:jh_radio_decode /EXPORT:jh_radio_step
exit /b %ERRORLEVEL%
"""
        (BUILD/"compile.cmd").write_text(command,"ascii")
        args=["cmd.exe","/d","/c","compile.cmd"]
        path=BUILD/"radio.dll"
    else:
        path=BUILD/"radio.so"
        args=["cc","-std=c11","-Wall","-Wextra","-Wconversion","-Werror","-O2",
              "-fPIC","-shared",str(ROOT/SOURCE),"-o",str(path)]
    subprocess.run(args,cwd=BUILD,check=True,env=env(),timeout=90)
    lib=ct.CDLL(str(path))
    lib.jh_radio_init.argtypes=(P(Config),P(State))
    lib.jh_radio_uart_issues.argtypes=(U,P(Uart))
    lib.jh_radio_uart_issues.restype=U
    lib.jh_radio_decode.argtypes=(P(B),U,P(Event))
    lib.jh_radio_step.argtypes=(P(State),P(B),U,P(Receipt))
    return lib


def analyse():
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
                        "--warnings-as-errors=*",SOURCE,"--","-std=c11","-target",target,
                        "-ffreestanding","-nostdinc","-Ibuild/radio-native/headers",
                        "-Wall","-Wextra","-Wconversion","-Werror"],
                       cwd=ROOT,env=env(),check=True,timeout=90)


def cfg(doc):
    raw,stream=doc["config"],doc["stream"]
    pair=doc["uart"]
    a,b=pair["host"],pair["peer"]
    uart=Uart(a["stream"],b["stream"],int(a["stage"]=="runtime"),int(b["stage"]=="runtime"),
              a["baud"],b["baud"],a["hardware_flow"],b["hardware_flow"])
    leases=[]
    for role in ("descriptor","payload","emi"):
        item=raw["dma"][role]
        leases.append(Region(item["pa"],item["bus"],item["size"],
                             {"Bank0":0,"Bank1":1}.get(item["bank"],2),
                             item["owner"]=="wifi",item["lease"]=="exclusive-resolved"))
    proofs=sum(1<<r.PROOFS.index(k) for k in raw["proofs"])
    return Config(stream,proofs,(Region*3)(*leases),uart)


def oracle(doc):
    return r.Oracle(doc["config"],doc["stream"],doc["uart"])


class Mirror:
    def __init__(self,lib):
        self.lib=lib
        self.state=State()
        self.results=Counter()

    def begin(self,doc,model):
        conf=cfg(doc)
        status=self.lib.jh_radio_init(conf,self.state)
        check(status==0 and model.snapshot()==self.state.public(),"initial state")
        check(self.state.capacity==model.radio.capacity and
              self.state.proofs==sum(1<<r.PROOFS.index(k) for k in model.radio.proofs),"configuration")

    def compare(self,raw,outcome,receipt,model):
        data=(B*len(raw)).from_buffer_copy(raw)
        previous=bytes(self.state)
        out=Receipt()
        ct.memset(ct.byref(out),0x7f,ct.sizeof(out))
        code=self.lib.jh_radio_step(self.state,data,len(data),out)
        check(bytes(data)==raw,"input mutation")
        check(r.CODES[code]==outcome,("disposition",r.CODES[code],outcome))
        actual={k:getattr(out,k) for k,_ in Receipt._fields_}
        if outcome!="ok":
            check(not any(actual.values()) and previous==bytes(self.state),"rejection mutated state")
        else:
            check(actual==receipt,("receipt",actual,receipt))
        check(model.snapshot()==self.state.public(),("radio state",model.snapshot(),self.state.public()))
        self.results[outcome]+=1

    def feed(self,model,raw):
        outcome,receipt=r.attempt(model,raw)
        self.compare(raw,outcome,receipt,model)
        return outcome


def decode_one(lib,raw):
    data=(B*len(raw)).from_buffer_copy(raw)
    event=Event()
    ct.memset(ct.byref(event),0x7f,ct.sizeof(event))
    status=lib.jh_radio_decode(data,len(data),event)
    check(bytes(data)==raw,"decode changed input")
    try:
        r.decode(raw)
    except r.Denied as e:
        check(r.CODES[status]==str(e) and not any(bytes(event)),("decode rejection",status,str(e)))
        return "rejected"
    check(status==0,"valid record rejected")
    rebuilt=r.WIRE.pack(b"JHR1",event.op,event.client,event.flags,event.used,event.stream,event.position,
                        event.ticket,event.value,bytes(event.data))
    check(rebuilt==raw,"decode layout")
    return "decoded"


def check_decoder(lib,doc):
    counts=Counter()
    for n,item in enumerate(doc["events"],1):
        event={k:v for k,v in item.items() if k!="expect"}
        raw=r.encode(event,doc["stream"],n)
        counts[decode_one(lib,raw)]+=1
        for size in range(40):
            counts[decode_one(lib,raw[:size])]+=1
        counts[decode_one(lib,raw+b"\0")]+=1
        for bit in range(320):
            data=bytearray(raw)
            data[bit//8]^=1<<(bit%8)
            counts[decode_one(lib,bytes(data))]+=1
    return dict(counts)


def check_ownership(lib,doc):
    verdicts=Counter()
    for role in ("descriptor","payload","emi"):
        for mutation in ({"size":0},{"bank":"Bank2"},{"owner":"bt"},{"lease":"reusable"},
                         {"bus":2**32-1},{"pa":r.MAX64},{"pa":65535},{"bus":1048577},
                         {"bus":2**32-16384},{"pa":r.MAX64-16384}):
            case=deepcopy(doc)
            case["config"]["dma"][role].update(mutation)
            out=State()
            status=lib.jh_radio_init(cfg(case),out)
            try:
                oracle(case)
            except r.Denied:
                check(status==28 and not any(bytes(out)),"DMA should be denied")
                verdicts["denied"]+=1
            else:
                check(status==0,"valid lease denied")
                verdicts["accepted"]+=1
    return dict(verdicts)


def check_uart(lib,doc):
    counts=Counter()
    for a in (*r.BAUD,0,115200):
        for b in (*r.BAUD,0,115200):
            for mask in range(16):
                case=deepcopy(doc)
                case["uart"]["host"].update(baud=a,hardware_flow=not bool(mask&1))
                case["uart"]["peer"].update(baud=b,hardware_flow=not bool(mask&2),
                    stream=999 if mask&4 else doc["stream"],stage="declared" if mask&8 else "runtime")
                config=cfg(case)
                model=oracle(case)
                flags=lib.jh_radio_uart_issues(config.stream,config.uart)
                check(flags==model.uart_issues,"UART issue flags")
                check((flags==0)==(not mask and a==b and a in r.BAUD),"UART independent classification")
                mirror=Mirror(lib)
                mirror.begin(case,model)
                for operation in ({"op":"start","client":"wifi"},{"op":"ready","client":"wifi","ticket":1},
                                  {"op":"start","client":"bt"}):
                    status=mirror.feed(model,r.encode(operation,model.stream,model.position+1))
                check(status==("evidence.missing" if flags else "ok"),"UART grant")
                counts[status]+=1
    return dict(counts)


def state_grid(lib,doc):
    # Exercise the same event after independently reconstructing 13 contexts.
    checks=Counter()
    for size in (0,2,4,5,7,12,15,28,29,32,41,44,61):
        base=oracle(doc)
        mirror=Mirror(lib)
        mirror.begin(doc,base)
        for item in doc["events"][:size]:
            e={k:v for k,v in item.items() if k!="expect"}
            mirror.feed(base,r.encode(e,base.stream,base.position+1))
        prefix=bytes(mirror.state)
        extra=[{"op":"fault"}, {"op":"timeout","ticket":1}, {"op":"timeout","ticket":3},
               {"op":"timeout","ticket":4},{"op":"arm","client":"bt","ticket":2},
               {"op":"submit","client":"bt","ticket":2,"published":True,"length":32},
               {"op":"submit","client":"wifi","ticket":1,"published":False,"length":64},
               {"op":"start","client":"wifi"},{"op":"sleep","ticket":4,"idle":False,"firmware_owns":True},
               {"op":"hid_report","client":"bt","ticket":2,"session":1,"device":"keyboard",
                "data_hex":"00003a3a00000000"},
               {"op":"hid_report","client":"bt","ticket":2,"session":2,"device":"mouse",
                "data_hex":"20000000"}]
        for item in [*doc["events"],*extra]:
            model=oracle(doc)
            for prev in doc["events"][:size]:
                e={k:v for k,v in prev.items() if k!="expect"}
                r.attempt(model,r.encode(e,model.stream,model.position+1))
            mirror.state=State.from_buffer_copy(prefix)
            event={k:v for k,v in item.items() if k!="expect"}
            outcome=mirror.feed(model,r.encode(event,model.stream,model.position+1))
            checks[outcome]+=1
    return dict(checks)


def extra_records(lib,doc):
    rng=random.Random(SEED)
    mirror=Mirror(lib)
    model=oracle(doc)
    mirror.begin(doc,model)
    for item in doc["events"][:9]:
        event={k:v for k,v in item.items() if k!="expect"}
        mirror.feed(model,r.encode(event,model.stream,model.position+1))
    for _ in range(1024):
        mouse=rng.getrandbits(1)
        if mouse:
            data=bytes([rng.randrange(34),rng.randrange(256),rng.randrange(256),rng.randrange(256)])
        else:
            keys=rng.sample(range(0x3a,0x46),rng.randrange(7))
            data=bytes([rng.randrange(256),0,*keys]).ljust(8,b"\0")
        event=dict(op="hid_report",client="bt",ticket=2,session=1+mouse,device=r.DEVICES[1+mouse],
                   data_hex=data.hex())
        raw=r.encode(event,model.stream,model.position+1)
        verdict=mirror.feed(model,raw)
        if verdict=="ok":
            check(mirror.feed(model,raw)=="record.generation","stale raw")
    stale=r.encode({"op":"fault"},model.stream+1,model.position+1)
    check(mirror.feed(model,stale)=="record.generation","wrong stream")
    return dict(mirror.results)


def hard_bounds(lib,doc):
    state=State()
    check(lib.jh_radio_init(None,state)==28 and lib.jh_radio_init(cfg(doc),None)==1,"init null")
    check(lib.jh_radio_uart_issues(1,None)==15,"null UART")
    check(lib.jh_radio_decode(None,40,Event())==2 and lib.jh_radio_decode(None,0,None)==1,"decode null")
    check(lib.jh_radio_step(None,None,0,Receipt())==1 and lib.jh_radio_step(None,None,0,None)==1,"step null")
    check(lib.jh_radio_init(cfg(doc),state)==0,"setup")
    for field,code in (("serial",27),("position",4)):
        previous=State.from_buffer_copy(bytes(state))
        setattr(previous,field,r.MAX64 if field=="serial" else r.MAX32)
        before=bytes(previous)
        payload=r.encode({"op":"start","client":"wifi"},state.stream,1)
        out=Receipt()
        status=lib.jh_radio_step(previous,(B*40).from_buffer_copy(payload),40,out)
        check(status==code and bytes(previous)==before and not any(bytes(out)),"counter wrap")


def main():
    r.publish(r.REPORT,"native",{"status":"blocked","device_verified":False},"# 无线原生对照尚未完成\n")
    lib=compile_host()
    raw=r.read_bytes(r.FIX/"dual-hid.json")
    doc=r.parse_json(raw)
    mirror=Mirror(lib)
    combined=r.replay(doc,mirror)
    legacy=r.parse_json(r.read_bytes(r.CORE))
    first=r.replay({**doc,**legacy},mirror)
    hard_bounds(lib,doc)
    stats={"fixture_steps":len(combined["trace"]),"legacy_steps":len(first["trace"]),
           "decoder":check_decoder(lib,doc),"ownership":check_ownership(lib,doc),
           "uart":check_uart(lib,doc),"state_pairs":state_grid(lib,doc),
           "random_hid":extra_records(lib,doc)}
    analyse()
    report={"status":"host-verified","kind":"synthetic","device_verified":False,"hardware_commands":0,
            "checks":stats,"seed":SEED,"targets_static_only":list(TARGETS),
            "sources":{k:r.digest((ROOT/k).read_bytes()) for k in (SOURCE,SOURCE[:-1]+"h")},
            "fixture_sha256":r.digest(raw),"legacy_sha256":r.digest(r.CORE.read_bytes())}
    lines=["# MT6639 主机原生对照","","C 与 Python 使用同一批合成事件。接收与预期拒绝均逐步核对。","",
           "| 检查 | 数量 |","|---|---:|"]
    for key,v in stats.items():
        lines.append(f"| {key} | {sum(v.values()) if isinstance(v,dict) else v} |")
    lines+=["","另核对空指针、序号与票号溢出。arm64 和 arm64e 只做静态分析，没有 Apple SDK 或设备访问。",""]
    r.publish(r.REPORT,"native",report,"\n".join(lines))
    print("radio synthetic checks",{k:sum(v.values()) if isinstance(v,dict) else v for k,v in stats.items()})


if __name__=="__main__":
    main()
