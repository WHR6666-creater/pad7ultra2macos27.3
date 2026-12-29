"""Select additional O80/boot sources, then verify each local file against locked blob IDs."""
from upstream import *
from selected import paths

def extra(r):
    s=r["slug"]
    chosen={
      MAIN:["profiles/arch/arm64e/profile.toml","scripts/unixnu/__init__.py","scripts/porting-record.py"],
      ONE:["boards/erhai/board.toml","pins/apple.lock.toml","pins/kernel.lock.toml"],DARWIN:["DarwinBootPkg/Driver/WindowSize.h","DarwinBootPkg/Driver/DarwinBoot.c","DarwinBootPkg/Driver/MemoryWindow.h","Test/test-memory-window.py","Test/test-memory-outside.py"],
      WIN:["drivers/pogo_keyboard_violin/o1pogo.c"],COMMON:["drivers/XringBt/XringConnv3ArbiterCore.h","drivers/XringKeyboard/XringKbdPogoCore.h","drivers/XringKeyboard/XringHallPogoWave35.cpp","soc.toml","dts/xring-o1.dtsi","configs/xring-o1.config","patches/xnu/series",
              "scripts/run-host-tdd.sh","patches/xnu/05-xring-o1-pmap-wc-and-sh-inner.patch",
              "drivers/XringUfs/XringUfs.cpp","drivers/XringUfs/XringUfsBlock.cpp",
              "drivers/XringPogo/NanosicCore.h","drivers/XringPogo/XringHallPogo.cpp",
              "drivers/XringWifi/XringPcie.cpp","drivers/XringWifi/XringMt6639Core.h","drivers/XringBt/XringBtUart.cpp",
              "drivers/XringPower/XringLowBatGuardCore.h","drivers/XringSpi/XringSpi9Core.h",
              "drivers/XringMaliCsf/XringMaliCsfABI.h","drivers/XringMaliCsf/XringMaliCsf.cpp"],
      MU:["Silicon/Xring/O1Pkg/Drivers/O1UfsDxe/O1UfsTransport.h","Silicon/Xring/O1Pkg/Library/O1RamLogLib/O1RamLogLib.c","Silicon/Xring/O1Pkg/O1Pkg.dsc.inc","Silicon/Xring/O1Pkg/O1Pkg.dec",
          "Platforms/Xiaomi/jinghuPkg/Include/DXE.inc","Platforms/Xiaomi/jinghuPkg/jinghu.dec"],
      MI:["platform/O1/memory_layout.h","platform/O1/asic/memory_layout.h"]+["xring-dts/O1/soc/O1"+k for k in (".dtsi","_basic.dts","_cpu.dtsi","_gic.dtsi","_timer.dtsi","_ufs.dtsi","_smmu.dtsi")]+["xring-modules/include/dt-bindings/xring/"+p for p in ("xr-id.h","xr-heaps-dts.h")]+[f"xring-dts/O1/panel/dsi_panel_o80_42_02_0a_p{i}_dualdsi_dsc_cmd.dtsi" for i in (1,2,3)]+["xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_"+p+".dtsi" for p in ("camera_overlay","audio_overlay","vpu_overlay")],
      LINUX:["rootfs-overlay/etc/jinghu-touchd.conf"]}.get(s,[])
    select(r,chosen)
    print(s,len(r["files"]),r["path_errors"],flush=True)
def verify(r):
    base=snapshot(r)
    require(r["remote_resolved"] and SHA.fullmatch(r["resolved_sha"]),"not resolved")
    blobs={}
    if (base/".trees").is_dir():
        blobs={line.split("\t")[1]:line.split("\t")[0].split(" ")[-1] for line in git("ls-tree","-r",r["resolved_sha"],cwd=base/".trees").splitlines()}
    modified=[]
    for p,want in r["files"].items():
        b=(base/p).read_bytes()
        if hashlib.sha256(b).hexdigest()!=want or (blobs and blobs.get(p)!=hashlib.sha1(b"blob %d\0"%len(b)+b).hexdigest()):
            modified.append(p)
    require(not modified, "modified files: "+str(modified))
    r["local_modifications"]=False
    r["checked_utc"]=utc()
    r["verification"]="commit tree blob IDs + SHA-256" if blobs else "raw HTTPS pinned path + local SHA-256"
    r["method"]=r["method"].split(" + selected")[0]+" + selected raw HTTPS"
    lic=(base/"LICENSE").read_text("utf8") if (base/"LICENSE").is_file() else ""
    if "BSD-2-Clause-Patent" in lic or "BSD-2-Clause Plus Patent" in lic:
        r["license"]="BSD-2-Clause-Patent"
    elif lic.startswith("MIT License"):
        r["license"]="MIT"
    r["license_scope"]="root only, file-level terms may differ"
    if r["slug"]==MI:
        if r.get("git_blob_ids") and set(r["git_blob_ids"])==set(r["files"]):
            for s in r["files"]:
                data=(base/s).read_bytes()
                require(r["git_blob_ids"].get(s)==hashlib.sha1(b"blob %d\0"%len(data)+data).hexdigest(),"MiCode drift")
            r["verification"]="selective ls-tree + Git blob IDs + SHA-256"
        r["license_scope"]="root unknown, see SPDX in selected O80/O1 files"
    r["manifest_differences"]=[p["sha"] for p in r["manifest_references"] if "sha" in p and
      p.get("ref",r["expected_ref"])==r["expected_ref"] and p["sha"]!=r["resolved_sha"]]
    require(not r["manifest_differences"],"manifest pin mismatch")
    return len(r["files"])
if __name__=="__main__":
    catalog()
    rows=json.loads(LOCK.read_text("utf-8"))
    if sys.argv[1:]==["--select"]:
        with ThreadPoolExecutor(3) as ex:
            list(ex.map(extra,rows))
        save(rows)
    print("verified",sum(map(verify,rows)))
    if sys.argv[1:]==["--select"]:
        save(rows)
