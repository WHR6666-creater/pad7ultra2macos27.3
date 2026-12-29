"""Integrity and stage labels for locked references. No network unless --fetch-trees."""
from upstream import catalog,ROOT,LOCK,MI,MAIN,MU,ONE,DARWIN,COMMON,VIOLIN,tree,snapshot,output,require,save,git,cleanpath
from references import verify
import hashlib,sys,json,tomllib
P1=ROOT/"reports/p1-lock.json"
HOST_ONLY={
    ONE:["boot/darwin/ErhaiMemoryFdt.c"],
    MU:["Silicon/Xring/O1Pkg/Drivers/O1UfsDxe/O1UfsTransport.h"],
    DARWIN:["DarwinBootPkg/Driver/WindowSize.h","DarwinBootPkg/Driver/MemoryWindow.h"],
    COMMON:["drivers/XringMaliCsf/XringMaliCsfABI.h"],
    "dgibson/dtc":["libfdt/fdt.c","libfdt/fdt_check.c","libfdt/fdt_ro.c"],
}
def main():
    counts,items=catalog()
    rows=json.loads(LOCK.read_text("utf-8"))
    p1=json.loads(P1.read_text("utf-8"))
    require(set(items)=={r["slug"] for r in rows} and len(rows)==10,"scope")
    by={r["slug"]:r for r in rows}
    require(by[DARWIN]["resolved_sha"]==by[MAIN]["gitlinks"]["drivers/DarwinBoot"],"DarwinBoot gitlink")
    feeds=tomllib.loads((snapshot(by[VIOLIN])/"feeds.toml").read_text("utf-8"))["source"]
    files=sum(verify(r) for r in rows)
    require(len(by[MI]["git_blob_ids"])==len(by[MI]["files"]),"incomplete MiCode verification")
    for r in p1:
        slug=r["slug"]
        require(slug in {"dgibson/dtc","apple-oss-distributions/xnu","liang1228/NativeMaliMetal"}
                and r["url"]=="https://github.com/"+slug, "scope")
        db=snapshot(r)/".trees"
        if "--fetch-trees" in sys.argv:
            index=tree(r)
            blobs={l.split("\t")[1]:l.split("\t")[0].split(" ")[-1] for l in index.splitlines()}
            r["git_blob_ids"]={p:blobs[p] for p in r["files"]}
        for p,d in r["files"].items():
            cleanpath(p)
            b=(snapshot(r)/p).read_bytes()
            require(hashlib.sha256(b).hexdigest()==d,"stale source: "+p)
            require(hashlib.sha1(b"blob %d\0"%len(b)+b).hexdigest()==r["git_blob_ids"][p],"blob mismatch: "+p)
        r.update(local_modifications=False,remote_resolved=True,source_obtained=True,availability="selected-source",
            verification="commit tree blob IDs + SHA-256",license={"dgibson/dtc":"GPL-2.0-or-later OR BSD-2-Clause",
            "apple-oss-distributions/xnu":"APSL-2.0 (see individual headers)",
            "liang1228/NativeMaliMetal":"BSD-2-Clause-Patent"}[slug])
        by[slug]=r
    for f in feeds:
        s=f["git"].split("github.com/")[1].removesuffix(".git")
        require(by[s]["resolved_sha"]==f["commit"],"feed pin")
    for r in [*rows,*p1]:
        r["host_only_compile_inputs"]=HOST_ONLY.get(r["slug"],[])
        r["compiled"]=False  # no complete upstream target was built
        r["compile_scope"]="selected host test units only" if r["host_only_compile_inputs"] else "none"
        r["selected_paths"]=sorted(r["files"])
        r["manifest_reference_supplied"]=any("sha" in x for x in r.get("manifest_references",[]))
        if r["slug"]==MI:
            r["path_notes"]={"dt-bindings/xring/platform-specific/memory_layout.h":"platform/O1/memory_layout.h",
                "dt-bindings/xring/platform-specific/asic/memory_layout.h":"platform/O1/asic/memory_layout.h"}
            r["failed_path_probes"]=r.get("failed_path_probes") or r["path_errors"]
            r["path_errors"]={}
        require(not r["path_errors"] and not r.get("errors"),"unresolved paths")
    print(f"P0 {len(items)} repos, {len(rows)} refs, {files} verified files. P1 {len(p1)} repos, {sum(len(r['files']) for r in p1)} verified files.")
    if "--update-lock" in sys.argv:
        save(rows)
        output(P1,p1)
if __name__=="__main__":main()
