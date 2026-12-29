"""Fetch only tree entries for the selected MiCode files. Compare all Git blob IDs."""
from upstream import *
from references import verify
import collections
def micode(row):
    base=snapshot(row)
    db=base/".metadata"
    url=row["url"]+".git"
    if not db.exists():
        git("init","--bare",str(db))
        git("remote","add","origin",url,cwd=db)
        git("config","remote.origin.promisor","true",cwd=db)
        git("config","remote.origin.partialclonefilter","tree:0",cwd=db)
    require(git("remote","get-url","origin",cwd=db).strip()==url,"remote drift")
    sha=row["resolved_sha"]
    if not (db/"FETCH_HEAD").is_file() or not (db/"FETCH_HEAD").read_text("utf8").startswith(sha):
        git("fetch","--filter=tree:0","--depth=1","--no-recurse-submodules","--no-tags","origin",sha,cwd=db)
    blobs={}
    for folder in sorted(set(p.rpartition("/")[0] for p in row["files"])):
        data=git("ls-tree",sha+":"+folder+"/",cwd=db)
        for line in data.splitlines():
            mode,typ,tail=line.split(" ",2)
            h,name=tail.split("\t")
            if typ=="blob" and mode in ("100644","100755"):
                blobs[folder+"/"+name]=h
    checked={}
    for p in row["files"]:
        b=(base/p).read_bytes()
        require(blobs.get(p)==hashlib.sha1(b"blob %d\0"%len(b)+b).hexdigest(),p)
        checked[p]=blobs[p]
    row["git_blob_ids"]=checked
    row["verification"]="selective ls-tree + Git blob IDs + SHA-256"
    print("MiCode verified",len(checked),flush=True)
if __name__=="__main__":
    rows=json.loads(LOCK.read_text("utf8"))
    row=next(r for r in rows if r["slug"]==MI)
    micode(row)
    save(rows)
