"""Independent comparison of three O80 Goodix receive representations.

Host simulation only. No detection of live mode, register addresses, command
packets, firmware, transport or OS events. Input is limited to test geometry.
"""
from collections import Counter
from pathlib import Path
import struct

if __package__:
    from . import input_replay as grid, input_demo, input_raw
    from .os_records import digest, parse_json, publish, read_bytes
else:
    import input_replay as grid
    import input_demo
    import input_raw
    from os_records import digest, parse_json, publish, read_bytes

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT/"fixtures/goodix-delta"
REPORT = ROOT/"reports/goodix-delta"
IDENTITY = {"schema_version":1,"kind":"synthetic","board":"O80","device":"jinghu",
            "sensor":"GT7997F","build":"26C62"}
X_COUNT, Y_COUNT = 21360, 32000
LABEL = ("ok","argument","short","checksum","unsupported","count","slot","coordinate",
         "length","io","changed")
FORMATS = ("coordinate","thp_header","linux_field","woa_tlv")
LIMITS = (5,10,10,10,8)


class Invalid(ValueError):
    def __init__(self,code):
        super().__init__("goodix."+LABEL[code])
        self.code=code


def check(ok,code):
    if not ok:
        raise Invalid(code)


def integer(n,m=65535,low=0):
    return type(n) is int and low<=n<=m


def u16(raw,offset):
    return int.from_bytes(raw[offset:offset+2],"little")


def sum16_test(raw):
    return len(raw)>=2 and sum(raw[:-2]) % 65536 == u16(raw,len(raw)-2)


def sealed_test_data(data):
    """Append a receive-side fixture checksum, never a bus envelope."""
    return bytes(data)+(sum(data)%65536).to_bytes(2,"little")


def thp_length(header):
    check(type(header) is bytes,1)
    check(len(header)>=16,2)
    check(sum16_test(header[:16]),3)
    check(header[0]&0x80,4)
    size=u16(header,3)
    check(16<=size<=9100,8)
    return size


def controller_shape(raw, strict=True):
    """Extract dimensions and format sizes. Skip actual addresses and config IDs."""
    check(type(raw) is bytes,1)
    check(len(raw)>=181,2)
    check(len(raw)<1024 and u16(raw,0)==len(raw),8)
    check(sum16_test(raw),3)
    at=32
    for upper in LIMITS:
        check(at<len(raw)-144,2)
        n=raw[at]
        check(n<=upper,5)
        at+=1+2*n
    check(at<=len(raw)-144,2)
    if strict:
        check(at==len(raw)-144,8)
    check(all(any(raw[at+i:at+i+4]) for i in (0,18,44)),4)
    return {"tx_count":raw[28],"rx_count":raw[29],"frame_header":u16(raw,at+28),
            "touch_header":u16(raw,at+48),"point_bytes":u16(raw,at+50),
            "max_x":u16(raw,at+138),"max_y":u16(raw,at+140),
            "has_frame_location":any(raw[at+24:at+28]),"active_mode":None}


def decode_coordinate(raw, strict=True):
    """Strict local mode expects one isolated snapshot. Prefix mode is used
    solely to compare field parsing with the pinned host C implementation.
    """
    check(type(raw) is bytes,1)
    check(len(raw)>=8,2)
    check(sum16_test(raw[:8]),3)
    check(raw[0] & 0xe0 == 0x80,4)
    count=raw[2]&15
    check(count<=10,5)
    check(not count or len(raw)>=9,2)
    subtype=raw[8]&15 if count else 0
    stylus=subtype in (1,3)
    check(not stylus or count<=2,5)
    need=8 if not count else 10+(16 if stylus else count*8)
    check(len(raw)>=need,2)
    if strict:
        check(len(raw)==need,8)
    check(not count or sum16_test(raw[8:need]),3)
    fingers={}
    pen=None
    if stylus:
        x,y,force,tx,ty=struct.unpack_from("<HHHhh",raw,10)
        check(x<X_COUNT and y<Y_COUNT and force<=8192,7)
        pen=(x,y,force,tx,ty,(raw[3]>>1)&3)
    else:
        for pos in range(count):
            tag, x, y, width=struct.unpack_from("<BxHHH",raw,8+pos*8)
            key=tag>>4
            check(key<10 and key not in fingers,6)
            check((tag&15) not in (1,3),4)
            check(x<X_COUNT and y<Y_COUNT,7)
            if strict:
                # Restrict the local harness to the explicitly tested subtype.
                check((tag&15)==2,4)
                check(width<=255,7)
            fingers[key]=(x,y,width)
    return {"kind":("hover" if subtype==1 else "pen") if stylus else "fingers",
            "fingers":fingers,"pen":pen}


def receive(raw, mode):
    check(type(mode) is str and mode in FORMATS,4)
    if mode=="coordinate":
        return decode_coordinate(raw)
    if mode=="thp_header":
        return {"declared":thp_length(raw),"payload_validated":False,"contacts":None}
    return input_raw.decode_raw(raw,input_raw.WOA if mode=="woa_tlv" else input_raw.LINUX)


def point(raw_x,raw_y,angle,units):
    """Local landscape-first projection. Units must come from the capture stage."""
    check(integer(angle,270) and angle in grid.ROTATIONS and units in ("pixels","tenths"),1)
    scale=10 if units=="tenths" else 1
    check(integer(raw_x,grid.HEIGHT*scale-1) and integer(raw_y,grid.WIDTH*scale-1),7)
    return grid.rotate(raw_y//scale, grid.HEIGHT-1-raw_x//scale, angle)


def portrait(raw_x,raw_y,angle):
    """Independent portrait origin. Rotate the raw plane before flooring."""
    check(integer(angle,270) and angle in grid.ROTATIONS,1)
    check(integer(raw_x,X_COUNT-1) and integer(raw_y,Y_COUNT-1),7)
    x,y,w,h=raw_x,raw_y,X_COUNT,Y_COUNT
    for _ in range(angle//90):
        x,y,w,h=h-1-y,x,h,w
    return x//10,y//10


def orientation(board_angle):
    check(integer(board_angle,270) and board_angle in grid.ROTATIONS,1)
    return (board_angle+270)%360


def compare_geometry(mirror=None):
    # Model a linearly spaced normalized grid, not a measured calibration curve.
    result=[]
    for degrees in grid.ROTATIONS:
        peer=orientation(degrees)
        turns=0
        for axis,count in enumerate((X_COUNT,Y_COUNT)):
            for n in range(count):
                x,y=(n,0) if axis==0 else (0,n)
                local=point(x,y,degrees,"tenths")
                check(local==portrait(x,y,peer),7)
                if mirror:
                    mirror.pixel(x,y,peer,local)
                turns+=1
        tuning=grid.Tuning(degrees,100,1,1,180)
        distribution=Counter()
        for row in range(grid.ROWS):
            for col in range(grid.COLS):
                raw_x=(row*(X_COUNT-1)+25)//50
                raw_y=(col*(Y_COUNT-1)+37)//75
                independent=portrait(raw_x,raw_y,peer)
                # The provided residual matrix already has its rows reversed.
                center=grid.segment({(grid.ROWS-1-row,col):220},tuning)[0][:2]
                error=max(abs(center[0]-independent[0]),abs(center[1]-independent[1]))
                distribution[error]+=1
                if mirror:
                    mirror.pixel(raw_x,raw_y,peer,independent)
        result.append({"local_cw":degrees,"portrait_cw":peer,
                       "size_px":list(grid.Tracker(tuning).dimensions),"axis_checks":turns,
                       "grid_points":sum(distribution.values()),"exact_grid_points":distribution[0],
                       "max_model_delta_px":max(distribution)})
    return result


def synthetic_frame(row):
    check(type(row) is dict and row.get("type") in ("fingers","hover","pen"),1)
    body=bytearray()
    buttons=0
    if row["type"]=="fingers":
        check(set(row)=={"type","rows"} and type(row["rows"]) is list and len(row["rows"])<=10,1)
        count=len(row["rows"])
        for item in row["rows"]:
            check(type(item) is list and len(item)==4 and all(integer(k) for k in item)
                  and item[0]<10,1)
            key,x,y,width=item
            body+=struct.pack("<BxHHH",16*key+2,x,y,width)
    else:
        check(set(row)=={"type","point"} and type(row["point"]) is list and len(row["point"])==6,1)
        x,y,force,tx,ty,buttons=row["point"]
        check(all(integer(v) for v in (x,y,force)) and integer(buttons,3)
              and integer(tx,32767,-32768) and integer(ty,32767,-32768),1)
        count=1
        body+=struct.pack("<BxHHHhh4x",1 if row["type"]=="hover" else 3,x,y,force,tx,ty)
    header=sealed_test_data(bytes([128,0,count,2*buttons,0,0]))
    return header+(sealed_test_data(body) if body else b"")


def changed(previous,now):
    prior,current=set(previous["fingers"]),set(now["fingers"])
    return dict(down=sorted(current-prior),held=sorted(prior&current),up=sorted(prior-current),
                pen_end=previous["pen"] is not None and now["pen"] is None)


def micode_event(previous,current):
    """Model only the coordinate branch in MiCode's O80 event handler.

    A tool transition first consumes one packet to release the previous tool.
    Do not infer the raw-THP path or submit input to an OS.
    """
    check(previous in ("none","fingers","pen"),1)
    next_tool="pen" if current["pen"] else ("fingers" if current["fingers"] else "none")
    release_only=previous!="none" and next_tool!=previous
    active="none" if release_only else next_tool
    tilt=None
    if active=="pen":
        # C signed integer division truncates toward zero, including negatives.
        tilt=[(abs(k)//100)*(-1 if k<0 else 1) for k in current["pen"][3:5]]
    return {"active":active,"previous_release":previous if release_only else None,
            "suppressed_new_tool":next_tool if release_only and next_tool!="none" else None,
            "tilt_integer":tilt}


def replay(doc, mirror=None):
    check(type(doc) is dict and set(doc)=={*IDENTITY,"units","rotation","frames"} and
          all(type(doc[k]) is type(v) and doc[k]==v for k,v in IDENTITY.items()),1)
    check(doc["units"] in ("tenths","pixels") and integer(doc["rotation"],270)
          and doc["rotation"] in grid.ROTATIONS,1)
    check(type(doc["frames"]) is list and 1<=len(doc["frames"])<=512,1)
    prior={"kind":"fingers","fingers":{},"pen":None}
    legacy_tool="none"
    records=[]
    for frame in doc["frames"]:
        raw=synthetic_frame(frame)
        current=receive(raw,"coordinate")
        diff=changed(prior,current)
        if mirror:
            mirror.frame(raw,prior,current,diff)
        legacy=micode_event(legacy_tool,current)
        legacy_tool=legacy["active"]
        contacts=[]
        for slot,(x,y,width) in sorted(current["fingers"].items()):
            px,py=point(x,y,doc["rotation"],doc["units"])
            w,h=(grid.HEIGHT,grid.WIDTH) if doc["rotation"]%180 else (grid.WIDTH,grid.HEIGHT)
            contacts.append({"synthetic_hid_id":slot+1, "pixel":[px,py],"reported_width":width,
                             "absolute":[grid.project(px,1,w,65536),grid.project(py,1,h,65536)]})
        records.append({"kind":current["kind"],"slot_changes":diff,"contacts":contacts,
                        "micode_coordinate_model":legacy,
                        "pen_present":current["pen"] is not None,"pen_dispatched":False})
        prior=current
    check(not prior["fingers"] and not prior["pen"] and legacy_tool=="none",4)
    return records


def samples():
    matrix=input_demo.resting()
    linux=input_demo.pack_frame(input_raw.LINUX,1,matrix)
    woa=input_demo.pack_frame(input_raw.WOA,1,matrix)
    longer=input_demo.pack_frame(input_raw.WOA,1,matrix,lead=1416)
    corrupt=bytearray(woa)
    corrupt[-1]^=1
    ambiguous=sealed_test_data(sealed_test_data(bytes((128,0,0,16,0,0)))+bytes(6))
    return {"linux_field":linux,"woa_valid":woa, "woa_long":longer,
            "woa_bad_body":bytes(corrupt),"ambiguous_header":ambiguous}


def compare_formats(mirror=None):
    results={}
    for label,blob in samples().items():
        row={"bytes":len(blob)}
        for fmt in FORMATS:
            try:
                receive(blob,fmt)
                row[fmt]=True
            except ValueError:
                row[fmt]=False
        try:
            decode_coordinate(blob,False)
            row["coordinate_prefix"]=True
        except Invalid:
            row["coordinate_prefix"]=False
        if mirror:
            mirror.header(blob)
            mirror.decode(blob)
        results[label]=row
    return results


def review(doc,mirror=None):
    frames=replay(doc,mirror)
    return {"kind":"synthetic","status":"blocked","device_verified":False,
            "sensor":"GT7997F","hardware_commands":0,"configuration_writes":False,
            "active_mode":None,"active_config_id":None,"actual_coordinate_units":None,
            "actual_rotation":None,"darwin_hid_live":False,
            "blocked":["same_boot_mode","coordinate_units","panel_and_firmware","actual_touch_test"],
            "frames":frames,"geometry":compare_geometry(mirror),"formats":compare_formats(mirror),
            "scale_example":{"received":[1200,2400],"as_pixels":list(point(1200,2400,0,"pixels")),
                             "as_tenths":list(point(1200,2400,0,"tenths"))}}


def render(out):
    lines=["# O80 Goodix 坐标与原始帧对照","","**全部为合成回放，实际模式、坐标单位和配置编号未知。**","",
           "## 旋转与量化","",
           "| 本地横屏顺时针 | 竖屏原点顺时针 | 桌面像素 | 单轴核对 | 同一网格完全相符 | 最大差 px |",
           "|---:|---:|---|---:|---:|---:|"]
    for row in out["geometry"]:
        lines.append(f'| {row["local_cw"]}° | {row["portrait_cw"]}° | {row["size_px"][0]}×{row["size_px"][1]} | '
                     f'{row["axis_checks"]} | {row["exact_grid_points"]}/{row["grid_points"]} | '
                     f'{row["max_model_delta_px"]} |')
    demo=out["scale_example"]
    lines+=["","坐标分支以原生竖屏为原点。比较假设按十分之一像素表示。矩阵分支用列对应横屏 X、反向行对应 Y。"
            "网格均匀分布只用于计算量化差，不是实机误差范围。","",
            f'例如合成点 {demo["received"]} 按像素解释会落在 {demo["as_pixels"]}，按十分之一像素解释则落在 '
            f'{demo["as_tenths"]}。两者都没有越界。当前不能靠数值大小选取单位。',"",
            "## 分开解释接收数据","",
            "| 合成结构 | 字节 | 仅 THP 头通过 | WoA 整帧通过 | Linux 字段通过 | 坐标前缀通过 | 完整坐标帧通过 |",
            "|---|---:|---|---|---|---|---|"]
    for k,row in out["formats"].items():
        values=["是" if row[x] else "否" for x in ("thp_header","woa_tlv","linux_field","coordinate_prefix","coordinate")]
        lines.append(f'| {k} | {row["bytes"]} | '+" | ".join(values)+" |")
    lines+=["","只有声明的模式和字段边界明确时才能继续解释。长度、头校验或单个状态位均不能证明已获得有效触点。","",
            f'另外重放 {len(out["frames"])} 个坐标快照，分开处理手指、悬停、笔和抬起。未产生系统输入或总线操作。',""]
    lines+=["## 工具切换","",
            "MiCode 列仅模拟坐标模式下的事件处理分支。切换时它会先释放旧工具，后续采样是否再次出现新工具需另行确认。","",
            "| 序号 | 新仓快照 | MiCode 处理后 | 先释放 | 此帧未报告的新工具 |",
            "|---:|---|---|---|---|"]
    for index,frame in enumerate(out["frames"],1):
        state=frame["micode_coordinate_model"]
        current=frame["kind"] if frame["contacts"] or frame["pen_present"] else "none"
        lines.append(f'| {index} | {current} | {state["active"]} | {state["previous_release"] or "—"} | '
                     f'{state["suppressed_new_tool"] or "—"} |')
    return "\n".join(lines+[""])


def main():
    try:
        raw=read_bytes(FIX/"points.json")
        out=review(parse_json(raw))
        out["fixture_sha256"]=digest(raw)
        publish(REPORT,"summary",out,render(out))
        print("Goodix synthetic axis comparisons",sum(x["axis_checks"] for x in out["geometry"]),
              "frames",len(out["frames"]),"device_verified False")
        return 0
    except (OSError,ValueError,TypeError,RecursionError,OverflowError):
        publish(REPORT,"summary",{"device_verified":False,"status":"blocked"},"# 合成记录未通过复核\n")
        return 2


if __name__=="__main__":
    raise SystemExit(main())
