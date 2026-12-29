"""Parse with the reviewed UniXNU entry points, without fetching, building or saving state."""
import hashlib
import json
import sys
import tomllib
import runpy
from pathlib import Path
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
REVIEWED="988d8affbe863b62a4101cef5164b8acfd1e555e"

def main():
    rows={r["slug"]:r for r in json.loads((ROOT/"repo-lock.json").read_text("utf-8"))}
    main=rows["UniXNU/UniXNU"]
    soc=rows["liang1228/UniXNU-xring-o1-common"]
    if main["resolved_sha"]!=REVIEWED:
        raise ValueError("re-review platform scripts on drift")
    base=ROOT/"refs"/main["slug"]/REVIEWED
    path=ROOT/"refs"/soc["slug"]/soc["resolved_sha"]
    device=ROOT/"boards/jinghu"
    for name in ["porting-record.py", *["unixnu/"+n+".py" for n in ("__init__","config","profiles","feeds","util")]]:
        key="scripts/"+name
        if hashlib.sha256((base/key).read_bytes()).hexdigest()!=main["files"][key]:
            raise ValueError("source changed: "+key)
    # Configuration parsing needs no network, Git helper, or command execution.
    def restrict(event,args):
        if event.startswith(("subprocess.","socket.","os.system","os.exec","os.spawn")):
            raise PermissionError(event)
    sys.addaudithook(restrict)
    sys.dont_write_bytecode=True
    sys.path.append(str(base/"scripts"))
    from unixnu import config,profiles,util
    ctx=config.Context(SimpleNamespace(device=str(device),out=str(ROOT/"build/schema-check"),
        local_module=["soc:xring-o1="+str(path)],local=None,command="status",target=None,
        os="macos-27",jobs=1))
    record=tomllib.loads((device/"porting.toml").read_text("utf8"))
    check=runpy.run_path(str(base/"scripts/porting-record.py"))["validate"]
    check(record,ctx.raw_board,"jinghu")
    feeds=tomllib.loads((device/"feeds.toml").read_text("utf8"))["source"]
    if (ctx.name!="jinghu" or ctx.schema_version!=2 or not ctx.example or
        ctx.soc.path!=path or feeds[0]["commit"]!=soc["resolved_sha"] or
        not profiles.resolve_path(ctx,ctx.board["device_tree"]["source"]).is_file()):
        raise ValueError("unexpected source selection")
    try:
        ctx.refuse_example()
    except util.Error as e:
        if "EXAMPLE" not in str(e):
            raise
    else:
        raise ValueError("must reject incomplete device")
    components=tomllib.loads((base/"components.toml").read_text("utf8"))["component"]
    drift={c["id"]:{"gitlink":main["gitlinks"][c["path"]],"catalog":c["revision"]}
           for c in components if c.get("path") in main["gitlinks"] and c.get("revision") and
           c["revision"]!=main["gitlinks"][c["path"]] and c["id"] in ctx.board["components"]["include"]}
    info=dict(schema=ctx.schema_version,name=ctx.name,arch=ctx.board["arch"]["name"],soc=ctx.soc.name,
              platform=REVIEWED,os_profile=ctx.board["board"]["os_profile"],selected_page=config.active_page_size(ctx),
              os=ctx.board["ipsw"]["version"],build=ctx.board["ipsw"]["build"],device_verified=False,
              porting_areas=len(record["area"]),schema_test="host-verified",catalog_disagreements=drift,
              image="blocked",reasons=["example=true","MMIO incomplete","26C62 artifacts and ABI missing"])
    print(json.dumps(info,indent=2))
    (ROOT/"reports/schema.json").write_text(json.dumps(info,indent=2)+"\n","utf8")
if __name__=="__main__":
    main()
