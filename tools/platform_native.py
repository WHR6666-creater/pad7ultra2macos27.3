"""Compare synthetic trace and ring handling with the native C host adapter."""
import ctypes as c
import json,struct,random,subprocess
from o80_platform import ROOT,ramlog
U=c.c_uint64
I=c.c_uint32
class CPU(c.Structure):
    _fields_=[(k,U) for k in ("aff","before","after")]+[(k,I) for k in ("hz","intid","ipi")]
class Info(c.Structure):
    _fields_=[("mpidr",U*10)]+[(k,U) for k in ("gicd","gicds","gicr","gicrs","stride")]+[("ppi",I)]
def check(cond):
    if not cond: raise ValueError("host disagreement")
def main():
    subprocess.run(["cmd.exe","/d","/c",r"tools\build_memory.cmd"],cwd=ROOT,check=True,timeout=90)
    dll=c.CDLL(str(ROOT/"build/memory/memory.dll"))
    p=json.loads((ROOT/"reports/platform.json").read_text("utf8"))
    info=Info((U*10)(*p["mpidr"]),*p["gic"]["distributor"],*p["gic"]["redistributors"],p["gic"]["stride"],p["ppi"][2])
    run=dll.jh_platform_check
    run.argtypes=[c.POINTER(Info),c.POINTER(CPU),c.c_size_t]
    rows=(CPU*10)(*[CPU(aff,1,10,1000000,p["timer_intid"][2],1) for aff in p["mpidr"][::-1]])
    check(run(c.byref(info),rows,10)==1)
    check(run(c.byref(info),rows,9)==0)
    cases=2
    for i in range(10):
        for k,v in [("hz",42),("aff",rows[(i+1)%10].aff),("ipi",0),("after",1),("intid",11)]:
            old=getattr(rows[i],k)
            setattr(rows[i],k,v)
            check(run(c.byref(info),rows,10)==0)
            setattr(rows[i],k,old)
            cases+=1
    log=dll.jh_log_read
    log.argtypes=[c.c_char_p,c.c_size_t,c.c_void_p,c.c_size_t,c.POINTER(c.c_size_t)]
    rng=random.Random(8011)
    for i in range(512):
        cap=rng.randint(1,4096)
        count=rng.choice([cap,rng.randint(0,cap)])
        pos=count if count<cap else rng.randrange(cap)
        raw=struct.pack("<III",0x43474244,pos,count)+rng.randbytes(cap)
        dst=c.create_string_buffer(cap)
        n=c.c_size_t()
        check(log(raw,len(raw),dst,cap,c.byref(n)) and dst.raw[:n.value]==ramlog(raw))
        check(not log(b"\0"+raw[1:],len(raw),dst,cap,c.byref(n)) and not n.value)
    out={"status":"host-verified","kind":"synthetic","cpu_trace_cases":cases,"ring_positive":512,
         "ring_negative":512,"device_verified":False}
    (ROOT/"reports/platform-native.json").write_text(json.dumps(out,indent=2)+"\n","utf8")
    print(out)
if __name__=="__main__":main()
