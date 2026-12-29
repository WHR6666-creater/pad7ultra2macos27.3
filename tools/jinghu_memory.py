"""Offline O80 ownership audit. Addresses are uint64, ranges are half-open."""
import argparse
import json
import os
import re
import tempfile
from pathlib import Path

MAX = (1 << 64) - 1
GIB = 1 << 30
BANKS = ("Bank0", "Bank1", "Bank2")
PAGES = (4096, 16384)
IDENTITY = {"device": "jinghu", "board": "O80", "build": "26C62"}


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def u64(x):
    if isinstance(x, str) and re.fullmatch(r"(?:0[xX][0-9a-fA-F]{1,16}|[0-9]{1,20})", x):
        x = int(x, 16 if x.lower().startswith("0x") else 10)
    need(type(x) is int and 0 <= x <= MAX, "E_UINT64")
    return x


def text(x):
    need(isinstance(x, str) and x.strip() and len(x) <= 512 and x.isprintable(), "E_TEXT")
    return x


def identity(x):
    value = text(x).strip()
    need(value.casefold() not in {"unknown","null","none","n/a","?","missing","unavailable","未知"}, "E_IDENTITY")
    return value


def unique(pairs):
    result = dict(pairs)
    need(len(result) == len(pairs), "E_DUPLICATE_KEY")
    return result


def interval(row):
    a = u64(row.get("start"))
    need(("end" in row) != ("size" in row), "E_END_OR_SIZE")
    b = u64(row["end"]) if "end" in row else u64(a + u64(row["size"]))
    need(a < b, "E_EMPTY_OR_REVERSED")
    return a, b


def merge(rows):
    out = []
    for a, b in sorted((a,b) for a,b in rows):
        need(u64(a) < u64(b), "E_INTERVAL")
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def intersect(left, right):
    left, right = merge(left), merge(right)
    out = []
    i = j = 0
    while i < len(left) and j < len(right):
        a,b = left[i]
        c,d = right[j]
        lo,hi = max(a,c),min(b,d)
        if lo < hi:
            out.append((lo,hi))
        if b <= d:
            i += 1
        else:
            j += 1
    return out


def subtract(rows, cuts):
    out = []
    cuts = merge(cuts)
    j = 0
    for a,b in merge(rows):
        while j < len(cuts) and cuts[j][1] <= a:
            j += 1
        while j < len(cuts) and cuts[j][0] < b:
            c,d = cuts[j]
            if a < c:
                out.append((a,c))
            a = max(a,d)
            if a >= b:
                break
            j += 1
        if a < b:
            out.append((a,b))
    return out


def align(rows, page):
    need(page in PAGES and type(page) is int, "E_PAGE")
    out = []
    for a,b in merge(rows):
        lo,hi = (a+page-1)//page*page,b//page*page
        if lo < hi:
            out.append((lo,hi))
    return out


def total(ranges):
    return sum(b-a for a,b in merge(ranges))


def encoded(ranges):
    return [{"start": hex(a), "end": hex(b), "bytes": b-a} for a,b in merge(ranges)]


def deficit(n):
    return {str(g):max(g*GIB-n,0) for g in (10,11)}


def blocked(*reasons):
    return {"status":"blocked","reasons":sorted(set(reasons)),"xnu_owned_bytes":None,
            "runtime_free_bytes":None,"device_verified":False,"handoff_candidate_bytes":None}


def audit(data):
    """Malformed snapshots raise ValueError. Conflicting evidence produces no candidates."""
    need(isinstance(data,dict), "E_SNAPSHOT")
    need(type(data.get("schema_version")) is int and data["schema_version"] == 1, "E_SCHEMA")
    need(data.get("kind") in ("synthetic","capture"), "E_KIND")
    why = ["E_"+k.upper() for k,v in IDENTITY.items() if data.get(k)!=v]
    if why:
        return blocked(*why)
    kind = data["kind"]
    src = identity(data.get("source"))
    fw = identity(data.get("firmware"))
    if kind=="capture":
        identity(data.get("capture_id"))
    if data.get("expected_firmware",fw) != fw:
        return blocked("E_FIRMWARE_MISMATCH")
    if data.get("blocked") or data.get("unresolved"):
        return blocked("E_UNRESOLVED")
    page = u64(data.get("page_size"))
    need(page in PAGES,"E_PAGE")
    installed = u64(data.get("installed_bytes"))
    need(0 < installed <= 12*GIB and (kind=="synthetic" or installed==12*GIB), "E_SKU")
    banks = {k:[] for k in BANKS}
    allowed, denied, exclusions, records = [], [], [], []
    ram_positive, ram_negative = [], []
    for group in ("ram","windows","exclude"):
        group_rows = data.get(group)
        need(isinstance(group_rows,list) and len(group_rows)<=8192, "E_LIST_"+group)
        need(group=="exclude" or group_rows, "E_MISSING_"+group)
        for row in group_rows:
            need(isinstance(row,dict), "E_RECORD")
            a,b = interval(row)
            source = identity(row.get("source"))
            for field in (*IDENTITY,"firmware","kind","capture_id"):
                if field in row and row[field]!=data.get(field):
                    why.append("E_SOURCE_"+field.upper())
            for key,expected in (("installed_bytes",installed),("page_size",page)):
                if key in row and u64(row[key])!=expected:
                    why.append("E_SOURCE_"+key.upper())
            entry = dict(group=group,source=source,start=hex(a),end=hex(b))
            if group=="ram":
                bank = row.get("bank")
                need(bank in BANKS, "E_BANK")
                banks[bank].append((a,b))
                entry["bank"] = bank
                known = row.get("owner","declared")=="declared"
                (ram_positive if known else ram_negative).append((a,b))
                if bank=="Bank2" or not known:
                    entry["reason"] = "Bank2 未证实所有权" if bank=="Bank2" else "RAM 所有权未知"
                    exclusions.append((a,b))
            elif group=="windows":
                owner = text(row.get("owner"))
                entry["owner"] = owner
                attr = u64(row.get("attributes",8))
                if "attributes" in row:
                    entry["attributes"]=hex(attr)
                permitted = (attr & 8) and not (attr & ~0x1001f)
                if kind=="capture" and "attributes" not in row:
                    why.append("E_MISSING_EFI_ATTRIBUTES")
                if owner=="conventional" and row.get("runtime",False) is False and permitted:
                    allowed.append((a,b))
                else:
                    denied.append((a,b))
                    exclusions.append((a,b))
                    entry["reason"] = "未许可类型、受限属性或运行时服务 "+owner
            else:
                entry["reason"] = text(row.get("reason"))
                exclusions.append((a,b))
            records.append(entry)
    for i,k in enumerate(BANKS):
        for other in BANKS[:i]:
            if intersect(banks[k],banks[other]):
                why.append("E_BANK_OVERLAP_"+other+"_"+k)
    if intersect(allowed,denied) or intersect(ram_positive,ram_negative):
        why.append("E_OWNER_CONFLICT")
    declared = merge(p for runs in banks.values() for p in runs)
    if total(declared)>installed:
        why.append("E_EXCEEDS_INSTALLED")
    if not allowed:
        why.append("E_NO_CONVENTIONAL")
    records.sort(key=lambda x:(int(x["start"],16),int(x["end"],16),x["group"],json.dumps(x,sort_keys=True)))
    details = dict(kind=kind,board="O80",device="jinghu",firmware=fw,build=data["build"],
                   input_page_size=page,source=src,installed_bytes=installed,
                   records=records,declared_ram_bytes=total(declared))
    if "capture_id" in data:
        details["capture_id"]=identity(data["capture_id"])
    if why:
        return {**details,**blocked(*why)}
    if kind=="capture" or "mu_commit" in data:
        # Pin a ceiling, never extend firmware permission. No board addresses as defaults.
        try:
            if __package__:
                from . import source_memory as source_map
            else:
                import source_memory as source_map
            policy = source_map.re_extract(json.loads((source_map.ROOT/"repo-lock.json").read_text("utf8")))
            commit = policy["evidence"][0]["sha"]
            if data.get("mu_commit") != commit or data.get("expected_firmware") != fw:
                return blocked("E_STATIC_BINDING")
            if policy["differences"]["conv_conflicts"]:
                return blocked("E_STATIC_CONFLICT")
            for name in BANKS:
                if subtract(banks[name],[policy["banks_from_comments"][name]]):
                    return blocked("E_BANK_IDENTITY")
            floor=[(u64(x["start"]),u64(x["end"])) for x in policy["static_after_fixed_and_heap"]]
        except (OSError,KeyError,TypeError,IndexError,ValueError):
            return blocked("E_STATIC_SOURCE")
        details["mu_commit"]=commit
        for a,b in subtract(intersect(declared,allowed),floor):
            exclusions.append((a,b))
            records.append(dict(group="exclude",start=hex(a),end=hex(b),source="Mu+MiCode "+commit[:12],
                                reason="锁定静态上限之外或 DXE 堆"))
        records.sort(key=lambda row:(int(row["start"],16),int(row["end"],16),row["group"]))
    raw = intersect(declared,allowed)
    rest = subtract(raw,exclusions)
    if not rest:
        return {**details,**blocked("E_NO_CANDIDATE")}
    pages = {}
    for p in PAGES:
        by_bank = {}
        for k in BANKS:
            runs = align(intersect(rest,banks[k]),p)
            by_bank[k] = dict(bytes=total(runs),ranges=encoded(runs))
        usable = sum(v["bytes"] for v in by_bank.values())
        pages[str(p)] = dict(banks=by_bank,handoff_candidate_bytes=usable,alignment_loss_bytes=total(rest)-usable,
                             deficit_bytes=deficit(usable))
    if kind=="capture" and not pages[str(page)]["handoff_candidate_bytes"]:
        return {**details,**blocked("E_NO_FULL_PAGE")}
    return dict(**details,status="evaluated",reasons=[],device_verified=False,xnu_owned_bytes=None,
                runtime_free_bytes=None,static_union_bytes=total(raw),static_ranges=encoded(raw),
                dropped_outside_ram=encoded(subtract(allowed,declared)),
                dropped_without_permission=encoded(subtract(declared,allowed)),
                exclusions_in_intersection=encoded(intersect(raw,exclusions)),pre_alignment_bytes=total(rest),
                pages=pages,blocked=["同次交接与固件所有权未实机核实","缺少 XNU 接管与运行统计",
                                "Bank2 无可核实交接授权，全部隔离"])


def markdown(r):
    lines = ["# jinghu 内存审计", "", "状态 **"+r["status"]+"** · "+r.get("kind","证据不足"),
             "", "仅离线评估。XNU 接管量与运行期空闲量均为 null，未做设备验证。",""]
    if r["status"]=="blocked":
        return "\n".join(lines+["- "+s for s in r["reasons"]])+"\n"
    n=r["static_union_bytes"]
    lines += [f'来源 {r["source"]}，固件 {r["firmware"]}，输入页长 {r["input_page_size"]} B。',
              f'声明安装量 {r["installed_bytes"]:,} B，描述符交集并集 {n:,} B（{n/2**20:.7f} MiB，{n/GIB:.6f} GiB）。',
              "", "| 页长 | Bank0 B | Bank1 B | Bank2 B | 交接候选 GB | 交接候选 GiB | 距 10 GiB 差 MiB | 距 11 GiB 差 MiB |",
              "|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for p,x in r["pages"].items():
        cells=[p,*[f'{x["banks"][k]["bytes"]:,}' for k in BANKS],
               f'{x["handoff_candidate_bytes"]/10**9:.6f}',f'{x["handoff_candidate_bytes"]/GIB:.8f}',*[f'{x["deficit_bytes"][k]/2**20:.7f}' for k in ("10","11")]]
        lines.append("| "+" | ".join(cells)+" |")
    lines += ["","## 排除与依据",""]
    for item in r["records"]:
        if "reason" in item:
            lines.append(f'- [{item["start"]}, {item["end"]}) {item["reason"]}（{item["source"]}）')
    lines+=["","## 证据缺口","",*["- "+s for s in r["blocked"]]]
    return "\n".join(lines)+"\n"


def write_report(result,out):
    out=Path(out)
    out.mkdir(exist_ok=True,parents=True)
    for name,content in [("summary.json",json.dumps(result,ensure_ascii=False,indent=2,sort_keys=True)+"\n"),
                         ("summary.md",markdown(result))]:
        with tempfile.NamedTemporaryFile("w",encoding="utf-8",newline="\n",dir=out,delete=False) as f:
            f.write(content)
        os.replace(f.name,out/name)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--input",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    try:
        snap = json.loads(args.input.read_text("utf-8-sig"),object_pairs_hook=unique)
        r=audit(snap)
    except (ValueError,OSError,RecursionError) as e:
        r=blocked(str(e) if re.fullmatch(r"E_\w+",str(e)) else "E_INPUT")
    write_report(r,args.out)
    print(r["status"],*r["reasons"])
    return 2 if r["status"]=="blocked" else 0


if __name__=="__main__":
    raise SystemExit(main())
