"""Read selected public MT6639 text from this project's pinned local cache only."""
import argparse
import json
import re

if __package__:
    from . import radio_native as model
else:
    import radio_native as model

MI = "MiCode/Xiaomi_Kernel_OpenSource"
WIN = "ayyy7128/O1-WoA-Drivers"
X = "liang1228/UniXNU-xring-o1-common"
LINUX = "ayyy7128/jinghu-linux"
PINS = {MI:"0b426219a9a24b56c1593ebc84edb8a3f3b897b0", WIN:"b3fec281e2fbdb24ae8d24b7b5734ba7933235fc",
        X:"42939304126d8d211d0a5f234c2f0ec7cd6487be", LINUX:"592599bcb171bcc1840cb4dfe0aa0816c29fdad2"}
BOARD = "xring-dts/O1/overlay/product/pad/pad_o80/"
SELECT = {
    "bt":(MI, BOARD+"o80_pad_bt_overlay.dtsi", r"^\s*baudrate\s*=\s*<(\d+)>;"),
    "wifi":(MI, BOARD+"o80_pad_wifi_overlay.dtsi", r'^[ \t]*clock-names\s*=\s*"clk_32k_o2";'),
    "reservations":(MI,"xring-dts/O1/soc/O1_reserved_memory.dtsi",r"^[ \t]*wifi_mcu_emi:"),
    "coexistence":(X,"drivers/XringBt/XringConnv3ArbiterCore.h",r"^static inline bool xr_connv3_wifi_boot_ready\("),
    "uart":(X,"drivers/XringBt/XringBtUart.cpp",r"^volatile uint32_t violin_knob_bt_baud\s*=\s*(\d+)u;"),
    "split":(X,"drivers/XringWifi/XringPcie.cpp",r"^[ \t]*bool\s+wifiSplitDma = false;"),
    "completion":(X,"drivers/XringWifi/XringMt6639Core.h",r"^static inline uint32_t mt6639_tx0_reclaim\("),
    "windows":(WIN,"README.md",r"^[^\n]*XRNG663B[^\n]*UART3 ([0-9]+) Mbps"),
    "linux":(LINUX,"README.md",r"^[^\n]*MT6639[^\n]*BlueZ"),
}


def single(text, pattern):
    hits = list(re.finditer(pattern,text,re.M))
    model.require(len(hits)==1, "source.anchor")
    return hits[0]


def reservations(text):
    result = {}
    for name, flag in (("wifi_mcu_emi","no-map"), ("wifi_mem","no-map"), ("wifi_page_pool_mem","reusable")):
        node = single(text,r"^[ \t]*"+name+r":\s*\w+\s*{([^{}]*)};")[1]
        model.require(re.findall(r"^[ \t]*(no-map|reusable);",node,re.M)==[flag],"source.flag")
        size = int(single(node,r"^[ \t]*size\s*=\s*<0[Xx]0\s+(0[xX][0-9a-fA-F]+)>;")[1],0)
        single(node,r"^[ \t]*alloc-ranges\s*=\s*<0[Xx]0\s+0[Xx]0\s+0[Xx]1\s+0[Xx]0>;")
        result[name] = {"bytes":size,"attribute":flag,"assigned_pa":None}
    return result


def selected(lock):
    records = {}
    for key,(slug,path,_) in SELECT.items():
        rows = [row for row in lock if row.get("slug")==slug]
        model.require(len(rows)==1 and rows[0]["resolved_sha"]==PINS[slug],"source.pin")
        row = rows[0]
        sha = row["files"][path]
        model.require(re.fullmatch("[0-9a-f]{64}",sha),"source.sha")
        records[key] = {"repo":slug,"commit":PINS[slug],"path":path,"sha256":sha}
    return records


def review(lock, read):
    records = selected(lock)
    texts, anchored = {}, {}
    for key,(slug,path,pattern) in SELECT.items():
        record = records[key]
        raw = read(slug,PINS[slug],path)
        model.require(model.digest(raw)==record["sha256"],"source.digest")
        source = texts[key] = raw.decode("utf-8-sig")
        hit = anchored[key] = single(source,pattern)
        line = 1+source.count("\n",0,hit.start())
        record.update(line=line,url=f"https://github.com/{slug}/blob/{PINS[slug]}/{path}#L{line}")
    nominal = int(anchored["bt"][1])
    windows = int(anchored["windows"][1])*1_000_000
    setting = int(anchored["uart"][1])
    rates = single(texts["uart"],r"\?\s*XR_BT_BAUD_(\d+)M\s*:\s*XR_BT_BAUD_(\d+)M;")
    on,off = int(rates[1])*1_000_000,int(rates[2])*1_000_000
    model.require(setting==0 and (windows,off,on,nominal)==(3000000,4000000,12000000,12000000),
                  "source.baud_review")
    model.require("uart3_4" in texts["bt"] and "wf-wk-gpio" in texts["wifi"] and
                  "xr_connv3_bt_power_off(" in texts["coexistence"] and
                  "wifiEmiDesc" in texts["split"],"source.evidence")
    return {"kind":"local-public-source","device_verified":False,"sources":records,
            "uart":{"o80_dts":nominal, "woa_uart3_report":windows,
                    "o81a_default":off, "o81a_alternative":on, "o80_26C62_runtime":None},
            "dynamic_regions": reservations(texts["reservations"]),
            "authorized_dma_ranges":[],"firmware_read":False}


def render(result):
    a = result["uart"]
    lines=["# MT6639 本地锁定来源","","只读取公开源码和说明文本，没有读取固件或设备。","",
           "| 来源 | 运行速率线索 |","|---|---|",
           f'| O80 DTS 声明 | {a["o80_dts"]} baud |',
           f'| O80 Windows 项目说明 | UART3 {a["woa_uart3_report"]//1000000} Mbps |',
           f'| O81A 通用驱动候选 | 默认 {a["o81a_default"]} baud，可选 {a["o81a_alternative"]} baud |',
           "| O80 原生 macOS 26C62 | 未知 |","","不同系统及阶段的速率线索不能互作同轮协商证据。","",
           "| 动态保留 | 容量 MiB | 属性 | 实际地址 |","|---|---:|---|---|"]
    for key, row in result["dynamic_regions"].items():
        lines.append(f'| {key} | {row["bytes"]//1048576} | {row["attribute"]} | 未知 |')
    lines += ["","这些节点未用作 DMA 分配依据。合成地址仅用于检查两种地址空间的区间互斥。","",
              "| 用途 | 已核对提交与文件 |","|---|---|"]
    for key,r in result["sources"].items():
        lines.append(f'| {key} | [{r["repo"]} · {r["commit"][:8]} · {r["path"].split("/")[-1]} L{r["line"]}]({r["url"]}) |')
    return "\n".join(lines+[""])


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check-cache",action="store_true")
    args=ap.parse_args()
    try:
        lock=json.loads((model.ROOT/"repo-lock.json").read_text("utf8"))
        if not args.check_cache:
            print("lock only",len(selected(lock)),"text entries")
            return 0
        result=review(lock,lambda slug,sha,path:(model.ROOT/"refs"/slug/sha/path).read_bytes())
        model.publish(model.REPORT,"sources",result,render(result))
        print("checked public text files",len(result["sources"]), "device_verified False")
        return 0
    except (ValueError,OSError,KeyError,TypeError,AttributeError):
        if args.check_cache:
            model.publish(model.REPORT,"sources",{"status":"blocked","device_verified":False},
                          "# 无线来源复核未通过\n")
        return 2


if __name__=="__main__":
    raise SystemExit(main())
