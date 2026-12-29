"""Acquire dependencies only from the locked parent snapshots."""
from upstream import *

def paths(row,pat):
    treefile=snapshot(row)/".index"
    if not treefile.exists():
        return []
    return [line.split("\t")[-1] for line in treefile.read_text("utf-8").splitlines()
        if re.search(pat,line.split("\t")[-1])]

def more(r):
    s=r["slug"]
    files=[]
    if s==ONE:
        files=paths(r,r"^(boot/darwin/(DarwinLoader.c|MemoryHandoff.inc|ErhaiMemoryFdt.h)|tests/boot/.*memory.*\.(c|py)|kernel/patches/.*/local/.*(outside-memory|memory-window).*patch)$")
    if s==MAIN:
        files=paths(r,r"^(examples/device/(README.md|porting.toml|feeds.toml|dts/board.dts|configs/example_defconfig)|scripts/unixnu/(profiles|config|components|devicetree|feeds|tree|util|cli)\.py|profiles/os/macos-.*/(profile.toml|patches/xnu/series|patches/xnu-12377/window-.*patch)|patches/xnu-12377/zzx-pmap-sync-64bit-pa.patch)$")
    if s==VIOLIN: files=["configs/violin_macos_defconfig","dts/violin.dts"]
    if s==MU:
        files=["Platforms/Xiaomi/jinghuPkg/jinghu.dsc"]+paths(r,r"/(O1(Fdt|Gop|Ufs)Dxe)\.c$")
    if s==WIN: files=["drivers/touch/goodix_7997f_jinghu/o1touch.c"]
    if s==LINUX: files=["uefi/O1LinuxBoot/O1LinuxBoot.c"]
    if s==MI:
        files=[r["inspect"][0]+"/o80_pad"+p+".dtsi" for p in ["","_display_overlay","_wifi_overlay","_bt_overlay","_memory","_pinctrl","_uefi_pinctrl","_thermal_overlay"]]+["xring-dts/O1/overlay/product/product.dtsi"]
    select(r,files)
    print(s,len(r["files"]),r["path_errors"],flush=True)
def second():
    _,items=catalog()
    rows=json.loads(LOCK.read_text("utf-8"))
    by={r["slug"]:r for r in rows}
    main,violin=by[MAIN],by[VIOLIN]
    require('url = https://github.com/UniXNU/DarwinBoot.git' in (snapshot(main)/".gitmodules").read_text("utf8"),"module mismatch")
    feeds=tomllib.loads((snapshot(violin)/"feeds.toml").read_text("utf8"))["source"]
    violin["feeds"]=feeds
    cs=[s["commit"] for s in feeds if s["git"]==items[COMMON]["url"]+".git" and s["kind"]=="soc"]
    require(len(cs)==1,"ambiguous feed")
    for slug,pin,parent in [(DARWIN,main["gitlinks"]["drivers/DarwinBoot"],main),(COMMON,cs[0],violin)]:
        if slug not in by:
            row=fetch(items[slug],pins(items[slug])[0],pin)
            row["parent_sha"]=parent["resolved_sha"]
            rows.append(row)
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(more,rows))
    save(rows)
if __name__=="__main__":
    second()
