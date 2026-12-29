"""Conservative extraction of locked *source declarations*, never a runtime memory map."""
from pathlib import Path
import json, re, hashlib, ast, difflib
if __package__:
    from . import jinghu_memory as mem
else:
    import jinghu_memory as mem

ROOT=Path(__file__).resolve().parents[1]
MU="ayyy7128/Mu-XringO1"
MI="MiCode/Xiaomi_Kernel_OpenSource"
ONE="yzddmr6/onepluspad-2pro-macos"
MAP="Platforms/Xiaomi/jinghuPkg/Library/MemoryMapLib/MemoryMapLib.c"
RES="xring-dts/O1/soc/O1_reserved_memory.dtsi"
O80="xring-dts/O1/overlay/product/pad/pad_o80/"
MIB=1<<20
GIB=1<<30

def source(r,p):
    b=(ROOT/"refs"/r["slug"]/r["resolved_sha"]/p).read_bytes()
    mem.need(hashlib.sha256(b).hexdigest()==r["files"][p],"E_SOURCE_DRIFT")
    return b.decode("utf-8-sig")

def parse_mu(src):
    banks={f"Bank{k}":(int(a,16),int(b,16)) for k,a,b in
           re.findall(r"//\s+Bank (\d): (0x\w+) \.\. (0x\w+)",src)}
    mem.need(set(banks)==set(mem.BANKS) and mem.total(banks.values())==12*GIB and
             sum(b-a for a,b in banks.values())==12*GIB,"E_DECLARED_BANKS")
    bound=int(re.search(r"Bank 2: .*?reserved above (0x[0-9A-Fa-f]+)",src)[1],16)
    mem.need(banks["Bank2"][0]<bound<banks["Bank2"][1],"E_BOUND")
    rows=[]
    desc=src.split("gMemoryDescriptor[] = {",1)
    mem.need(len(desc)==2 and "};" in desc[1],"E_DESCRIPTORS")
    for i,line in enumerate(desc[1].split("};",1)[0].splitlines(),1+desc[0].count("\n")):
        line=line.split("//",1)[0].strip()
        if not line:
            continue
        m=re.fullmatch(r'\{"([^"]+)",\s*(0x\w+?)ULL,\s*(0x\w+?)ULL,\s*(\w+),\s*(\w+),\s*(\w+),\s*(\w+),\s*(\w+)\},?',line)
        mem.need(m is not None,"E_UNPARSED_DESCRIPTOR")
        name,base,length,hob,resource,flags,typ,arm=m.groups()
        a,b=mem.interval(dict(start=base,size=length))
        names=[k for k,(lo,hi) in banks.items() if lo<=a<b<=hi]
        if typ=="Conv":
            mem.need(hob=="AddMem" and resource=="SYS_MEM" and flags=="SYS_MEM_CAP" and arm.startswith("WRITE_BACK")
                     and len(names)==1,"E_MU_CONV")
        rows.append(dict(name=name,start=a,end=b,bank=names[0] if names else None,resource=resource,
                         type=typ,hob=hob,arm=arm,line=i))
    mem.need(rows and any(r["type"]=="Conv" for r in rows),"E_NO_DESCRIPTOR")
    return banks,bound,rows

def cell(body,key,n):
    match=re.search(r"(?<![\w-])"+re.escape(key)+r"\s*=\s*<([^>]+)>\s*;",body)
    if not match:
        return None
    words=[int(s,0) for s in match[1].split()]
    mem.need(len(words)==2*n and all(0<=c<1<<32 for c in words),"E_CELLS")
    return [h*(1<<32)+l for h,l in zip(words[::2],words[1::2])]

def parse_static_dtsi(src):
    # This extractor accepts the locked flat reserved-memory subtree only.
    body=src.split("reserved-memory {",1)[1].split("\n    };",1)[0]
    mem.need("#address-cells = <2>" in body and "#size-cells = <2>" in body and "ranges;" in body,"E_UNEXPECTED_TREE")
    rows=[]
    for m in re.finditer(r"(?m)^\s*(?:(\w+):\s*)?([\w@,-]+)\s*\{([^{}]*)\};",body):
        label,name,props=m.groups()
        disabled='status = "disabled"' in props
        reg,sz=cell(props,"reg",2),cell(props,"size",1)
        mem.need(bool(reg)!=bool(sz),"E_STATIC_DTS")
        row=dict(label=label,name=name,disabled=disabled,no_map="no-map;" in props,reusable="reusable;" in props,
                 line=src[:src.index("reserved-memory {")].count("\n")+1+body[:m.start(2)].count("\n"))
        if reg:
            a,b=mem.interval(dict(start=reg[0],size=reg[1]))
            row.update(start=a,end=b,unit_mismatch="@" in name and int(name.split("@")[1],16)!=a)
        else:
            ar=cell(props,"alloc-ranges",2)
            mem.need(ar is not None and sz[0]>0,"E_UNRESOLVED")
            row.update(size=sz[0],allocation_window=mem.interval(dict(start=ar[0],size=ar[1])),
                       alignment=(cell(props,"alignment",1) or [None])[0])
        rows.append(row)
    mem.need(len(rows)==body.count("{") and rows,"E_UNPARSED_NODE")
    return rows

def as_pairs(rows):
    return [(r["start"],r["end"]) for r in rows]

def re_extract(rows):
    by={r["slug"]:r for r in rows}
    banks,cut,desc=parse_mu(source(by[MU],MAP))
    dts=parse_static_dtsi(source(by[MI],RES))
    headers=source(by[MI],"platform/O1/asic/memory_layout.h")
    values={k:int(v,16) for k,v in re.findall(r"#define\s+(XR_\w+)\s+(0x\w+)",headers)}
    mem.need('#include "asic/memory_layout.h"' in source(by[MI],"platform/O1/memory_layout.h"),"E_MISSING_INCLUDE")
    bylabel={r["label"]:r for r in dts}
    adsp=values["XR_ADSP_RUN_MEM_BASE_HIGH"]*(1<<32)+values["XR_ADSP_RUN_MEM_BASE_LOW"]
    mem.need(adsp==bylabel["adsp_run"]["start"] and values["XR_ADSP_SHARE_MEM_BASE_LOW"]==bylabel["adsp_share"]["start"],"E_ADSP_DRIFT")
    cma=bylabel["default_cma"]
    mem.need(cma["start"]==values["XR_BL2_MEM_BASE_LOW"] and cma["end"]-cma["start"]==values["XR_CMA_MEM_SIZE"],"E_CMA_DRIFT")
    conv=[r for r in desc if r["type"]=="Conv"]
    held=[r for r in desc if r["type"]!="Conv"]
    initially=mem.merge(as_pairs(conv))
    conflicts=mem.intersect(initially,as_pairs(held))
    fixed=[r for r in dts if "start" in r and not r["disabled"]]
    dynamic=[r for r in dts if "size" in r and not r["disabled"]]
    exclusion=mem.merge(as_pairs(held)+as_pairs(fixed))
    heap=[r for r in conv if r["name"]=="DXE Heap"]
    mem.need(len(heap)==1,"E_HEAP")
    upper=mem.subtract(initially,exclusion+as_pairs(heap))
    free0=mem.subtract([banks["Bank0"]],exclusion+initially)
    # Conditional ceiling, counting every unknown gap, even without permission.
    low2=[(banks["Bank2"][0],cut)]
    hist=json.loads((ROOT/"fixtures/o80-synthetic.json").read_text("utf-8"))
    old=mem.merge(mem.interval(r) for r in hist["windows"] if r["owner"]=="conventional")
    included=re.findall(r'^#include\s+"([^"]+)"',source(by[MI],O80+"o80_pad_overlay.dtso"),re.M)
    overlays=[]
    disabled_references=[]
    inactive={r["label"]:r for r in dts if r["disabled"] and r["label"]}
    for name in included:
        path=O80+name if name!="../../product.dtsi" else "xring-dts/O1/overlay/product/product.dtsi"
        txt=source(by[MI],path)
        refs=re.findall(r"(?m)^\s*&([\w-]+)\s*\{",txt)
        for key in re.findall(r"\bmemory-region\s*=\s*<\s*&(\w+)",txt):
            if key in inactive:
                disabled_references.append(dict(path=path,label=key,source_node=inactive[key]["name"]))
        overlays.append(dict(file=path,overridden_reservation_labels=sorted(set(refs)&{r["label"] for r in dts}),
                             has_reserved_memory="reserved-memory" in txt))
    cases={}
    for p in mem.PAGES:
        base=mem.total(mem.align(upper,p))
        gap=mem.total(mem.align(free0,p))
        prefix=mem.total(mem.align(low2,p))
        cases[str(p)]={}
        for name,n in (("static_no_heap",base),("all_bank0_unclassified",base+gap),
                       ("gap_and_heap_only",base+gap+mem.total(mem.align(as_pairs(heap),p))),
                       ("plus_bank2_comment_prefix",base+gap+prefix),
                       ("plus_heap",base+gap+prefix+mem.total(mem.align(as_pairs(heap),p))),
                       ("full_bank2_negative",base+gap+mem.total(mem.align(as_pairs(heap),p))+mem.total([banks["Bank2"]]))):
            cases[str(p)][name]=dict(bytes=n,deficit_bytes=mem.deficit(n),authorized_increment_bytes=0)
    return dict(kind="locked-source-only",status="blocked",device_verified=False,xnu_owned_bytes=None,
      runtime_free_bytes=None,handoff_candidate_bytes=None,firmware="v80-os234-univ (README only)",
      evidence=[dict(slug=r["slug"],sha=r["resolved_sha"],path=p,sha256=r["files"][p]) for r,p in [(by[MU],MAP),(by[MI],RES)]],
      layout_header_values=values,descriptor_table=desc,static_union_bytes=mem.total(initially),banks_from_comments=banks,
      differences=dict(added=mem.encoded(mem.subtract(initially,old)),removed=mem.encoded(mem.subtract(old,initially)),
                       conv_conflicts=mem.encoded(conflicts),fixed_dts_overlap=mem.encoded(mem.intersect(initially,as_pairs(fixed)))),
      bank0_unclassified=mem.encoded(free0),bank0_unclassified_bytes=mem.total(free0),
      withheld_bank2_prefix_bytes=mem.total(low2),bank2_cut_from_comment=cut,
      bank0_conv_bytes=mem.total(mem.intersect(initially,[banks["Bank0"]])),
      bank1_conv_bytes=mem.total(mem.intersect(initially,[banks["Bank1"]])),
      nodes=dts,includes=overlays,disabled_references=disabled_references,active_dynamic=len(dynamic),dynamic_request_bytes=sum(r["size"] for r in dynamic),
      dynamic_below_4g_bytes=sum(r["size"] for r in dynamic if r["allocation_window"][1]<=4*GIB),
      static_after_fixed_and_heap=mem.encoded(upper),counterfactuals=cases,
      reasons=["无同一启动的最终 EFI/FDT","静态 DTS 动态池尚未定位","产品层引用了基础树中禁用的保留节点，需核对最终 DTB","Bank2 无许可和高地址接管路径",
               "无固件退出后的 DMA 停止、pmap 与 VM 接管证据"])

def md(x):
    lines=["# O80 锁定源码与历史布局的差异","","**blocked · 无实机数据**。按描述符字段计算，未把注释中的估值当测量值。",""]
    for s in x["evidence"]:
        lines.append(f'- [{s["slug"]} @ {s["sha"][:12]}](https://github.com/{s["slug"]}/blob/{s["sha"]}/{s["path"]})')
    lines+=["",f'按 Conv 描述符求并集为 {x["static_union_bytes"]:,} B。Bank0 为 {x["bank0_conv_bytes"]/MIB:.7f} MiB，Bank1 含 DXE 堆为 {x["bank1_conv_bytes"]/MIB:.7f} MiB。Bank2 无条目。',
            f'与历史样例相比，新增 {len(x["differences"]["added"])} 段，缺少 {len(x["differences"]["removed"])} 段。与固定保留相交 {len(x["differences"]["fixed_dts_overlap"])} 段。原表和半开区间见同名 JSON。',"",
            "## 条件上限","","下表故意放宽假设以判断目标是否值得追查。所有新增字节的实际许可量都按 0 处理。成本、页表、未定位保留和 VM 开销还会降低结果。","",
            "| 假设 | 页 | GiB | 距 10 GiB 差 MiB | 距 11 GiB 差 MiB |","|---|---:|---:|---:|---:|"]
    labels=("仅扣静态固定区和 DXE 堆","基线加全部 Bank0 未分类间隙","基线加间隙和完整 DXE 堆","基线加间隙和 Bank2 注释边界前缀","基线加间隙、前缀和完整 DXE 堆",
            "反例，基线加间隙、完整 DXE 堆及全部 Bank2")
    for page,tests in x["counterfactuals"].items():
        for label,c in zip(labels,tests.values()):
            lines.append(f'| {label} | {int(page)//1024} KiB | {c["bytes"]/GIB:.8f} | {c["deficit_bytes"]["10"]/MIB:.7f} | {c["deficit_bytes"]["11"]/MIB:.7f} |')
    lines+=["","## 为什么暂不新增","","Bank0 未分类间隙由注释边界减去所有 Mu 描述符和 MiCode 已启用的固定 reg 得到。所有间隙均缺少固件许可。","",
        f'- 间隙合计 {x["bank0_unclassified_bytes"]/MIB:.7f} MiB。仍可能有不同 HyperOS 版本的早期占用、TEE 或 DMA。',
        f'- Bank2 从 32 GiB 地址开始。源码注释标记的保留边界为 {hex(x["bank2_cut_from_comment"])}。前缀共 {x["withheld_bank2_prefix_bytes"]/MIB:.7f} MiB，同样缺少所有权证据。',
        f'- O1 保留区源文件有 {x["active_dynamic"]} 个未禁用的动态申请，总请求 {x["dynamic_request_bytes"]/MIB:g} MiB，其中限于低 4 GiB 的请求为 {x["dynamic_below_4g_bytes"]/MIB:g} MiB。申请窗口不能当作实际占用，也不可直接把所有请求再从静态候选重复扣除。',
        f'- 产品层与禁用保留节点的引用交集为 {", ".join(r["label"] for r in x["disabled_references"]) or "无"}。product.dtsi 的 perf_mon 指向基础树 disabled 的 perf。其 512 MiB 申请未计入 811 MiB，也未假定可回收。pstore 的 record、console 与 pmsg 子区需按实际阶段另核。',
        "- Wi-Fi 固定 DMA 区在该 DTSI 标为 disabled，Mu 仍到其起点为止。保留更窄的许可。rsv_mem_002 和 adsp_run 两个节点名与 reg 不同，按 reg 记录。",
        "- 核对 platform/O1/asic/memory_layout.h 后，ADSP 运行与共享基址、BL2 基址和默认 CMA 长度均与相应 reg 一致。BL2 与 CMA 有生命周期差异，不能因系统切换而假设已释放。",
        "- o80_pad_overlay.dtso 依次包含板级、产品、显示、相机、音频、引脚、无线、内存等文件，后面再包含电源及蓝牙。o80_pad_memory.dtsi 的根扩展为空。只审查直接 include 和静态节点，未声称已展开厂商全部条件。",
        "","| 未分类起点 | 终点（不含） | MiB |","|---|---|---:|"]
    for r in x["bank0_unclassified"]:
        lines.append(f'| {r["start"]} | {r["end"]} | {r["bytes"]/MIB:.7f} |')
    return "\n".join(lines)+"\n"

def compare_one(rows):
    a,b=sorted((r for r in rows if r["slug"]==ONE),key=lambda r:r["expected_ref"])
    stats={}
    for p in a["files"].keys() & b["files"].keys():
        if not p.endswith((".c",".h",".inc",".py",".patch")):
            continue
        delta=list(difflib.unified_diff(source(a,p).splitlines(),source(b,p).splitlines(),n=0))
        stats[p]=dict(same=not delta,add=sum(v.startswith("+") for v in delta[2:]),
                      remove=sum(v.startswith("-") for v in delta[2:]))
    def fn(r):
        tree=ast.parse(source(r,"tools/erhai-memory.py"))
        return ast.dump(next(n for n in tree.body if getattr(n,"name",None)=="physical_layout"))
    return dict(baseline=a["resolved_sha"],comparison=b["resolved_sha"],physical_layout_ast_equal=fn(a)==fn(b),files=stats)

if __name__=="__main__":
    rows=json.loads((ROOT/"repo-lock.json").read_text("utf8"))
    out=ROOT/"reports/memory"
    out.mkdir(exist_ok=True,parents=True)
    study=re_extract(rows)
    for name,obj in (("source-delta",study),("oneplus-diff",compare_one(rows))):
        (out/(name+".json")).write_text(json.dumps(obj,ensure_ascii=False,sort_keys=True,indent=2)+"\n","utf8")
    (out/"source-delta.md").write_text(md(study),"utf8")
    print(md(study))
