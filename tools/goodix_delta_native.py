"""Differential host check for two reviewed MIT parsers. No actual bus code.

The reviewed subset and local drivers run in separate private host images.
The replacement input routines copy synthetic memory or return unsupported.
"""
from collections import Counter
import ctypes as ct
import os
import random
import subprocess
import tempfile
from pathlib import Path

if __package__:
    from . import goodix_delta as g, goodix_delta_sources as source
else:
    import goodix_delta as g
    import goodix_delta_sources as source

BUILD=g.ROOT/"build/goodix-delta"
B,U,I,P=ct.c_uint8,ct.c_uint16,ct.c_int16,ct.POINTER
SEED=0x7997080

# No outgoing bytes, device addresses, controller constants or callbacks.
# The upstream source itself, including its MIT license, stays separate.
SHIM=r"""
#include "jh_internal.h"
#include <string.h>

typedef struct {
    const uint8_t *part[2];
    size_t counts[2], reads;
} TestInput;

jh_status jh_read_into(jh_bus bus, uint32_t address, uint8_t *tx, uint8_t *rx, size_t size)
{
    TestInput *in = (TestInput *)bus.ctx;
    size_t pos;
    (void)address;
    (void)tx;
    if (!in || !rx || in->reads >= 2u || size > JH_THP_LIMIT) return JH_IO;
    pos = in->reads++;
    if (!in->part[pos] || size > in->counts[pos]) return JH_IO;
    memcpy(rx + JH_PREFIX, in->part[pos], size);
    return JH_OK;
}

jh_status jh_poll_coordinate(jh_bus bus, uint32_t address, jh_frame *out)
{
    (void)bus;
    (void)address;
    (void)out;
    return JH_UNSUPPORTED;
}

int gd_simulated_views(const uint8_t *first, size_t a, const uint8_t *second,
                       size_t b, int known, size_t *reads, size_t *exposed)
{
    TestInput input = {{first, second}, {a, b}, 0};
    jh_bus bus = {NULL, &input};
    jh_workspace scratch = {0};
    jh_info metadata = {0};
    jh_view raw = {0};
    jh_status result;
    metadata.frame_header = JH_THP_HEAD;
    result = jh_poll(bus, &metadata, known ? JH_MODE_THP : JH_MODE_UNKNOWN, &scratch, NULL, &raw);
    *reads = input.reads;
    *exposed = raw.size;
    return (int)result;
}
"""


class XY(ct.Structure):
    _fields_=[("x",U),("y",U)]


class Finger(ct.Structure):
    _fields_=[("raw",XY),("width",U)]


class Pen(ct.Structure):
    _fields_=[("raw",XY),("pressure",U),("tilt_x",I),("tilt_y",I),("buttons",B)]


class Frame(ct.Structure):
    _fields_=[("active",U),("kind",ct.c_int),("fingers",Finger*10),("pen",Pen)]

    def normalized(self):
        fingers={i:(c.raw.x,c.raw.y,c.width) for i,c in enumerate(self.fingers) if self.active&(1<<i)}
        p=self.pen
        return {"kind":("fingers","hover","pen")[self.kind],"fingers":fingers,
                "pen":(p.raw.x,p.raw.y,p.pressure,p.tilt_x,p.tilt_y,p.buttons) if self.kind else None}


class Delta(ct.Structure):
    _fields_=[("down",U),("held",U),("up",U),("pen_end",B)]


class Info(ct.Structure):
    _fields_=([(k,ct.c_uint32) for k in ("config_id","frame_address","touch_address")]
              +[(k,U) for k in ("frame_header","touch_header","point_bytes","max_x","max_y")]
              +[("tx_count",B),("rx_count",B)])


def check(ok,why):
    if not ok:
        raise AssertionError(why)


def host_library(work,local):
    # Both profiles are fixed here. Neither command takes user-supplied files.
    if local:
        units=["JinghuRaw.c","JinghuThp.c","JinghuHid.c"]
        symbols=["jh_raw_decode","jh_raw_filter","jh_thp_init","jh_thp_frame","jh_hid_encode"]
    else:
        units=["jh_frame.c","jh_info.c","inert.c"]
        symbols=["jh_decode","jh_changes","jh_pixel","jh_thp_length","jh_info_decode","gd_simulated_views"]
    if os.name=="nt":
        cmd=r"""@echo off
setlocal
where cl.exe >nul 2>&1
if errorlevel 1 (
  call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
  if errorlevel 1 exit /b 1
)
"""
        cmd+="cl.exe /nologo /std:c11 /W4 /WX /O2 /LD "+" ".join(units)+" /link /OUT:parser.dll "
        cmd+=" ".join("/EXPORT:"+symbol for symbol in symbols)+"\nexit /b %ERRORLEVEL%\n"
        (work/"build.cmd").write_text(cmd,"ascii")
        args=["cmd.exe","/d","/c","build.cmd"]
        binary=work/"parser.dll"
    else:
        binary=work/"parser.so"
        args=["cc","-std=c11","-Wall","-Wextra","-Werror","-fPIC","-shared","-O2",
              *units,"-o",str(binary)]
    subprocess.run(args,cwd=work,check=True,timeout=90,
                   env=dict(os.environ,TEMP=str(work),TMP=str(work),TMPDIR=str(work)))
    return ct.CDLL(str(binary))


def compile_subset(vetted):
    check(set(vetted)==source.VETTED.keys(),"exact reviewed subset required")
    BUILD.mkdir(exist_ok=True,parents=True)
    # A fresh directory prevents unrelated headers from being included. Use
    # private copies of the already verified bytes to avoid re-reading a path.
    work=Path(tempfile.mkdtemp(dir=BUILD,prefix="checked-"))
    for path,sha in source.VETTED.items():
        source.verify_blob(vetted[path],sha)
        (work/Path(path).name).write_bytes(vetted[path])
    (work/"inert.c").write_text(SHIM,"ascii")
    lib=host_library(work,False)
    sz=ct.c_size_t
    lib.jh_decode.argtypes=(P(B),sz,P(Frame))
    lib.jh_changes.argtypes=(P(Frame),P(Frame))
    lib.jh_changes.restype=Delta
    lib.jh_pixel.argtypes=(XY,ct.c_int,P(XY))
    lib.jh_thp_length.argtypes=(P(B),sz,P(sz))
    lib.jh_info_decode.argtypes=(P(B),sz,P(Info))
    lib.gd_simulated_views.argtypes=(P(B),sz,P(B),sz,ct.c_int,P(sz),P(sz))
    return lib


def memory(raw):
    return (B*max(1,len(raw)))(*raw)


def compare(raw,oracle,func,output):
    array=memory(raw)
    ct.memset(ct.byref(output),0x55,ct.sizeof(output))
    before=bytes(output)
    status=func(array,len(raw),output)
    check(bytes(array)[:len(raw)]==raw,"input changed")
    try:
        result=oracle(raw)
    except g.Invalid as exc:
        check(status==exc.code and before==bytes(output),("rejection",status,exc.code,len(raw)))
        return None
    check(status==0,("host refused",status,len(raw)))
    return result


class CrossCheck:
    def __init__(self,lib):
        self.lib=lib
        self.prior=Frame()
        self.counts=Counter()

    def pixel(self,x,y,portrait_angle,expected):
        out=XY()
        status=self.lib.jh_pixel(XY(x,y),portrait_angle//90,out)
        check(status==0 and (out.x,out.y)==expected,"raw rotation")
        self.counts["coordinate_checks"]+=1

    def decode(self,raw):
        out=Frame()
        value=compare(raw,lambda b:g.decode_coordinate(b,False),self.lib.jh_decode,out)
        if value is not None:
            check(out.normalized()==value,"point fields")
            self.counts["accepted_coordinate"]+=1
            return out
        self.counts["rejected_coordinate"]+=1
        return None

    def frame(self,raw,prior,parsed,diff):
        out=self.decode(raw)
        check(out and self.prior.normalized()==prior and out.normalized()==parsed,"frame identity")
        change=self.lib.jh_changes(self.prior,out)
        for name in ("down","held","up"):
            check(getattr(change,name)==sum(1<<i for i in diff[name]),"slot changes")
        check(change.pen_end==diff["pen_end"],"stylus release")
        self.prior=out
        self.counts["slot_transitions"]+=1

    def header(self,raw):
        size=ct.c_size_t()
        value=compare(raw,g.thp_length,self.lib.jh_thp_length,size)
        if value is not None:
            check(value==size.value,"THP declared size")
        self.counts["accepted_header" if value is not None else "rejected_header"]+=1

    def info(self,raw):
        metadata=Info()
        expected=compare(raw,lambda b:g.controller_shape(b,False),self.lib.jh_info_decode,metadata)
        if expected is not None:
            check(all(getattr(metadata,key)==v for key,v in expected.items()
                      if key not in ("active_mode","has_frame_location")) and
                  bool(metadata.frame_address)==expected["has_frame_location"],"metadata fields")
        self.counts["accepted_info" if expected is not None else "rejected_info"]+=1


def info_fixture(sizes):
    """No addresses. Unit sentinels stand solely for presence of fields."""
    blob=bytearray(32)
    blob[28:30]=bytes((g.grid.ROWS,g.grid.COLS))
    for n in sizes:
        blob.extend(bytes([n])+bytes(n*2))
    base=len(blob)
    blob.extend(bytes(142))
    for at in (0,18,24,44):
        blob[base+at]=1
    for at,value in ((28,16),(48,8),(50,8),(138,g.X_COUNT),(140,g.Y_COUNT)):
        blob[base+at:base+at+2]=value.to_bytes(2,"little")
    blob[:2]=(len(blob)+2).to_bytes(2,"little")
    return g.sealed_test_data(blob)


def exercise(mirror):
    for count in range(11):
        row={"type":"fingers","rows":[[key,21359-key*2000,key*3100,10+key] for key in range(count)]}
        raw=g.synthetic_frame(row)
        mirror.decode(raw)
        for limit in range(len(raw)):
            mirror.decode(raw[:limit])
        for i in range(len(raw)):
            broken=bytearray(raw)
            broken[i]^=1
            mirror.decode(bytes(broken))
    for n in range(65536):
        body=bytearray(14)
        body[0]=128
        body[3:5]=n.to_bytes(2,"little")
        mirror.header(g.sealed_test_data(body))
    rng=random.Random(SEED)
    for sizes in [(0,)*5,g.LIMITS]+[tuple(rng.randrange(n+1) for n in g.LIMITS) for _ in range(250)]:
        sample=info_fixture(sizes)
        mirror.info(sample)
        mirror.info(sample[:-1])
        broken=bytearray(sample)
        broken[-1]^=0x40
        mirror.info(bytes(broken))
        broken[32]=6
        mirror.info(g.sealed_test_data(broken[:-2]))
    raw=g.samples()["woa_valid"]
    other=bytearray(raw)
    other[1]^=1
    # A changed *payload* with the same header still yields an opaque view.
    # Full validation is deliberately a separate responsibility.
    damaged=g.samples()["woa_bad_body"]
    check(damaged[:16]==raw[:16] and damaged!=raw,"damaged body fixture")
    cases=[(raw,raw,False,4,0,0),(raw,raw,True,0,2,len(raw)),
           (raw,damaged,True,0,2,len(raw)),
           (raw,other,True,10,2,0),(raw,raw[:16],True,9,2,0),(raw[:8],raw,True,9,1,0)]
    for first,second,known,code,calls,exposed in cases:
        reads=ct.c_size_t()
        size=ct.c_size_t()
        status=mirror.lib.gd_simulated_views(memory(first),len(first),memory(second),len(second),
                                              int(known),reads,size)
        check((status,reads.value,size.value)==(code,calls,exposed),"two in-memory views")
        mirror.counts["memory_views"]+=1


def compare_local(mirror,formats):
    """Use a second, separate host image for the three existing local drivers."""
    if __package__:
        from . import input_native as abi
    else:
        import input_native as abi
    originals={}
    work=Path(tempfile.mkdtemp(dir=BUILD,prefix="local-"))
    for module in ("JinghuRaw","JinghuThp","JinghuHid"):
        for suffix in (".c",".h"):
            path="drivers/input/"+module+suffix
            data=(g.ROOT/path).read_bytes()
            originals[path]=g.digest(data)
            (work/(module+suffix)).write_bytes(data)
    lib=host_library(work,True)
    lib.jh_raw_decode.argtypes=(abi.U32,P(B),abi.U32,P(abi.Raw))
    lib.jh_raw_filter.argtypes=(P(abi.Raw),P(I),abi.U32,P(abi.FilterScratch),P(U),abi.U32)
    lib.jh_thp_init.argtypes=(P(abi.Tracker),P(abi.Tuning))
    lib.jh_thp_frame.argtypes=(P(abi.Tracker),P(abi.Scratch),abi.U64,P(U),abi.U32,P(abi.Batch))
    lib.jh_hid_encode.argtypes=(P(abi.Batch),P(abi.Report))
    decoded=abi.Raw()
    for key,blob in g.samples().items():
        for code,fmt in enumerate(("linux_field","woa_tlv"),1):
            status=lib.jh_raw_decode(code,memory(blob),len(blob),decoded)
            check((status==0)==formats[key][fmt] and decoded.source==(0 if status else code),
                  "local raw acceptance")
            mirror.counts["local_container_decisions"]+=1
    baseline=g.input_demo.resting()
    cal=(I*abi.CELLS)(*baseline)
    scratch=abi.FilterScratch()
    residual=abi.Matrix()
    tracker,search,batch,hid=abi.Tracker(),abi.Scratch(),abi.Batch(),abi.Report()
    for index in range(abi.CELLS):
        row,col=divmod(index,g.grid.COLS)
        # Separately synthesize a coordinate report and two matrix containers
        # for one physical position in a uniformly spaced *model* plane.
        raw_x=g.grid.project(row,1,g.grid.ROWS,g.X_COUNT)
        raw_y=g.grid.project(col,1,g.grid.COLS,g.Y_COUNT)
        snapshot=g.synthetic_frame({"type":"fingers","rows":[[0,raw_x,raw_y,1]]})
        peer=Frame()
        check(mirror.lib.jh_decode(memory(snapshot),len(snapshot),peer)==0 and peer.active==1,
              "peer isolated coordinate")
        mirror.counts["peer_isolated_contacts"]+=1
        matrix=baseline[:]
        matrix[index]-=220
        expected=abi.Matrix()
        expected[(g.grid.ROWS-1-row)*g.grid.COLS+col]=220
        for code,profile in enumerate((g.input_raw.LINUX,g.input_raw.WOA),1):
            blob=g.input_demo.pack_frame(profile,index,matrix)
            payload=(B*len(blob)).from_buffer_copy(blob)
            check(lib.jh_raw_decode(code,payload,len(blob),decoded)==0 and bytes(payload)==blob and
                  decoded.source==code and decoded.matrix_offset==(186 if code==1 else 198) and
                  decoded.sequence==(0xffffffff if code==1 else index%256),"matrix extraction")
            check(lib.jh_raw_filter(decoded,cal,abi.CELLS,scratch,residual,1)==0 and
                  bytes(residual)==bytes(expected),"matrix residual and row order")
            mirror.counts["local_decoded_matrices"]+=1
            for degrees in g.grid.ROTATIONS:
                # Reset before each site. This is a single-contact geometry
                # test and makes no equivalence claim about tracking IDs.
                check(lib.jh_thp_init(tracker,abi.Tuning(degrees,100,1,1,180))==0 and
                      lib.jh_thp_frame(tracker,search,1,residual,abi.CELLS,batch)==0 and
                      lib.jh_hid_encode(batch,hid)==1 and batch.count==batch.active==1 and
                      hid.count==hid.active==1,"local digital contact")
                contact=batch.events[0].contact
                projected=g.grid.rotate(g.grid.project(col,1,g.grid.COLS,g.grid.WIDTH),
                                        g.grid.project(g.grid.ROWS-1-row,1,g.grid.ROWS,g.grid.HEIGHT),
                                        degrees)
                check((contact.x,contact.y)==projected and contact.area==1,
                      "local matrix desktop projection")
                absolute=hid.points[0]
                check(absolute.x_absolute==g.grid.project(contact.x,1,batch.width,65536) and
                      absolute.y_absolute==g.grid.project(contact.y,1,batch.height,65536) and
                      absolute.touching==1 and absolute.id==contact.id,"local HID normalization")
                p=XY()
                orientation=(degrees+270)%360
                check(mirror.lib.jh_pixel(peer.fingers[0].raw,orientation//90,p)==0 and
                      (p.x,p.y)==g.portrait(raw_x,raw_y,orientation),"peer native pixel")
                error=max(abs(contact.x-p.x),abs(contact.y-p.y))
                check(error<=1,"native model geometry divergence")
                mirror.counts["native_exact" if error==0 else "native_one_pixel"]+=1
    check(all(g.digest((g.ROOT/path).read_bytes())==value for path,value in originals.items()),
          "local source changed")
    return originals


def main():
    g.publish(g.REPORT,"native",{"status":"blocked","device_verified":False},"# 对照尚未完成\n")
    vetted,report=source.load_sources()
    native=CrossCheck(compile_subset(vetted))
    raw=g.read_bytes(g.FIX/"points.json")
    result=g.review(g.parse_json(raw),native)
    check(result==g.review(g.parse_json(raw)),"independent result")
    exercise(native)
    report["local_driver_sha256"]=compare_local(native,result["formats"])
    check(native.counts["native_exact"]==2*sum(row["exact_grid_points"] for row in result["geometry"])
          and native.counts["native_exact"]+native.counts["native_one_pixel"]==
          2*sum(row["grid_points"] for row in result["geometry"]),"native geometry totals")
    report.update(status="host-verified",kind="synthetic",seed=SEED,fixture_sha256=g.digest(raw),
                  compiled=["jh_frame.c","jh_info.c"],counts=dict(native.counts),hardware_commands=0)
    lines=["# 已审阅的 Goodix 解析器主机对照","","只在主机编译锁定的 MIT 解析文件 jh_frame.c、jh_info.c。"
           "输入由本地合成数据和仅复制内存的替身提供。没有编译 SPI 文件、运行上游脚本、读取固件或发出设备指令。",
           "","| 检查 | 数量 |","|---|---:|"]
    lines+=[f"| {k} | {v} |" for k,v in sorted(native.counts.items())]
    lines+=["","本地 JinghuRaw、JinghuThp、JinghuHid 在单独的主机库中解码 Linux 字段和 WoA 整帧。"
            "两种表示各对照四个方向的单点矩阵与同名仓库的坐标快照。"
            "逐点重新开始跟踪，量化差仅适用于均匀合成网格。","实机模式及配置编号均未知。","", "## 核过摘要的公开文本",""]
    for key,row in report["sources"].items():
        lines.append(f'- [{key} · L{row["line"]}]({row["url"]})')
    g.publish(g.REPORT,"native",report,"\n".join(lines+[""]))
    print("Goodix in-memory only",dict(native.counts))


if __name__=="__main__":
    main()
