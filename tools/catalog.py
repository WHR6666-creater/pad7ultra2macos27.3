"""Local validation of the supplied research manifest. No network or Git operations."""
from pathlib import Path
from collections import Counter
import json
import re

ROOT = Path(__file__).resolve().parents[1]
CAT = ROOT / "fixtures" / "repositories.json"
P0 = {"ayyy7128/Mu-XringO1", "ayyy7128/jinghu-linux", "ayyy7128/O1-WoA-Drivers",
      "MiCode/Xiaomi_Kernel_OpenSource", "UniXNU/UniXNU", "UniXNU/DarwinBoot",
      "liang1228/UniXNU-violin", "liang1228/UniXNU-xring-o1-common",
      "yzddmr6/onepluspad-2pro-macos"}
SHA = re.compile(r"[0-9a-f]{40}")

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def unique(pairs):
    require(len(pairs) == len(dict(pairs)), "duplicate JSON field")
    return dict(pairs)

def catalog(path=CAT):
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    return validate(data)

def validate(data):
    require(type(data) is dict and type(data.get("schema_version")) is int
            and data["schema_version"] == 1, "schema")
    target = data.get("target")
    require(isinstance(target, dict) and all(target.get(k) == v for k,v in
            dict(board="O80", codename="jinghu", preferred_build="26C62",
                 ram_sku_gb=12, storage_sku_gb=512, soc="XRING O1", os="macOS 27.3",
                 execution="native XNU",device_verified=False).items()), "target")
    repos = data.get("repositories")
    require(isinstance(repos, list) and isinstance(data.get("groups"),dict), "repositories")
    seen, counts, selected, indexed = set(), Counter(), {}, Counter()
    for item in repos:
        require(isinstance(item,dict), "entry")
        name = item.get("slug")
        require(isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9-]+/[\w.-]+",name,re.ASCII)
                and name.split("/")[1] not in {".",".."} and name.casefold() not in seen, "slug/duplicate")
        seen.add(name.casefold())
        require(item.get("url") == "https://github.com/"+name, "url "+name)
        require(item.get("group") in data["groups"] and isinstance(item.get("source"),str)
                and re.fullmatch(r"https://(?:github\.com|unixnu\.com)/[\w./-]+",item["source"]), "source")
        priority, evidence = item.get("priority"), item.get("evidence")
        require(priority in {"P0","P1","P2","Lead","Index"} and evidence in
          {"repository-page","parent-manifest","conflicting-metadata","issue-only","device-index-only"}, "classification")
        if priority == "Index":
            require(item.get("source")==data["indexes"][item["device"]]["source"] and evidence=="device-index-only","index")
            indexed[item["device"]] += 1
        require(item.get("first_pass") == ("metadata-and-selected-source" if priority=="P0" else "skip"), "scope")
        require(isinstance(item.get("reference_points", [] if priority=="Index" else None), list), "references")
        for ref in item.get("reference_points",[]):
            require(isinstance(ref,dict) and ("ref" in ref or "sha" in ref), "reference")
            if "sha" in ref:
                require(isinstance(ref["sha"],str) and SHA.fullmatch(ref["sha"]) and int(ref["sha"],16), "SHA")
            if "ref" in ref:
                r = ref["ref"]
                require(isinstance(r,str) and re.fullmatch(r"refs/(?:heads|tags)/[\w./-]+",r,re.ASCII)
                        and ".." not in r and not r.endswith(".")
                        and all(s and not s.startswith(".") and not s.endswith(".lock") for s in r.split("/")), "ref")
        require(isinstance(item.get("inspect",[]),list) and all(
            isinstance(p,str) and re.fullmatch(r"[\w./-]+",p,re.ASCII) and not p.startswith("/")
            and ".." not in p.split("/") for p in item.get("inspect",[])), "inspect")
        counts.update(["unique", priority, evidence])
        if priority=="P0":
            selected[name] = item
    require(counts == data.get("counts") and indexed == {k:v["added"] for k,v in data["indexes"].items()}, "counts")
    require(set(selected)==P0, "P0 allowlist")
    return dict(counts), selected

if __name__ == "__main__":
    print(json.dumps(catalog()[0], sort_keys=True))
