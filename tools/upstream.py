"""Bounded, opt-in anonymous P0 inspection. No checkouts, submodule updates or builds."""
import os, sys, subprocess as sp, time, re, hashlib, json, tomllib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
if __package__:
    from .catalog import ROOT, catalog, SHA, require
else:
    from catalog import ROOT, catalog, SHA, require

REF = ROOT/"refs"
LOCK = ROOT/"repo-lock.json"
MAIN = "UniXNU/UniXNU"
DARWIN = "UniXNU/DarwinBoot"
VIOLIN = "liang1228/UniXNU-violin"
COMMON = "liang1228/UniXNU-xring-o1-common"
ONE = "yzddmr6/onepluspad-2pro-macos"
MI = "MiCode/Xiaomi_Kernel_OpenSource"
MU = "ayyy7128/Mu-XringO1"
LINUX = "ayyy7128/jinghu-linux"
WIN = "ayyy7128/O1-WoA-Drivers"
ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1",
           GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="https", GCM_INTERACTIVE="Never")
def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
def output(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".new")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True)+"\n","utf-8")
    tmp.replace(path)
def run(*args, cwd=ROOT, limit=32):
    try:
        res=sp.run(args,cwd=cwd,env=ENV,capture_output=True,timeout=limit)
    except sp.TimeoutExpired:
        raise ValueError("timeout "+str(limit)+"s") from None
    if res.returncode:
        err=res.stderr.decode("utf8","replace").strip()
        err=err.replace(str(ROOT),"<project>").replace(str(Path.home()),"<home>")
        raise ValueError(err[:600] or "exit "+str(res.returncode))
    return res.stdout

def git(*args,cwd=ROOT):
    return run("git","-c","credential.helper=","-c","http.followRedirects=false",
        "-c","http.lowSpeedTime=12","-c","http.lowSpeedLimit=512","-c","protocol.version=2",
        "-c","core.hooksPath=NUL",*args,cwd=cwd).decode("utf8")

def resolve(line,ref):
    found={}
    for s in line.splitlines():
        sha,name=s.split("\t")
        require(SHA.fullmatch(sha) and name not in found,"bad remote result")
        found[name]=sha
    require(ref in found,"remote ref missing")
    return found.get(ref+"^{}",found[ref]), found[ref] if ref+"^{}" in found else None

def snapshot(row):
    return REF/row["slug"]/(row["resolved_sha"] or "unresolved")

def cleanpath(s):
    require(re.fullmatch(r"[a-zA-Z0-9_./+-]+",s) and not any(
        part in {"",".","..",".git"} for part in s.split("/")), "bad path")
    require(s.endswith((".c",".h",".cpp",".inc",".py",".md",".txt",".toml",".dts",".dtsi",
        ".dtso",".inf",".dsc",".dec",".fdf",".config",".sh",".patch",".rs",".yaml",".json",".conf",".hxx",".hpp",
        ".gitmodules","defconfig","series")) or s in {"LICENSE","COPYING","unixnu","Makefile"}, "non-source")

def raw(row,s):
    cleanpath(s)
    sha=row["resolved_sha"]
    require(SHA.fullmatch(sha),"invalid pin")
    dest=snapshot(row)/s
    if dest.exists():
        b=dest.read_bytes()
    else:
        url=f"https://raw.githubusercontent.com/{row['slug']}/{sha}/{s}"
        b=run("curl.exe","--silent","--show-error","--fail","--proto","=https",
            "--max-time","22","--max-filesize","1048576","--connect-timeout","7",url,limit=50)
        require(0<len(b)<=1048576 and b"\x00" not in b and not b.lower().startswith((b"<!doctype",b"<html",b"version https://git-lfs")), "non-text")
        b.decode("utf-8-sig")
        idx=snapshot(row)/".index"
        if idx.exists():
            ids={x.split("\t")[-1]:x.split("\t")[0].split()[-1] for x in idx.read_text("utf-8").splitlines()}
            require(ids.get(s)==hashlib.sha1(b"blob %d\0"%len(b)+b).hexdigest(),"remote blob mismatch")
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(b)
    return hashlib.sha256(b).hexdigest()

def tree(row):
    # Only a single commit and tree objects. Never populate a working tree.
    dest=snapshot(row)
    db=dest/".trees"
    if not db.exists():
        git("init","--bare",str(db))
    sha=row["resolved_sha"]
    if not (dest/".index").exists():
        git("fetch","--depth=1","--no-tags","--no-recurse-submodules","--filter=blob:none",
            row["url"]+".git",sha,cwd=db)
        data=git("ls-tree","-r",sha,cwd=db)
        (dest/".index").write_text(data,encoding="utf-8")
    else:
        data=git("ls-tree","-r",sha,cwd=db)
    return data
def select(row, paths):
    def one(p):
        try:
            return p, raw(row,p), None
        except (OSError,ValueError) as e:
            return p, None, str(e)[:400]
    with ThreadPoolExecutor(4) as ex:
        for p,digest,error in ex.map(one,sorted(set(paths))):
            if error:
                row["path_errors"][p]=error
            else:
                row["path_errors"].pop(p,None)
                row["files"][p]=digest
    row["source_obtained"]=any(p.endswith((".c",".py",".cpp",".inc",".h",".toml",".dtsi",".dtso",".dts")) for p in row["files"])
    row["local_modifications"]=False if row["files"] else None
def pins(item):
    slug=item["slug"]
    return [p["ref"] for p in item["reference_points"] if "ref" in p] or [
        {DARWIN:"parent:gitlink", COMMON:"parent:feeds.toml"}.get(slug,"HEAD")]

def fetch(item,ref,pin=None):
    slug=item["slug"]
    row=dict(slug=slug,url=item["url"],expected_ref=ref,manifest_references=item["reference_points"],
        resolved_sha=None,checked_utc=utc(),availability="unresolved",method="HTTPS git ls-remote",
        license="unknown",inspect=item.get("inspect",[]),local_modifications=None,
        remote_resolved=False,source_obtained=False,compiled=False,errors=[],path_errors={},files={})
    try:
        if ref.startswith("parent:"):
            row["method"]="parent pin + HTTPS git fetch --filter=blob:none"
            require(pin and SHA.fullmatch(pin),"unresolved parent dependency")
            row["resolved_sha"]=pin
        else:
            line=git("ls-remote",row["url"]+".git",ref,ref+"^{}") if ref!="HEAD" else git("ls-remote",row["url"]+".git","HEAD")
            row["resolved_sha"],row["annotated_tag_sha"]=resolve(line,ref)
            row.update(availability="resolved",remote_resolved=True)
        if slug!=MI:
            try:
                data=tree(row)
                row["gitlinks"]={line.split("\t")[1]:line.split(" ")[2].split("\t")[0]
                                for line in data.splitlines() if line.startswith("160000 commit ")}
                row.update(availability="resolved",remote_resolved=True)
            except (ValueError,OSError) as e:
                row["errors"].append("ls-tree: "+str(e))
                data=""
            paths=[x.split("\t")[-1] for x in data.splitlines()]
            chosen=[p for p in paths if "/" not in p and p in {"LICENSE","LICENSE.md","LICENSE.txt","COPYING",".gitmodules","README.md","board.toml","porting.toml","feeds.toml","components.toml","unixnu"}]
            chosen+={ONE:["boot/darwin/ErhaiMemoryFdt.c","tools/erhai-memory.py","CHANGELOG.md","docs/ARCHITECTURE.md"],
                MU:item.get("inspect",[])[:1],LINUX:["tools/jinghu-touchd/jinghu-touchd.c"],
                MAIN:[".gitmodules","examples/device/board.toml"],VIOLIN:["feeds.toml","board.toml","porting.toml"]}.get(slug,[])
            select(row,chosen or ["README.md"])
        else:
            base=item["inspect"][0]+"/"
            select(row,[base+p for p in ("o80_pad_overlay.dtso","o80_pad_charger_overlay.dtsi","o80_pad_charger_mca_overlay.dtsi")]+[item["inspect"][1]])
        if row["source_obtained"]:
            row.update(availability="selected-source",remote_resolved=True)
    except (ValueError,OSError) as e:
        row["errors"].append(str(e))
    print(slug,ref,row["resolved_sha"],len(row["files"]),row["errors"],row["path_errors"],flush=True)
    return row

def save(rows):
    old=json.loads(LOCK.read_text("utf-8")) if LOCK.exists() else []
    if old and old!=rows:
        history=ROOT/"reports"/"lock-history"
        ident=hashlib.sha256(LOCK.read_bytes()).hexdigest()[:16]
        output(history/(ident+".json"),old)
        prev={(r["slug"],r["expected_ref"]):r["resolved_sha"] for r in old}
        output(history/(ident+".diff.json"),[dict(slug=r["slug"],ref=r["expected_ref"],
            prior=prev.get((r["slug"],r["expected_ref"])),current=r["resolved_sha"]) for r in rows
            if prev.get((r["slug"],r["expected_ref"])) != r["resolved_sha"]])
    output(LOCK,rows)
def initial():
    counts,items=catalog()
    output(ROOT/"reports"/"catalog.json",counts)
    queue=[(items[k],r) for k in (ONE,MAIN,VIOLIN,MU,LINUX,WIN,MI) for r in pins(items[k])]
    with ThreadPoolExecutor(4) as ex:
        rows=list(ex.map(lambda x:fetch(*x),queue))
    save(rows)
    for r in rows:
        if r["slug"]==MAIN: print("gitlinks",r.get("gitlinks"))
        if r["slug"]==VIOLIN and "feeds.toml" in r["files"]:
            print((snapshot(r)/"feeds.toml").read_text("utf-8")[:3200])
if __name__=="__main__" and sys.argv[1:]==["--first-pass"]:
    initial()
