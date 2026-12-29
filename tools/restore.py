"""Recheck a frozen local lock or restore selected immutable source excerpts one project at a time."""
from pathlib import Path
import argparse,json,hashlib
from upstream import (ROOT,LOCK,MI,SHA,REF,require,catalog,raw,tree,cleanpath,snapshot)
from verify_micode import micode

def selected(name):
    _,scope=catalog()
    allowed=set(scope)|{"dgibson/dtc","apple-oss-distributions/xnu","liang1228/NativeMaliMetal"}
    require(name in allowed,"unlisted source")
    inputs=json.loads(LOCK.read_text("utf8"))+json.loads((ROOT/"reports/p1-lock.json").read_text("utf8"))
    chosen=[r for r in inputs if r["slug"]==name]
    require(chosen,"not locked")
    for row in chosen:
        require(row["url"]=="https://github.com/"+name and SHA.fullmatch(row["resolved_sha"]),"source identity")
        require(0<len(row["files"])<=40,"selection count")
        for p,want in row["files"].items():
            cleanpath(p)
            require(len(want)==64 and all(c in "0123456789abcdef" for c in want),"checksum")
            require((snapshot(row)/p).resolve().is_relative_to(REF.resolve()),"path outside refs")
    return chosen

def restore(row,online=False):
    """Existing mismatches stop here. Never overwrite local source edits."""
    for p,want in row["files"].items():
        file=snapshot(row)/p
        if not file.is_file():
            require(online,"missing "+p)
            require(raw(row,p)==want,"download hash mismatch: "+p)
        require(hashlib.sha256(file.read_bytes()).hexdigest()==want,"edited file: "+p)
    if online:
        if row["slug"]==MI: micode(row)
        else:
            blobs={l.split("\t")[1]:l.split("\t")[0].split(" ")[-1] for l in tree(row).splitlines()}
            for p in row["files"]:
                b=(snapshot(row)/p).read_bytes()
                require(blobs[p]==hashlib.sha1(b"blob %d\0"%len(b)+b).hexdigest(),"blob mismatch: "+p)
    return len(row["files"])

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("slug")
    ap.add_argument("--online",action="store_true")
    args=ap.parse_args()
    for r in selected(args.slug):
        print(r["resolved_sha"],restore(r,args.online))
