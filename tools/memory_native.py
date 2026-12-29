"""Differential tests against the freestanding O80 sweep and DarwinBoot window headers."""
import ctypes as c
from pathlib import Path
import random, json, subprocess, sys
from jinghu_memory import align,subtract,intersect,total,interval,merge,audit,MAX
from window import auto_size,model,M,G,BLOCK
from source_memory import source

ROOT=Path(__file__).resolve().parents[1]
BUILD=ROOT/"build/memory"
U=c.c_uint64
class Span(c.Structure):
    _fields_=[("start",U),("end",U),("kind",c.c_uint32)]
class Desc(c.Structure):
    _fields_=[("type",c.c_uint32),("padding",c.c_uint32),("pa",U),("va",U),("pages",U),("attr",U)]

def check(ok,label):
    if not ok:
        raise ValueError(label)
def main():
    status=ROOT/"reports/memory/native.json"
    status.write_text('{"status":"blocked"}\n',"utf8")
    darwin=next(r for r in json.loads((ROOT/"repo-lock.json").read_text("utf8")) if r["slug"]=="UniXNU/DarwinBoot")
    check(darwin["resolved_sha"]=="e27fa7b0708023282b7bc9850e2b913efe96b51c","review header drift")
    for name in ("WindowSize.h","MemoryWindow.h"):
        source(darwin,"DarwinBootPkg/Driver/"+name)
    subprocess.run(["cmd.exe","/d","/c",r"tools\build_memory.cmd"],cwd=ROOT,check=True,timeout=90)
    fn=c.CDLL(str(BUILD/"memory.dll")).jh_plan
    fn.argtypes=[c.POINTER(Span),c.c_size_t,c.c_uint32,c.POINTER(Span),c.c_size_t,c.POINTER(c.c_size_t)]
    fn.restype=c.c_int
    def plan(rows,page,cap=128):
        out=(Span*cap)()
        n=c.c_size_t(999)
        rc=fn((Span*len(rows))(*[Span(*x) for x in rows]),len(rows),page,out,cap,c.byref(n))
        check(n.value<=cap and (rc==0 or n.value==0),"published partial result")
        return rc,[(r.start,r.end,r.kind) for r in out[:n.value]]
    real=c.CDLL(str(BUILD/"darwin.dll")).jh_darwin
    real.argtypes=[c.POINTER(Desc),c.c_size_t,U,U,c.POINTER(U)]
    real.restype=c.c_int
    rng=random.Random(803512)
    negative=[([(1,1,0)],4096,1,1),([(0,1,7)],4096,1,1),([(0,1,0)],8192,1,1),
        ([(0,9,0),(3,5,1)],4096,1,2), ([(1,3,3),(2,4,4)],4096,1,2),
        ([(0,65536,2),(0,65536,3)],4096,1,4), ([(0,65536,0),(0,65536,3),(1<<14,1<<15,5)],4096,1,3),
        ([(MAX-10,MAX,0),(MAX-10,MAX,3)],4096,1,4), ([(0,1,1)]*1025,4096,1,1)]
    for rows,p,cap,expect in negative:
        check(plan(rows,p,cap)==(expect,[]),"error contract")
    for i in range(2000):
        p=rng.choice([4096,16384])
        origin=rng.choice([0,2**32,2**35,2**52,MAX-100*p])
        rows=[]
        for kind in [0,1,2,3,5]:
            for _ in range(rng.randint(1,6)):
                pair=sorted(rng.sample(range(30*p if kind<3 else 90*p),2))
                shift=origin+(kind*30*p if kind<3 else 0)
                rows.append((shift+pair[0],shift+pair[1],kind))
        rows.extend(rows[:2])
        rng.shuffle(rows)
        def runs(k):return [(a,b) for a,b,t in rows if t==k]
        expect=[(a,b,k) for k in (0,1) for a,b in align(subtract(intersect(runs(k),runs(3)),runs(5)),p)]
        rc,out=plan(rows,p)
        check(rc==(0 if expect else 4) and out==expect,("random",i))
    fixtures=[]
    for path in ("fixtures/o80-synthetic.json","reports/fdt/snapshot.json"):
        s=json.loads((ROOT/path).read_text("utf8"))
        r=audit(s)
        rows=[(*interval(v),int(v["bank"][-1])) for v in s["ram"]]+[
            (*interval(v),3 if v["owner"]=="conventional" else 4) for v in s["windows"]]+[(*interval(v),5) for v in s["exclude"]]
        for p in (4096,16384):
            rc,out=plan(rows,p)
            ex=sorted([(*interval({"start":v["start"],"end":v["end"]}),int(k[-1]))
               for k,d in r["pages"][str(p)]["banks"].items() for v in d["ranges"]])
            check(rc==0 and out==ex,path)
            fixtures.append(dict(source=path,page=p,bytes=sum(b-a for a,b,k in out)))
    def reference(runs,base,size):
        descriptors=[Desc(7,0,a,0,(b-a)//4096,8) for a,b in runs]
        rng.shuffle(descriptors)
        z=(U*8)()
        check(real((Desc*len(runs))(*descriptors),len(runs),base,size,z),"invalid map")
        return list(z)
    cases=0
    for i in range(300):
        base=4*G+BLOCK*rng.randint(0,10)
        end=base+BLOCK*rng.randint(40,246)-8192
        cuts=[(base+j*BLOCK,base+j*BLOCK+3*4096) for j in rng.sample(range(10,38),rng.randrange(0,7))]
        main=subtract([(base,end)],cuts)
        low=[(j*256*M+4096,(j*256+128)*M-4096) for j in range(1,rng.randint(2,10))]
        combined=main+low
        span=auto_size(combined)
        actual=reference(combined,base,span)
        cmodel=model(main,low,4096,layout_used=128*M,offset=0,dram_bounds=(0,16*G))
        holes=subtract([(base,base+span)],combined)
        expect=[span,total(main),len(holes),total(holes),len(low),cmodel["outside"]["eligible"],max(span//64,32*M),base]
        check(actual==expect,(i,actual,expect))
        cases+=1
    # Deliberate high-address negative. The loader can list this run but the selected XNU patch cannot adopt it.
    demo=reference([(4*G,12*G),(32*G,33*G)],4*G,8*G)
    check(demo[0]==16*G and demo[5]==G,"high address mismatch")
    report=dict(status="host-verified",device_verified=False,compiler="MSVC C11 /W4 /WX x64",
        sweep_random=2000,sweep_negative=len(negative),sweep_fixtures=fixtures,darwin_comparisons=cases,
        darwin_header_commit=darwin["resolved_sha"],negative_bank2_loader_lists=demo[5],
        darwin_high_span_cap=demo[0],kernel_adopted_bytes=None,scope="header functions only")
    status.write_text(json.dumps(report,indent=2)+"\n","utf8")
    print(report)
if __name__=="__main__": main()
