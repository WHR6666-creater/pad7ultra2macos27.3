"""Host-only ABI exercise; accepts a typed whole-board library via run(lib)."""
from __future__ import annotations

from collections import Counter
import ctypes as ct
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if __package__:
    from . import digitizer as d, input_native as abi, input_pogo_native as pogo, input_analyze as analyze
else:
    import digitizer as d
    import input_native as abi
    import input_pogo_native as pogo
    import input_analyze as analyze

U,B,Q,P=ct.c_uint32,ct.c_uint8,ct.c_uint64,ct.POINTER
SOURCES=("JinghuDigitizer","JinghuHid","JinghuThp","JinghuPogo")
TARGETS=("arm64-apple-darwin","arm64e-apple-darwin")


class Contact(ct.Structure):
    _fields_=abi.fields("id touching x y pressure")


class State(ct.Structure):
    _fields_=[("sequence",Q)]+abi.fields("kind count buttons")+[("active",Contact*10)]


class Packets(ct.Structure):
    _fields_=[("count",U),("length",U*4),("data",(B*29)*4)]

    def rows(self):
        return [bytes(self.data[k][:self.length[k]]) for k in range(self.count)]


class Scan(ct.Structure):
    _fields_=abi.fields("scan_tick buttons count active groups")+[("points",Contact*20)]

    def result(self):
        return {"scan_tick":self.scan_tick,"buttons":self.buttons,"count":self.count,
                "active":self.active,"groups":self.groups,"points":[
                    (p.id,p.touching,p.x,p.y,p.pressure) for p in self.points[:self.count]]}


SIGNATURES={
    "jh_digitizer_descriptor":(U,U,P(B),U),
    "jh_digitizer_feature":(U,U,P(B),U),
    "jh_digitizer_touch":(U,P(State),P(abi.Report),U,P(Packets)),
    "jh_digitizer_pad":(U,P(State),P(pogo.Native),Q,U,P(Packets)),
    "jh_digitizer_decode":(U,U,P(Packets),P(Scan)),
    "jh_hid_encode":(ct.c_int,P(abi.Batch),P(abi.Report)),
    "jh_thp_init":(ct.c_int,P(abi.Tracker),P(abi.Tuning)),
    "jh_thp_frame":(ct.c_int,P(abi.Tracker),P(abi.Scratch),Q,P(abi.U16),U,P(abi.Batch)),
    "jh_pogo_frame":(ct.c_int,P(pogo.Native),U,P(B),U),
    "jh_pogo_drop":(None,P(pogo.Native)),
}


def verify(ok,reason):
    if not ok:
        raise AssertionError("digitizer."+reason)


def bind(lib):
    for name,(result,*args) in SIGNATURES.items():
        fn=getattr(lib,name)
        fn.argtypes=tuple(args)
        fn.restype=result
    return lib


def fill(obj):
    ct.memset(ct.byref(obj),165,ct.sizeof(obj))


def as_packets(rows):
    packet=Packets(count=len(rows))
    for i,data in enumerate(rows[:4]):
        packet.length[i]=len(data)
        n=min(len(data),29)
        packet.data[i][:n]=data[:n]
    return packet


class Observer:
    def __init__(self,lib):
        self.lib=lib
        self.counters=Counter()
        self.layouts={}

    def profile(self,layout,descriptor,feature):
        kind=layout.kind
        for func,expected in ((self.lib.jh_digitizer_descriptor,descriptor),
                              (self.lib.jh_digitizer_feature,feature)):
            n=func(kind,None,0)
            verify(n==len(expected) and n>0,"length")
            buffer=(B*(n+1))()
            fill(buffer)
            before=bytes(buffer)
            for wrong in (0,1,n-1):
                verify(func(kind,buffer,wrong)==0 and bytes(buffer)==before,"short_write")
            verify(func(3,buffer,n)==0 and bytes(buffer)==before and not func(kind,None,n),"argument")
            verify(func(kind,buffer,n)==n and buffer[n]==165,"length_guard")
            data=bytes(buffer[:n])
            if func==self.lib.jh_digitizer_descriptor:
                self.layouts[kind]=d.hid.parse(data)
                verify(self.layouts[kind]==layout,"parsed_descriptor")
            else:
                verify(layout.decode(data,True)==[{"maximum":d.hid.LIMITS[kind]}],"feature")
            verify(data==expected,"reference_bytes")
            self.counters["descriptors_and_features"]+=1
            self.counters["length_guard_checks"]+=5

    def reset(self,config):
        self.state=State()
        if config is None:
            self.cover=pogo.Native()
        else:
            self.tracker=abi.Tracker()
            self.scratch=abi.Scratch()
            verify(self.lib.jh_thp_init(self.tracker,abi.Tuning(**vars(config)))==0,"init")

    def roundtrip(self,kind,seq,out,packets,view):
        verify(self.state.kind==kind and self.state.sequence==seq and self.state.count==view["active"]
               and self.state.buttons==view["buttons"] and out.rows()==packets,"packed")
        before=bytes(out)
        decoded=Scan()
        verify(self.lib.jh_digitizer_decode(kind,out,decoded)==1 and decoded.result()==view and
               bytes(out)==before and d.decode(self.layouts[kind],out.rows())==view,"decoded")
        active=[tuple((p.id,p.touching,p.x,p.y,p.pressure)) for p in self.state.active[:self.state.count]]
        verify(active==[v for v in view["points"] if v[1]],"state_agreement")
        self.counters["sample_roundtrips"]+=1
        self.counters["reports_compared"]+=len(packets)
        self.counters["logical_contacts"]+=view["count"]
        self.counters["split_samples"]+=int(view["groups"]==2)

    def screen(self,seq,samples,tick,batch,packets,view):
        native=abi.Batch()
        report=abi.Report()
        verify(self.lib.jh_thp_frame(self.tracker,self.scratch,seq,abi.as_matrix(samples),
                                     abi.CELLS,native)==0 and self.lib.jh_hid_encode(native,report)==1,
               "logical_screen")
        verify(report.sequence==seq and report.active==batch["active"] and
               report.count==len(batch["events"]),"events")
        for i,record in enumerate(batch["events"]):
            v=report.points[i]
            verify((v.id,d.thp.PHASES[v.phase],v.touching,v.x_absolute,v.y_absolute)==
                   tuple(record[k] for k in ("id","phase","touching","x_absolute","y_absolute")),
                   "normalized_position")
        out=Packets()
        raw=bytes(report)
        verify(self.lib.jh_digitizer_touch(self.state,report,tick,out)==1 and raw==bytes(report),"screen")
        self.roundtrip(d.SCREEN,seq,out,packets,view)
        self.counters["native_touch_batches"]+=1

    def pad(self,seq,expected,event,raw,tick,packets,view):
        if event is not None:
            if event=="rx_open":
                data=(B*len(raw)).from_buffer_copy(raw)
                status=self.lib.jh_pogo_frame(self.cover,1,data,len(raw))
                verify(status==(0 if expected.linked else 2),"rx68")
            else:
                self.lib.jh_pogo_drop(self.cover)
            verify(self.cover.snapshot()==expected,"cover_state")
            self.counters["existing_cover_samples"]+=1
        else:
            self.cover=pogo.Native(linked=expected.linked,covered=expected.covered,
                                   contacts=len(expected.fingers),pad_buttons=expected.pad_buttons)
            for i,row in enumerate(expected.fingers):
                self.cover.fingers[i]=pogo.Finger(*row)
        out=Packets()
        raw=bytes(self.cover)
        verify(self.lib.jh_digitizer_pad(self.state,self.cover,seq,tick,out)==1 and raw==bytes(self.cover),
               "pad")
        self.roundtrip(d.PAD,seq,out,packets,view)
        self.counters["native_pad_batches"]+=1

    def compare_packets(self,kind,packets):
        raw=as_packets(packets)
        before=bytes(raw)
        answer=Scan()
        fill(answer)
        status=self.lib.jh_digitizer_decode(kind,raw,answer)
        verify(before==bytes(raw),"modified_reports")
        try:
            expected=d.decode(self.layouts[kind],packets)
        except ValueError:
            verify(status==0 and not any(bytes(answer)),"invalid_wire")
            self.counters["mutations_rejected"]+=1
            return
        verify(status==1 and answer.result()==expected,"mutation_acceptance")
        self.counters["mutations_valid_shape"]+=1

    def mutations(self):
        a={i:(i,65535-i,0) for i in range(1,11)}
        b={i:(i*10,0,0) for i in range(11,21)}
        c={0:(0,0,0),1:(255,256,100),255:(3683,2175,65535)}
        for kind,old,now in ((1,{},a),(1,a,b),(1,a,{**dict(list(a.items())[:4]),**dict(list(b.items())[:6])}),
                             (1,{1:a[1]},{}),(1,{},{}),(2,{},c),(2,c,{30:(10,0,3)}),(2,c,{})):
            packets=d.encode(self.layouts[kind],old,now,65535,3 if kind==2 else 0)
            self.compare_packets(kind,[])
            self.compare_packets(kind,packets+packets)
            self.compare_packets(kind,list(reversed(packets)))
            for i,row in enumerate(packets):
                for bad in ([],[b""],[row[:-1]],[row+bytes(1)],[row,row]):
                    self.compare_packets(kind,packets[:i]+bad+packets[i+1:])
                for bit in range(8*len(row)):
                    blob=bytearray(row)
                    blob[bit//8]^=1<<(bit%8)
                    self.compare_packets(kind,packets[:i]+[bytes(blob)]+packets[i+1:])

    def state_faults(self):
        out=Packets()
        test=abi.Report(sequence=1,active=1,count=1)
        test.points[0]=abi.Point(1,1,1,100,65535)
        state=State()
        verify(self.lib.jh_digitizer_touch(state,test,0,out)==1,"state_seed")
        def refuse(fn,*args):
            fill(out)
            before=bytes(args[0]) if args[0] is not None else b""
            verify(fn(*args,out)==0 and not any(bytes(out)) and
                   (not before or bytes(args[0])==before),"failure_atomic")
            self.counters["invalid_state_rejections"]+=1
        touch=self.lib.jh_digitizer_touch
        pad=self.lib.jh_digitizer_pad
        for s,t,tick in ((None,test,0),(state,None,0),(state,test,1),(State(),test,65536),
                         (State(),abi.Report(sequence=1,count=21),0),
                         (state,abi.Report(sequence=2),1)):
            refuse(touch,s,t,tick)
        for fields in ((0,1,1,1,1),(21,1,1,1,1),(1,1,1,100,65535),(1,2,1,100,65535),
                       (1,3,1,101,65535),(1,0,0,100,65534),(1,3,0,100,65535),
                       (1,4,1,100,65535),(1,2,1,65536,100),(1,2,1,100,65536)):
            frame=abi.Report(sequence=2,active=fields[2],count=1)
            frame.points[0]=abi.Point(*fields)
            refuse(touch,state,frame,1)
        frame=abi.Report(sequence=2,active=2,count=2)
        frame.points[0]=frame.points[1]=abi.Point(2,1,1,0,0)
        refuse(touch,state,frame,1)
        for s in (State(sequence=1,kind=1,count=11),State(sequence=1,kind=2),State(count=1),
                  State(sequence=1,kind=1,count=1),State(sequence=1,kind=1,buttons=1)):
            refuse(touch,s,abi.Report(sequence=2),1)
        for fields in ({"covered":1,"pad_buttons":1},{"contacts":4},{"pad_buttons":4},{"linked":2}):
            refuse(pad,State(),pogo.Native(**fields),1,1)
        for finger in ((256,0,0,0),(0,3684,0,0),(0,0,2176,0),(0,0,0,65536)):
            sample=pogo.Native(linked=1,contacts=1)
            sample.fingers[0]=pogo.Finger(*finger)
            refuse(pad,State(),sample,1,0)
        sample=pogo.Native(linked=1,contacts=2)
        for args in ((State(),sample,1,0),(None,sample,1,0),(State(),None,1,0),
                     (state,pogo.Native(),2,1),(State(),pogo.Native(),0,1)):
            refuse(pad,*args)
        verify(not touch(state,test,1,None) and not pad(state,sample,1,1,None),"null_packets")
        for kind,source in ((1,None),(0,Packets()),(2,Packets(count=5))):
            result=Scan()
            fill(result)
            verify(not self.lib.jh_digitizer_decode(kind,source,result) and not any(bytes(result)),
                   "null_decode")
        verify(not self.lib.jh_digitizer_decode(1,Packets(),None),"null_result")
        self.counters["null_or_bad_packet_calls"]+=6


def run(lib):
    """Entry for both host compilers. Input may be the board_matrix proxy."""
    observer=Observer(bind(lib))
    d.suite(observer)
    observer.state_faults()
    observer.mutations()
    return dict(observer.counters)


def host():
    """Only compile four local C files. A child owns the transient DLL handle."""
    with tempfile.TemporaryDirectory(prefix="jinghu-digitizer-") as name:
        base=Path(name)
        env=dict(os.environ,TEMP=name,TMP=name,TMPDIR=name)
        hashed={}
        for stem in SOURCES:
            for suffix in (".h",".c"):
                path=Path("drivers/input")/(stem+suffix)
                raw=(d.ROOT/path).read_bytes()
                (base/path.name).write_bytes(raw)
                hashed[path.as_posix()]=d.digest(raw)
        units=[stem+".c" for stem in SOURCES]
        if os.name=="nt":
            command=r"""@echo off
setlocal
where cl.exe >nul 2>&1
if errorlevel 1 (
  call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
  if errorlevel 1 exit /b 1
)
"""
            command+="cl.exe /nologo /std:c11 /W4 /WX /O2 /LD "+" ".join(units)+" /link /OUT:host.dll "
            command+=" ".join("/EXPORT:"+n for n in SIGNATURES)+"\nexit /b %ERRORLEVEL%\n"
            (base/"compile.cmd").write_text(command,"ascii")
            args=["cmd.exe","/d","/c","compile.cmd"]
            image=base/"host.dll"
        else:
            args=["cc","-std=c11","-Wall","-Wextra","-Werror","-O2","-fPIC","-shared",*units,"-o","host.so"]
            image=base/"host.so"
        subprocess.run(args,cwd=base,check=True,timeout=90,env=env)
        worker=("import ctypes,sys,json; from tools import digitizer_native as m; "
                "print(json.dumps(m.run(ctypes.CDLL(sys.argv[1]))))")
        result=subprocess.check_output([sys.executable,"-B","-c",worker,str(image)],
                                       cwd=d.ROOT,env=env,timeout=120)
        counts=json.loads(result)
        tool=shutil.which("clang-tidy")
        if not tool and os.name=="nt":
            tool=str(Path(os.environ["ProgramFiles"])/"Microsoft Visual Studio/2022/Community/VC/Tools/Llvm/x64/bin/clang-tidy.exe")
        if not tool:
            raise RuntimeError("clang-tidy unavailable")
        (base/"stdint.h").write_text(analyze.SHIM,"ascii")
        for arch in TARGETS:
            subprocess.run([tool,"--quiet","--config={}","--checks="+analyze.CHECKS,
                            "--warnings-as-errors=*","JinghuDigitizer.c","--","-std=c11","-target",arch,
                            "-ffreestanding","-nostdinc","-I.","-Wall","-Wextra","-Wconversion","-Werror"],
                           cwd=base,env=env,timeout=90,check=True)
        verify(all(d.digest((d.ROOT/p).read_bytes())==value for p,value in hashed.items()),"sources_changed")
        return {"status":"host-verified","kind":"synthetic","device_verified":False,
                "system_input_events":0,"driver_registered":False,"device_io":0,"counts":counts,
                "darwin_hid_live":False,"hardware_gestures":None,
                "local_source_sha256":hashed,"static_analysis":list(TARGETS)}


if __name__=="__main__":
    d.publish(d.REPORT,"native",{"status":"blocked","device_verified":False},"# 主机对照未完成\n")
    result=host()
    lines=["# HID Digitizers 主机复核","",
           "只运行本机的四个独立 C 模块，逐字节对照标识、描述符、特性及模拟报告。"
           "两个 Apple ARM 目标均只做静态分析。","",
           "| 核对项 | 数量 |","|---|---:|"]
    lines.extend(f"| {k} | {v} |" for k,v in sorted(result["counts"].items()))
    lines+=["","变异样本有时仍是合法坐标或时标。结构校验无法验证记录真实性。"
            "未验证 IOHID、硬件触控、实际扫描时间或手势。",""]
    d.publish(d.REPORT,"native",result,"\n".join(lines))
    print("Digitizers host",result["counts"])
