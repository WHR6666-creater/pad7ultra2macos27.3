"""Model only the pinned window and its below-base adoption contract. No ADT or boot output."""
from pathlib import Path
import json
if __package__:
    from . import jinghu_memory as m
else:
    import jinghu_memory as m
ROOT=Path(__file__).resolve().parents[1]
M=1<<20
G=1<<30
BLOCK=32*M
def round_up(n,step):
    return m.u64(((m.u64(n)+step-1)//step)*step)

def auto_size(runs,fallback=256*M):
    m.need(256*M<=m.u64(fallback)<=16*G and not fallback%(2*M),"E_SIZE")
    high=m.intersect(runs,[(4*G,m.MAX)])
    if m.total(high)<G or high[-1][1]>m.MAX-BLOCK+1:
        return fallback
    span=round_up(high[-1][1],BLOCK)-high[0][0]//BLOCK*BLOCK
    return min(span,16*G)

def outside(runs,base,dram,twig_page,kept=(),capacity=64):
    """The selected OS patch drops over-limit inputs. Here that is a hard error."""
    m.need(type(twig_page) is int and twig_page in m.PAGES,"E_PAGE")
    m.need(0<capacity<=64 and type(capacity) is int,"E_CAPACITY")
    base=m.u64(base)
    lo,hi=dram
    m.need(m.u64(lo)<m.u64(hi) and lo<=base<=hi,"E_DRAM")
    rejected=[]
    allowed=[]
    for a,b in m.merge(runs):
        (allowed if lo<=a<b<=base else rejected).append((a,b))
    ok=m.align(m.subtract(allowed,kept),twig_page)
    m.need(len(ok)<=capacity,"E_OUTSIDE_SLOTS")
    twig=twig_page*(twig_page//8)
    cover=0
    if ok:
        lower=(ok[0][0]//twig)*twig
        upper=round_up(ok[-1][1],twig)
        m.need(upper<=base and upper-lower<=4*G,"E_OUTSIDE_APERTURE")
        cover=upper-lower
    return dict(ranges=m.encoded(ok),eligible=m.total(ok),rejected=m.encoded(rejected),span=cover)

def model(main,low,page,*,layout_used,offset,dram_bounds,capacity=64,kept=()):
    """No relocation or artificial bank extension. Synthetic layout and kernel offset required."""
    m.need(type(page) is int and page in m.PAGES,"E_PAGE")
    m.need(0<m.u64(layout_used) and m.u64(offset)<BLOCK and offset%page==0,"E_LAYOUT")
    m.need(not m.intersect(main,low),"E_BANK_CONFLICT")
    main=m.align(main,page)
    m.need(main and main[0][0]>=4*G and m.total(main)>=G,"E_WINDOW_INPUT")
    size=auto_size(main)
    reserve=max(size//64,32*M)
    head=round_up(layout_used+reserve,16384)
    candidates=[]
    for a,b in main:
        start=round_up(a,BLOCK)+offset
        if start+head<=b and start+size<=m.MAX and head<=size:
            eligible=m.intersect(main,[(start,start+size)])
            candidates.append((-m.total(eligible),start))
    m.need(candidates,"E_NO_CONTIGUOUS_HEAD")
    neg,base=min(candidates)
    m.need(dram_bounds[0]<=base and base+size<=dram_bounds[1],"E_WINDOW_OUTSIDE_DRAM")
    window=[(base,base+size)]
    holes=m.subtract(window,main)
    m.need(len(holes)<=capacity,"E_EXCLUSION_SLOTS")
    # Match conservative loader branch. No reclaim of services, runtime, loader, DMA, or splash.
    external=m.subtract(m.merge([*low,*main]),window)
    filtered=[(round_up(a,65536),b//65536*65536) for a,b in external if b//65536*65536-round_up(a,65536)>=M]
    ext=outside(filtered,base,dram_bounds,page,kept,capacity)
    # Source: pmap_data.c at xnu-12377.121.6 and window-outside-memory-adoption.patch
    n=(size+ext["span"])//page
    pv=round_up(n*8,page)
    attr=n*2
    valid=((ext["span"]//page+63)//64)*8
    return dict(status="model-only",window_start=base,window_bytes=size,head_bytes=head,
        window_eligible=-neg,window_excluded=m.encoded(holes),early_reserve=reserve,
        outside=ext,external_filter_loss=m.total(external)-m.total(filtered),
        pmap_pages=n,pv_head_bytes=pv,pp_attr_bytes=attr,valid_bitmap_bytes=valid,
        partial_metadata_bytes=pv+attr+valid,eligible_before_kernel_overhead=-neg+ext["eligible"],
        xnu_owned_bytes=None,runtime_free_bytes=None,device_verified=False)

def main_report():
    j=json.loads((ROOT/"reports/memory/source-delta.json").read_text("utf8"))
    banks=j["banks_from_comments"]
    runs=[(int(r["start"],16),int(r["end"],16)) for r in j["static_after_fixed_and_heap"]]
    high,low=(m.intersect(runs,[banks[k]]) for k in ("Bank1","Bank0"))
    dram=(banks["Bank0"][0],banks["Bank1"][1])
    result={"kind":"synthetic-window-study","status":"blocked","measured":False,"inputs":j["evidence"],
        "assumptions":{"layout_used":128*M,"offset":0,"dram_bounds":dram,"release_boot_services":False},
        "cases":{}}
    for p in m.PAGES:
        result["cases"][str(p)]=model(high,low,p,layout_used=128*M,offset=0,dram_bounds=dram)
    span=banks["Bank2"][1]-high[0][0]
    result["bank2_negative"]={"minimum_joint_span_bytes":span,"limit":16*G,
        "minimum_pa_bits":(banks["Bank2"][1]-1).bit_length(),
        "loader_span_if_incorrectly_added":auto_size(high+[banks["Bank2"]]),
        "xnu_below_base_filter":outside([banks["Bank2"]],high[0][0],dram,4096),
        "eligible_increment":0}
    return result

if __name__=="__main__":
    x=main_report()
    (ROOT/"reports/memory/window.json").write_text(json.dumps(x,sort_keys=True,indent=2)+"\n","utf8")
    print(json.dumps(x["cases"],indent=2))
