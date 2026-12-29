"""Offline provenance checks for Linux TCPM and manual PD R3.0 v2.0 references."""
from __future__ import annotations

import hashlib

if __package__:
    from . import pps_refresh as p
else:
    import pps_refresh as p

PIN="ec4bfec84a86f7dc056c3d44d7bf27e394e2c2d7"
BASE="https://github.com/torvalds/linux/blob/"+PIN+"/"
USB=("https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/138/"
     "USB_5F00_PD_5F00_R3_5F00_0-V2.0-20190829-_2B00_-ECNs-2020_2D00_02_2D00_07.pdf")
FILES={
    "COPYING":"fb5a425bd3b3cd6071a3a9aff9909a859e7c1158d54d32e07658398cd67eb6a0",
    "drivers/usb/typec/tcpm/tcpm.c":"5d49f8375a2439582bdc9bbb55e39075cfc32fa5c4c8f54175a07c70543ebfa9",
    "include/linux/usb/pd.h":"c844b3db3f0e4f3cf760d68ba3ff96145d73988c8d030aad8c29b2c1e9a88b50",
    "include/linux/usb/tcpm.h":"95f552f3d435439ebfeb6cfee4ceede1f4dbc9b9f446b9e21634bf1165ade527",
}
ANCHORS={
    "drivers/usb/typec/tcpm/tcpm.c":(
        (3598,"source_caps[i] =","保存能力项"),
        (3807,"PD_CTRL_PS_RDY","供电就绪"),
        (3810,"vbus_present","供电存在状态"),
        (3850,"PD_CTRL_REJECT","拒绝"),
        (3851,"PD_CTRL_WAIT","等待"),
        (3852,"PD_CTRL_NOT_SUPP","不支持"),
        (3869,"req_out_volt = port->supply_voltage","恢复先前电压记录"),
        (3879,"SNK_READY","回到接收就绪"),
        (3953,"PD_CTRL_ACCEPT","接受"),
        (3968,"SNK_TRANSITION_SINK","进入电源过渡"),
        (4236,"msgid == port->rx_msgid","重传处理"),
        (4602,"source_caps[i]","从已存能力中选择"),
        (4836,"tcpm_pd_select_pps_apdo","PPS 能力匹配"),
        (5945,"SNK_NEGOTIATE_PPS_CAPABILITIES","PPS 协商状态"),
        (5962,"SNK_NEGOTIATE_CAPABILITIES","接收能力变更后的回退路径"),
        (7705,"state != SNK_READY","就绪前提"),
        (7711,"SNK_NEGOTIATE_PPS_CAPABILITIES","已有 PPS 的后续协商"),
        (7833,"SNK_NEGOTIATE_CAPABILITIES","退出 PPS 的路径"),
    ),
    "include/linux/usb/pd.h":(
        (19,"PD_CTRL_ACCEPT = 3","接受类型"),
        (20,"PD_CTRL_REJECT = 4","拒绝类型"),
        (22,"PD_CTRL_PS_RDY = 6","供电就绪类型"),
        (28,"PD_CTRL_WAIT = 12","等待类型"),
        (31,"PD_CTRL_NOT_SUPP = 16","不支持类型"),
        (35,"PD_CTRL_GET_PPS_STATUS = 20","查询类型"),
        (46,"PD_DATA_REQUEST = 2","请求类型"),
        (82,"PD_REV30","版本字段"),
        (89,"PD_HEADER_ID_MASK","三位编号"),
    ),
    "include/linux/usb/tcpm.h":(
        (43,"TCPC_TX_SOP = 0","标准 SOP"),
        (184,"tcpm_pd_receive","接收接口"),
        (189,"tcpm_pd_hard_reset","硬复位通知"),
    ),
}


def inspect():
    metadata=p.parse_json(p.read_bytes(p.ROOT/"reports/rehearsal/torvalds--linux.json"))
    p.need(metadata["slug"]=="torvalds/linux" and metadata["resolved_sha"]==PIN and
           metadata["source_obtained"] is True and metadata["local_modifications"] is False and
           metadata["availability"]=="selected-source","source_identity")
    rows=[]
    for name,expected in FILES.items():
        raw=p.read_bytes(p.ROOT/"refs/torvalds/linux"/PIN/name)
        blob=b"blob "+str(len(raw)).encode("ascii")+b"\0"+raw
        p.need(expected==p.digest(raw)==metadata["files"][name] and
               hashlib.sha1(blob).hexdigest()==metadata["git_blob_ids"][name],"source_digest")
        lines=raw.decode("utf8").splitlines()
        for n,pattern,topic in ANCHORS.get(name,()):
            p.need(pattern in lines[n-1],"source_anchor")
            rows.append({"label":topic,"url":BASE+name+"#L"+str(n)})
    p.need((p.SINK_MAX,p.SOURCE_MIN,p.SOURCE_MAX)==(10**10,12*10**9,15*10**9),"timer_constants")
    return {"kind":"static_reference","linux_revision":PIN,"sha256":FILES,"anchors":rows,
            "timer_reference":p.PROFILE,"timers_derived_from_linux":False,
            "manual_specification_pages":[USB+"#page="+str(n) for n in (198,200,339,501)],
            "specification_pdf_in_local_lock":False,"device_verified":False,"hardware_commands":0}


def main():
    p.publish(p.REPORT,"sources",{"status":"blocked","device_verified":False},"# 来源待核实\n")
    out=inspect()
    lines=["# PPS 周期与退档的依据","",
           "USB PD 3.0 v2.0 + ECNs 的计时、协商示例与状态机为人工核对的公开规范。"
           "未将规范 PDF 加入本地锁。Linux 源码只作静态参考，不能据此推断 O80 的充电控制器策略。",""]
    for title,url in zip(("计时起点与停止条件","表 6-61","图 8-7","接收端状态机"),out["manual_specification_pages"]):
        lines.append(f"- [{title}]({url})")
    lines+=["","## 已核对文件摘要与 Git 对象编号的 Linux 位置",""]
    for row in out["anchors"]:
        lines.append(f'- [{row["label"]}]({row["url"]})')
    p.publish(p.REPORT,"sources",out,"\n".join(lines+[""]))
    print("PPS reference anchors",len(out["anchors"]),"device_verified False")


if __name__=="__main__":
    main()
