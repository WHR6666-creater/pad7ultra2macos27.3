"""Narrow checked source selection. No checkout or network operations."""
import hashlib
import json
import re

if __package__:
    from . import goodix_delta as delta
else:
    import goodix_delta as delta

YH="yanghoalin/UniXNU-jinghu"
MI="MiCode/Xiaomi_Kernel_OpenSource"
WIN="ayyy7128/O1-WoA-Drivers"
LINUX="ayyy7128/jinghu-linux"
PINS={YH:"8fd49e15ecb4f781c9b8ce299a19310d1e54d314",MI:"0b426219a9a24b56c1593ebc84edb8a3f3b897b0",
      WIN:"b3fec281e2fbdb24ae8d24b7b5734ba7933235fc",LINUX:"592599bcb171bcc1840cb4dfe0aa0816c29fdad2"}
# Each compilation input has a separately reviewed digest. SPI and scripts
# intentionally have no entry here. The license travels with private copies.
VETTED={
    "LICENSE":"72c4682021cf8150fe7a6ebfe7baaa91bf077ec36ff0c6bdf8f20073b197c075",
    "drivers/Goodix/jh_frame.c":"0de2d0718e6898d9364c105f0d271b0576fe22047e652d87ddcf26b7bcd3c478",
    "drivers/Goodix/jh_info.c":"475f32e69331d6bc82b0d557232cbdd7ee6080496642dc0db96d97945a3ea575",
    "drivers/Goodix/jh_touch.h":"831d2912beea2744aea84a1631e185b645322486b996f8e73c1c37e58df90aba",
    "drivers/Goodix/jh_internal.h":"ba51d5af24f832179c7f769bd0c3244f68c580b113806d1204660ee77158e0c3",
}
O80="xiaomi-modules/touch_driver/o80/"
# (key, repo, file, line, expected text). Only static references to MiCode,
# Linux, Windows and the auxiliary files from the same-name project.
SELECT=(
    ("units",YH,"drivers/Goodix/jh_frame.c",136,"JH_SCALE"),
    ("metadata",YH,"drivers/Goodix/jh_info.c",17,"jh_info_decode"),
    ("transport",YH,"drivers/Goodix/jh_spi.c",35,"jh_poll_coordinate"),
    ("dts",YH,"dts/jinghu.dts",24,"touchscreen@0"),
    ("modes",YH,"fixtures/goodix.json",1,"{"),
    ("test_finger",YH,"tests/touch_test.c",1,"MIT"),
    ("test_info",YH,"tests/info_test.c",1,"MIT"),
    ("licensing",YH,"THIRD_PARTY.md",3,"MIT"),
    ("legacy",YH,"tools/goodix.py",9,"LEGACY_IDS"),
    ("android",MI,O80+"goodix_ts_core.c",1539,"super_resolution_factor"),
    ("constants",MI,O80+"goodix_ts_core.h",78,"GOODIX_THP_FRAME_SIZE"),
    ("receiver",MI,O80+"goodix_brl_hw.c",1266,"le16_to_cpup"),
    ("tilt",MI,O80+"goodix_brl_hw.c",1311,"x_angle / 100"),
    ("finger_release",MI,O80+"goodix_brl_hw.c",1389,"if (pre_finger_num)"),
    ("pen_release",MI,O80+"goodix_brl_hw.c",1400,"if (pre_pen_num)"),
    ("pen_axis",MI,O80+"goodix_ts_core.c",1471,"ABS_X, pen_data->coords.x"),
    ("raw_selection",MI,O80+"goodix_ts_core.c",4241,"enable_touch_raw = 1;"),
    ("bus",MI,O80+"goodix_brl_spi.c",275,"IC_TYPE_BERLIN_A"),
    ("build",MI,O80+"Kbuild",13,"TOUCH_THP_SUPPORT"),
    ("board",MI,"xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_overlay.dtso",461,"panel-max"),
    ("windows",WIN,"drivers/touch/goodix_7997f_jinghu/o1touch.c",17,"Rotation=3"),
    ("linux",LINUX,"rootfs-overlay/etc/jinghu-touchd.conf",5,"invert_y"),
)


def enforce(ok,why):
    if not ok:
        raise ValueError("goodix."+why)


def verify_blob(raw,sha,blob_id=None):
    enforce(delta.digest(raw)==sha,"source_digest")
    if blob_id is not None:
        obj=b"blob "+str(len(raw)).encode("ascii")+b"\0"+raw
        enforce(hashlib.sha1(obj).hexdigest()==blob_id,"source_blob")


def load_sources():
    baseline=json.loads((delta.ROOT/"repo-lock.json").read_text("utf8"))
    extra={}
    for slug in (YH,MI):
        p=delta.ROOT/"reports/rehearsal"/(slug.replace("/","--")+".json")
        row=delta.parse_json(delta.read_bytes(p))
        enforce(row["slug"]==slug and row["resolved_sha"]==PINS[slug] and
                row["source_obtained"] is True and row["local_modifications"] is False and
                row["availability"]=="selected-source","source_revision")
        extra[slug]=row
    enforce(extra[YH]["license"]=="MIT","license")
    def selected(slug,path):
        revision=PINS[slug]
        row=extra.get(slug)
        if row and path in row["files"]:
            blob=row["git_blob_ids"][path]
        else:
            rows=[record for record in baseline if record["slug"]==slug]
            enforce(len(rows)==1 and rows[0]["resolved_sha"]==revision,"baseline")
            row=rows[0]
            blob=None
        data=(delta.ROOT/"refs"/slug/revision/path).read_bytes()
        verify_blob(data,row["files"][path],blob)
        return data
    approved={}
    for path,expected in VETTED.items():
        raw=selected(YH,path)
        verify_blob(raw,expected)
        approved[path]=raw
    texts,links={},{}
    for key,slug,path,line,pattern in SELECT:
        raw=selected(slug,path)
        text=raw.decode("utf-8-sig")
        enforce(pattern in text.splitlines()[line-1],"anchor_"+key)
        links[key]={"sha256":delta.digest(raw),"line":line,
                    "url":f"https://github.com/{slug}/blob/{PINS[slug]}/{path}#L{line}"}
        texts[key]=text
    values={}
    for field in ("panel-max-x","panel-max-y","panel-max-p","panel-max-w","support-super-resolution"):
        found=[]
        for name in ("dts","board"):
            match=re.findall(r"goodix,"+field+r"\s*=\s*<(\d+)>;",texts[name])
            enforce(len(match)==1,"dt_field")
            found.append(int(match[0]))
        enforce(found[0]==found[1],"dt_disagreement")
        values[field]=found[0]
    enforce(list(values.values())==[21360,32000,8192,255,10],"geometry")
    # Separate code paths. A declared axis range does not establish wire units.
    core=texts["android"]
    enforce("enable_touch_raw = 1;" in core and
            all(f"touch_data->coords[i].{k} *= goodix_core_data->board_data.super_resolution_factor;"
                in core for k in ("x","y")) and
            all(f"ts_bdata->panel_max_{k} - 1" in core for k in ("x","y")),"report_units")
    enforce(texts["dts"].count('status = "disabled";')>=2 and
            "IQR_FRAME_HEAD_LEN" in texts["receiver"],"passive_scope")
    oldids=re.findall(r"^#define\s+CSOT_CFG_\w+\s+(0x[0-9a-fA-F]+)",texts["constants"],re.M)
    metadata=json.loads(texts["modes"])
    newids=[c["config_id"] for c in metadata["configs"]]
    enforce(len(oldids)==2 and len(newids)==2 and
            not set(x.lower() for x in oldids).intersection(x.lower() for x in newids),"config_ids")
    enforce(metadata["firmware"]["bus_label_conflict"] is True and
            metadata["device_config_id"] is None and metadata["raw_mode_on_device"] is None and
            metadata["configuration_writes"] is False,"active_unknown")
    report={"sources":links,"approved_sha256":dict(VETTED),"board_values":values,
            "old_header_ids":oldids,"published_fixture_ids":newids,"active_config":None,
            "active_mode":None,"legacy_bus_conflict":True,"device_verified":False,
            "firmware_read":False,"scripts_executed":False,"spi_compiled":False}
    return approved,report
