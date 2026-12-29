"""Explicit later-stage sources, separate from P0. No driver/firmware binaries."""
from upstream import *
DTC="dgibson/dtc"
METAL="liang1228/NativeMaliMetal"
XNU="apple-oss-distributions/xnu"
def fetch_refs():
    _,_items=catalog()
    rows=json.loads(LOCK.read_text("utf-8"))
    by={r["slug"]:r for r in rows}
    require(set(by)==set(_items) and all(r["remote_resolved"] for r in rows),"P0 missing")
    feed=next(f for f in by[VIOLIN]["feeds"] if f["name"]=="NativeMaliMetal")
    require(feed["git"]=="https://github.com/"+METAL+".git","GPU mismatch")
    os_pin=tomllib.loads((snapshot(by[MAIN])/"profiles/os/macos-27.3-26C5035r/profile.toml").read_text("utf8"))["os"]
    apple=os_pin["xnu_revision"]
    target=ROOT/"reports"/"p1-lock.json"
    previous=json.loads(target.read_text("utf8")) if target.exists() else []
    entries=[]
    for slug,ref,pinned,files in [
        (DTC,"HEAD",None,["libfdt/"+p for p in ("libfdt_env.h","libfdt.h","libfdt_internal.h","fdt.h","fdt.c","fdt_ro.c","fdt_check.c")]),
        (METAL,"violin:feeds",feed["commit"],["README.md","LICENSE","runtime/include/nm_mali_xring_backend.hpp","runner-ios/include/xring_mali_transport.hpp"]),
        (XNU,"refs/tags/xnu-"+os_pin["xnu_version"],apple,["osfmk/arm/pmap/pmap_data.c","osfmk/arm/pmap/pmap_data.h","osfmk/arm64/arm_vm_init.c","osfmk/vm/vm_page.h","osfmk/arm64/proc_reg.h","osfmk/arm/pmap.h"])]:
        url="https://github.com/"+slug+".git"
        if slug!=METAL:
            sha,annotation=resolve(git("ls-remote",url,ref,ref+"^{}"),ref)
            if pinned: require(sha==pinned,"XNU mismatch")
        else:
            sha,annotation=pinned,None
        row=dict(slug=slug,url=url.removesuffix(".git"),expected_ref=ref,resolved_sha=sha,annotated_tag_sha=annotation,
                 checked_utc=utc(),method="anonymous HTTPS",files={},path_errors={},compiled=False)
        if slug==METAL:
            data=tree(row)
            print([x.split("\t")[-1] for x in data.splitlines() if re.search(r"(ABI.*\.h|LICENSE.*|^.*\.toml)$",x)][:16])
        select(row,files)
        entries.append(row)
        print(slug,sha,len(row["files"]),row["path_errors"],flush=True)
    if previous and previous!=entries:
        output(ROOT/"reports"/"lock-history"/("p1-"+hashlib.sha256(target.read_bytes()).hexdigest()[:16]+".json"),previous)
    output(target,entries)
if __name__=="__main__":
    fetch_refs()
