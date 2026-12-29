"""Read O80 CPU/interrupt resources and validate observations. Never accesses target addresses."""
import re, json,struct,hashlib
if __package__:
    from .source_memory import ROOT,MI,MU,O80,source
    from .jinghu_memory import need,u64,MAX
else:
    from source_memory import ROOT,MI,MU,O80,source
    from jinghu_memory import need,u64,MAX

SOC="liang1228/UniXNU-xring-o1-common"
def parse_pcd(src):
    return {k:int(v,0) for k,v in re.findall(r"\.(Pcd\w+)\|(0x[0-9a-fA-F]+|\d+)\s",src)}

def cpus(src):
    pairs=re.findall(r"(?i)cpu(\d+):\s*cpu@([0-9a-f]+)\s*\{([^{}]*)[{}]",src)
    affinity={}
    for index,unit,props in pairs:
        m=re.search(r"\breg\s*=\s*<(0x\w+)\s+(0x\w+)>;",props)
        need(m is not None and 'enable-method = "psci"' in props,"E_CPU")
        mpidr=(int(m[1],16)<<32)+int(m[2],16)
        need(index not in affinity and mpidr==int(unit,16) and mpidr not in affinity.values(),"E_AFFINITY")
        affinity[index]=mpidr
    need(set(affinity)==set(map(str,range(10))),"E_TOPOLOGY")
    return [affinity[str(i)] for i in range(10)]

def gic(src):
    part=src.split("gic: interrupt-controller@",1)[1].split("};",1)[0]
    stride=int(re.search(r'redistributor-stride\s*=\s*<0x0+\s+(0x\w+)>',part)[1],16)
    regs=re.findall(r'<0x0+\s+(0x\w+)\s+0x0+\s+(0x\w+)>',part)[:2]
    need(len(regs)==2,"E_GIC")
    return dict(stride=stride,distributor=[int(n,16) for n in regs[0]],redistributors=[int(n,16) for n in regs[1]])

def validate(d):
    ids=d["mpidr"]
    need(len(ids)==10 and len(set(ids))==10 and all(u64(i)&~0xff00ffffff==0 for i in ids),"E_MPIDR")
    clusters=d["clusters"]
    need(len(clusters)==4 and all(clusters) and sorted(i for c in clusters for i in c)==list(range(10)),"E_CLUSTER")
    need(len(d["ppi"])==4 and len(set(d["ppi"]))==4 and all(u64(i)<16 for i in d["ppi"]),"E_PPI")
    r,g=d["gic"]["redistributors"],d["gic"]["distributor"]
    step=u64(d["gic"]["stride"])
    need(step>=131072 and step%65536==0 and step*len(ids)==u64(r[1]),"E_STRIDE")
    need(0<u64(g[1]) and u64(g[0])%65536==0 and u64(r[0])%65536==0,"E_ALIGN")
    need(u64(g[0]+g[1])<=r[0] or u64(r[0]+r[1])<=g[0],"E_ALIAS")
    u64(r[0]+r[1])
    need(d["method"]=="smc","E_PSCI")
    return d

def trace(d,samples):
    validate(d)
    need(isinstance(samples,list) and len(samples)==len(d["mpidr"]),"E_OFFLINE_CPU")
    freqs=set()
    seen=set()
    for s in samples:
        a=u64(s["mpidr"])
        need(a in d["mpidr"] and a not in seen,"E_MPIDR")
        seen.add(a)
        f=u64(s["cntfrq"])
        need(0<f<1<<32 and u64(s["tick1"])>u64(s["tick0"]),"E_COUNTER")
        freqs.add(f)
        need(s["ipi_ack"] is True and s["timer_irq"]==d["ppi"][2]+16,"E_IRQ")
    need(len(freqs)==1,"E_CLOCK_SPLIT")
    return freqs.pop()

def ramlog(data):
    """Decode an isolated, sanitized O1RamLogLib region. No address dereference."""
    need(isinstance(data,bytes) and len(data)>12,"E_LOG_TRUNCATED")
    sig,pos,used=struct.unpack_from("<III",data)
    buf=data[12:]
    need(sig==0x43474244 and pos<len(buf) and used<=len(buf),"E_HEADER")
    need(used==len(buf) or pos==used,"E_TORN_CURSOR")
    return buf[pos:]+buf[:pos] if used==len(buf) else buf[:used]

def inspect(rows):
    db={r["slug"]:r for r in rows}
    def mi(f):return source(db[MI],"xring-dts/O1/soc/O1_"+f+".dtsi")
    cpu=mi("cpu")
    common=source(db[SOC],"dts/xring-o1.dtsi")
    pcd=parse_pcd(source(db[MU],"Silicon/Xring/O1Pkg/O1Pkg.dsc.inc"))
    board=parse_pcd(source(db[MU],"Platforms/Xiaomi/jinghuPkg/jinghu.dsc"))
    macro=source(db[MI],"xring-modules/include/dt-bindings/xring/xr-id.h")
    overlay=source(db[MI],O80+"o80_pad_overlay.dtso")
    def num(s,k):return int(re.search(r"#define\s+"+k+r"\s+(0x\w+)",s)[1],16)
    need("((SOC_O1<<3) | CS_TYPE)" in macro and "((O1_CS_CHIPID << 24) | (PRODUCT_ID << 16) | (PRODUCT_LOT << 8) | PRODUCT_SUB_LOT)" in overlay,"E_MATCH")
    product=[num(macro,"SOC_O1")<<3|num(macro,"CS_TYPE")]+[num(overlay,k) for k in ("PRODUCT_ID","PRODUCT_LOT","PRODUCT_SUB_LOT")]
    clusters=[[int(n) for n in re.findall(r"cpu = <&CPU(\d+)>",s)] for s in cpu.split("cpu-map {")[1].split("idle-states {")[0].split("cluster")[1:5]]
    ppi=list(map(int,re.findall(r"<GIC_PPI (\d+)",mi("timer").split("arch_timer: timer {")[1].split("};")[0])))
    body=common.split("timer {")[1].split("};")[0]
    need(ppi==list(map(int,re.findall(r"<1 (\d+) 0x8>",body))),"E_PPI_DRIFT")
    need([v+16 for v in ppi]==[pcd["PcdArmArchTimer"+x+"IntrNum"] for x in ("Sec","","Virt","Hyp")],"E_PCD_IRQ")
    need(cpus(cpu)==cpus(common) and pcd["PcdCoreCount"]==10 and pcd["PcdClusterCount"]==4,"E_CPU_DRIFT")
    irq=gic(mi("gic"))
    need(irq==gic(common) and irq["redistributors"][0]==pcd["PcdGicRedistributorsBase"] and
         irq["distributor"][0]==pcd["PcdGicDistributorBase"],"E_GIC_DRIFT")
    need(all('method = "smc"' in x for x in (cpu,common)),"E_PSCI_DRIFT")
    pstore=[board["PcdO1RamoopsConsoleBase"],board["PcdO1RamoopsConsoleSize"]]
    need("0xa0000000 0x0 0x100000" in source(db[MI],O80+"o80_pad.dtsi") and
         0xa0000000<=pstore[0] and sum(pstore)<=0xa0100000,"E_LOG_OUTSIDE_PSTORE")
    d=validate(dict(mpidr=cpus(cpu),clusters=clusters,ppi=ppi,gic=irq,method="smc",
                    console=pstore,board_id_expression=hex(int.from_bytes(bytes(product),"big")),
                    timer_intid=[x+16 for x in ppi],observed_cntfrq=None,device_verified=False))
    return dict(**d,source_revisions={k:db[k]["resolved_sha"] for k in (MU,MI,SOC)},
            kind="source-only",status="blocked",blocked=["live topology","CNTFRQ_EL0","redistributor affinities","IPI and timer trace","arm64e features"],
            common_timer_hz_only=int(re.search("timebase-frequency = <([0-9]+)>",common)[1]))

if __name__=="__main__":
    r=inspect(json.loads((ROOT/"repo-lock.json").read_text("utf8")))
    print(r)
    (ROOT/"reports/platform.json").write_text(json.dumps(r,indent=2,sort_keys=True)+"\n","utf8")
