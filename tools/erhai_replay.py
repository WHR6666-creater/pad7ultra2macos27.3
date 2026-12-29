"""Two pinned host parsers, their Python oracles, and the O80 interval engine.
Only the synthetic board reservation callback is substituted. No platform-specific address is imported."""
import random,ctypes as c,runpy,subprocess,json,sys
from pathlib import Path
from source_memory import source,ONE,ROOT
from jinghu_memory import align,subtract,intersect,merge,total
sys.path.append(str(ROOT))
from fixtures.fdt.make_fixture import build_dtb,u32,u64

class Range(c.Structure):
    _fields_=[("start",c.c_uint64),("end",c.c_uint64)]
class Layout(c.Structure):
    _fields_=[("banks",Range*16),("bank_count",c.c_uint32),("main",Range*64),("main_count",c.c_uint32),
              ("excluded",Range*64),("excluded_count",c.c_uint32),("outside",Range*128),("outside_count",c.c_uint32),
              ("dram_base",c.c_uint64),("dram_size",c.c_uint64),("main_base",c.c_uint64),
              ("main_span",c.c_uint64),("main_usable",c.c_uint64),("fdt_total_size",c.c_uint32)]
def check(v,reason):
    if not v: raise ValueError(reason)
M=1<<20
LOW=96*M
HIGH=6*(1<<30)
HELD=[(LOW+M,LOW+2*M)]
def case(rng):
    banks=[(LOW,LOW+32*M),(HIGH,HIGH+96*M)]
    root={"#address-cells":u32(2),"#size-cells":u32(2)}
    grant=b''.join(u64(a,b-a) for a,b in reversed(banks))
    tree={"/":root,"/ddr-regions":{"region"+str(i):u64(a,b-a) for i,(a,b) in enumerate(banks)},
          "/memory":{"device_type":b"memory\0","reg":grant},
          "/reserved-memory":dict(root,ranges=b"")}
    reserved=[(LOW+3*M+1,LOW+3*M+4)]
    for i in range(rng.randrange(1,18)):
        base,limit=rng.choice(banks)
        a=rng.randrange(base+4*M,limit-2*M)
        b=a+rng.randint(1,2*M)
        props={"reg":u64(a,b-a)}
        if i%5==0:
            props["status"]=b"disabled\0"
        else:
            reserved.append((a,b))
        tree["/reserved-memory/hole"+str(i)]=props
    blob=build_dtb(tree,[(reserved[0][0],3)])
    return blob,banks,align(subtract(banks,reserved+HELD),4096)

def main():
    records=sorted([r for r in json.loads((ROOT/"repo-lock.json").read_text("utf8")) if r["slug"]==ONE],
                   key=lambda r:r["expected_ref"])
    check([r["resolved_sha"] for r in records]==["c5dee36fa8637bc6b558168fc0609f5ae8750547","8ba1bacd308cd8c9f370867ffa0f331450a854c4"],"review upstream versions")
    for row in records:
        for p in ("boot/darwin/ErhaiMemoryFdt.c","boot/darwin/ErhaiMemoryFdt.h","tools/erhai-memory.py"):
            source(row,p)
    subprocess.run(["cmd.exe","/d","/c",r"tools\build_erhai.cmd"],check=True,cwd=ROOT,timeout=60)
    path=ROOT/"build/erhai/fixture.dtb"
    stats=[]
    for row in records:
        sha=row["resolved_sha"]
        fn=c.CDLL(str(path.parent/(sha+".dll"))).em_parse_fdt
        fn.argtypes=[c.c_char_p,c.c_size_t,c.POINTER(Range),c.c_uint32,c.POINTER(Layout)]
        fn.restype=c.c_int
        obj=runpy.run_path(str(ROOT/"refs"/ONE/sha/"tools/erhai-memory.py"))
        obj["extract"].__globals__["board_reserved_regions"]=lambda *args:(0,0,HELD)
        local=(Range*len(HELD))(*(Range(*p) for p in HELD))
        rng=random.Random(71517)
        for i in range(128):
            blob,banks,want=case(rng)
            result=Layout()
            path.write_bytes(blob)
            check(fn(blob,len(blob),local,len(HELD),c.byref(result))==1,("C parse",i))
            plan=obj["extract"](path)
            py=obj["physical_layout"](plan["banks"],plan["granted"],plan["reserved"])
            main=intersect(want,[banks[1]])
            for key,expected in (("main",main),("outside",intersect(want,[banks[0]])),("banks",banks),
                           ("excluded",subtract([(main[0][0],main[-1][1])],main))):
                count=getattr(result,("bank" if key=="banks" else key)+"_count")
                native=[(v.start,v.end) for v in getattr(result,key)[:count]]
                check(native==[tuple(v) for v in py[key]]==expected,("differential",key,i))
            check(result.main_usable==total(main),("C total",i))
            check(not fn(blob,len(blob)-1,local,len(HELD),c.byref(result)),("truncated",i))
        stats.append(dict(commit=sha,valid_dtb=128,truncated_dtb_rejected=128,comparison="C, Python and independent interval engine"))
    report=dict(status="host-verified",device_verified=False,kind="synthetic",
        assumptions="synthetic DDR/regionN and fixed reservations callback only. No OnePlus address reused.",checks=stats)
    (ROOT/"reports/memory/erhai-replay.json").write_text(json.dumps(report,indent=2)+"\n","utf8")
    print(json.dumps(stats))
if __name__=="__main__":main()
