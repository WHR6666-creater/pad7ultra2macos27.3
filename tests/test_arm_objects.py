"""Tiny non-executable Mach-O/ranlib fixtures built entirely from documented field widths."""
import struct,unittest
from tools import arm_objects as a, xnu_objects as x, zig_portable as zig

def item(arch="arm64",symbol="_jh_test",body=b"\0"*8,name=b"__text",attrs=0,section=1):
    size=len(body)
    start=232
    profile=arch=="arm64e-profile"
    header=struct.pack("<8I",0xfeedfacf,0x0100000c,a.ARCH_ID[arch],1,3,200,0,0)
    seg=struct.pack("<II16sQQQQIIII",0x19,152,b"",0,size,start,size,7,7,1,0)
    sec=struct.pack("<16s16sQQ8I",name,b"__TEXT",0,size,start,2,0,0,attrs,0,0,0)
    build=struct.pack("<6I",0x32,24,2 if profile else 1,(27<<16)+(0 if profile else 768),0,0)
    tab=b"\0"+symbol.encode("ascii")+b"\0"
    sym=struct.pack("<6I",2,24,start+size,1,start+size+16,len(tab))
    return header+seg+sec+build+sym+body+struct.pack("<IBBHQ",1,15,section,0,0)+tab


def replace(buf,at,value):
    return buf[:at]+struct.pack("<I",value)+buf[at+4:]


def member(name,payload):
    length=len(name)+len(payload)
    return (("#1/"+str(len(name))).ljust(16)+"0".ljust(12)+"0".ljust(6)+"0".ljust(6)+"644".ljust(8)
            +str(length).ljust(10)+"\x60\n").encode()+name+payload+(b"\n" if length%2 else b"")


def archive(obj,*,symbol=b"_jh_test",ref=None,index=0,tail=b""):
    names=symbol+b"\0"
    def toc(where):
        return member(b"__.SYMDEF\0\0\0",struct.pack("<4I",8,index,where,len(names))+names+tail)
    target=8+len(toc(0))
    return b"!<arch>\n"+toc(target if ref is None else ref)+member(b"unit.o\0\0",obj)


class AppleObjects(unittest.TestCase):
    def test_platforms(self):
        for arch in a.PROFILE:
            with self.subTest(arch=arch):
                result=a.parse_object(item(arch),arch)
                self.assertEqual(result["defined"],["_jh_test"])
                self.assertEqual(result["imports"],[])
                self.assertFalse(result["abi"])
                self.assertEqual(result["deployment"]["platform"],2 if arch=="arm64e-profile" else 1)
                self.assertEqual(a.flags_for(arch)[:2],["-target",a.TRIPLES[arch]])

    def test_cross_platform_rejected(self):
        for actual in a.PROFILE:
            for claim in a.PROFILE:
                if actual!=claim:
                    with self.assertRaises(ValueError):a.parse_object(item(actual),claim)

    def test_not_an_executable(self):
        for at,val in [(0,0),(4,0),(8,0x80000000),(12,2),(12,12),(16,0),(16,300),(20,300),(28,2)]:
            with self.subTest(at=at,val=val),self.assertRaises(ValueError):
                a.parse_object(replace(item(),at,val),"arm64")

    def test_all_truncations(self):
        buf=item()
        for n in range(len(buf)):
            with self.assertRaises(ValueError):a.parse_object(buf[:n],"arm64")

    def test_segment_and_command_bounds(self):
        for at,val in [(36,0),(36,74),(96,0xff),(144,0),(152,3),(156,33),(164,9),
                       (188,16),(192,2),(196,0),(200,1),(204,1),(220,0),(224,1),(228,2),(240,32)]:
            with self.subTest(at=at,val=val),self.assertRaises(ValueError):
                a.parse_object(replace(item(),at,val),"arm64")

    def test_sections_and_symbols(self):
        for buf in (item(section=2),item(section=0),item(symbol=""),item(attrs=1),item(name=b"__const")):
            with self.assertRaises(ValueError):a.parse_object(buf,"arm64")

    def test_layout_vector(self):
        values=struct.pack("<19I",*a.ALIGNMENTS)
        obj=item(symbol="_jh_abi_evidence",body=values,name=b"__const")
        result=a.parse_object(obj,"arm64",with_abi=True)
        self.assertEqual(result["abi"]["size"],1152)
        self.assertEqual(result["abi"]["tree_va"],96)
        for offset in range(19):
            with self.assertRaises(ValueError):
                a.parse_object(replace(obj,232+offset*4,0xffffffff),"arm64",with_abi=True)
        with self.assertRaises(ValueError):a.parse_object(obj,"arm64")

    def test_data_only(self):
        obj=item(name=b"__const")
        self.assertEqual(a.parse_object(obj,"arm64",data_only=True)["text_bytes"],0)
        with self.assertRaises(ValueError):a.parse_object(item(),"arm64",data_only=True)

    def test_wrong_kernel_member(self):
        with self.assertRaises(ValueError):x.check_unit(item(),"WKdmCompress_16k","arm64")
        with self.assertRaises(ValueError):x.check_unit(item(),"start","arm64")
        self.assertFalse(x.BASE["linked_kernel"])
        self.assertEqual(len(x.UNITS),8)

    def test_member_and_index(self):
        obj=item()
        buf=archive(obj)
        self.assertEqual(a.verify_archive(buf,{"unit.o":obj},{"_jh_test":"unit.o"}),1)
        for n in range(len(buf)):
            with self.assertRaises(ValueError):
                a.verify_archive(buf[:n],{"unit.o":obj},{"_jh_test":"unit.o"})

    def test_wrong_member_binding(self):
        obj=item()
        for buf in (archive(obj,ref=8),archive(obj,index=1),archive(obj,tail=b"BAD"),
                    archive(obj,symbol=b"_alt"),archive(item(symbol="_wrong")),archive(obj)+b"BAD"):
            with self.assertRaises(ValueError):a.verify_archive(buf,{"unit.o":obj},{"_jh_test":"unit.o"})
        with self.assertRaises(ValueError):a.verify_archive(archive(obj),{"other.o":obj})

    def test_compiler_restricted_location(self):
        self.assertTrue(zig.PROGRAM.is_relative_to(a.ROOT/"build"))
        self.assertEqual(zig.URI,"https://ziglang.org/download/0.17.1/zig-x86_64-windows-0.17.1.zip")
        with self.assertRaises(ValueError):zig.check_dir(a.ROOT/"outside")
        with self.assertRaises(ValueError):zig.check_dir(zig.HOME/".."/"other")
        with self.assertRaises(ValueError):zig.fetch("http://example.invalid",zig.ARCHIVE,1,1)

    def test_headers_single_cpp_unit(self):
        result=a.consumer(["_jh_boot_review","_jhmb_finish"])
        self.assertIn(b"JinghuBoot.h",result)
        self.assertIn(b"&jh_boot_review",result)
        with self.assertRaises(ValueError):a.consumer(["_jh_not(a_function)"])
