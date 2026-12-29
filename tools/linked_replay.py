"""End-to-end O80-shaped regression. No capture or bootable image is generated."""
import json, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))
from fixtures.fdt.make_fixture import build_dtb,u32,u64,descriptor
from tools.jinghu_fdt import to_snapshot
from tools.jinghu_memory import audit,need,write_report,intersect,interval,deficit
from tools.source_memory import re_extract
from hashlib import sha256

def fixture(policy):
    # Source-based shape with deliberate counterexamples, never a claimed hardware snapshot.
    banks=policy["banks_from_comments"]
    cells={"#address-cells":u32(2),"#size-cells":u32(2)}
    reg=b"".join(u64(banks[k][0],banks[k][1]-banks[k][0]) for k in ("Bank0","Bank1","Bank2"))
    start=banks["Bank0"][0]
    body={"/":dict(cells,**{"compatible":b"synthetic,jinghu-o80\0","jinghu,synthetic":b""}),
        "/memory@0":{"reg":reg,"device_type":b"memory\0"},
        "/reserved-memory":dict(cells,ranges=b""),
        "/chosen":{}}
    areas=policy["descriptor_table"]
    heap=next(r for r in areas if r["name"]=="DXE Heap")
    main=next(r for r in areas if r["name"]=="System RAM Main")
    display=next(r for r in areas if r["name"]=="Display Reserved")
    low=next(r for r in areas if r["name"]=="Low RAM 1")
    body["/reserved-memory/display"]={"reg":u64(display["start"],display["end"]-display["start"]),"no-map":b""}
    # Simulate a one-byte low-memory reservation and a DMA allocation within conventional memory.
    body["/reserved-memory/dma"]={"compatible":b"shared-dma-pool\0","size":u64(65536),
         "alignment":u64(65536),"alloc-ranges":u64(main["start"],main["end"]-main["start"])}
    dtb=build_dtb(body,[(low["start"]+32769,1)])
    # Firmware mistakenly labels every bank conventional. The static cap still removes every hole.
    efi=b"".join(descriptor(7,a,(b-a)//4096) for a,b in (banks[k] for k in ("Bank0","Bank1","Bank2")))
    identification=dict(kind="synthetic",device="jinghu",board="O80",firmware="emulated-o80",capture_id="linked-01")
    metadata=dict(**identification,schema_version=1,build="26C62",source="shape-regression",page_size=4096,
        installed_bytes=12<<30,compatible="synthetic,jinghu-o80",live=[],bank_by_reg={"/memory@0":["Bank0","Bank1","Bank2"]},
        dtb=dict(identification,start=heap["start"],sha256=sha256(dtb).hexdigest()),
        efi=dict(identification,start=heap["start"]+65536,sha256=sha256(efi).hexdigest(),descriptor_version=1,
                 descriptor_size=48,byteorder="little"),
        dynamic={"/reserved-memory/dma":dict(start=main["start"]+65536,size=65536,capture_id="linked-01",
                                              source="shape-regression",firmware="emulated-o80")})
    return dtb,efi,metadata

def main():
    out=ROOT/"reports/memory/linked"
    write_report({"status":"blocked","reasons":["incomplete"]},out)
    policy=re_extract(json.loads((ROOT/"repo-lock.json").read_text("utf8")))
    snap=to_snapshot(*fixture(policy))
    snap.update(expected_firmware=snap["firmware"],mu_commit=policy["evidence"][0]["sha"])
    result=audit(snap)
    need(result["status"]=="evaluated",str(result.get("reasons")))
    for p,facts in result["pages"].items():
        expected=policy["counterfactuals"][p]["static_no_heap"]["bytes"]-65536-int(p)
        need(facts["handoff_candidate_bytes"]==expected,"E_EXTRA_GRANT")
        need(facts["banks"]["Bank2"]["bytes"]==0,"E_BANK2")
    for k,v in (("mu_commit","0"*40),("expected_firmware","other")):
        need(audit({**snap,k:v})["status"]=="blocked","E_VERSION_FAIL_OPEN")
    snap["ram"][2]["bank"]="Bank1"
    need(audit(snap)["status"]=="blocked","E_BANK_LABEL")
    write_report(result,out)
    print("DTB + EFI + static ownership ceiling: 2 layouts and 3 rejection cases passed")
if __name__=="__main__":main()
