"""Bounded USB HID 1.11 short-item parser and two original Digitizers profiles.

Only recognizes the report constructs used here. No OS input API or transport.
"""
from dataclasses import dataclass

SCREEN, PAD = 1, 2
LIMITS = {SCREEN:10, PAD:3}
PACKED = {SCREEN:5, PAD:3}
APPLICATION = {SCREEN:4, PAD:5}
INPUT = {SCREEN:1, PAD:3}
FEATURE = {SCREEN:2, PAD:4}
HUT = { (13,0x42):"tip", (13,0x51):"id", (13,0x54):"count",
        (13,0x55):"maximum", (13,0x56):"tick", (1,0x30):"x", (1,0x31):"y",
        (13,0x30):"pressure", (9,1):"button1", (9,2):"button2" }


def check(ok,why):
    if not ok:
        raise ValueError("digitizer."+why)


def uint(value,maximum,minimum=0):
    return type(value) is int and minimum<=value<=maximum


def profile(kind):
    check(uint(kind,PAD,SCREEN),"kind")
    return kind


def descriptor(kind):
    """Construct compact HID short items for an offline reference."""
    pad=profile(kind)==PAD
    data=bytearray()
    def item(tag,n):
        width=1 if n<128 else 2 if n<32768 else 4
        data.append(tag+({1:1,2:2,4:3}[width]))
        data.extend(n.to_bytes(width,"little"))
    def local(usage):
        item(0x08,usage)
    def page(n):
        item(0x04,n)
    def field(usage,bits,maximum=None):
        if usage is not None:
            local(usage)
        if maximum is not None:
            item(0x24,maximum)
        item(0x74,bits)
        item(0x80,3 if usage is None else 2)
    page(13)
    local(APPLICATION[kind])
    item(0xa0,1)
    item(0x84,INPUT[kind])
    item(0x14,0)
    item(0x94,1)
    field(0x54,8,LIMITS[kind])
    local(0x56)
    item(0x24,65535)
    item(0x74,16)
    item(0x54,12)
    item(0x64,0x1001)
    item(0x80,2)
    item(0x54,0)
    item(0x64,0)
    if pad:
        page(9)
        field(1,1,1)
        local(2)
        item(0x80,2)
        field(None,6)
    for _ in range(PACKED[kind]):
        page(13)
        local(0x22)
        item(0xa0,2)
        field(0x42,1,1)
        if pad:
            field(None,7)
            field(0x51,8,255)
            page(1)
            item(0x74,12)
            for axis,bound in ((0x30,3683),(0x31,2175)):
                local(axis)
                item(0x24,bound)
                item(0x80,2)
            page(13)
            field(0x30,16,65535)
        else:
            field(0x51,5,20)
            field(None,2,1)
            page(1)
            item(0x24,65535)
            item(0x74,16)
            for axis in (0x30,0x31):
                local(axis)
                item(0x80,2)
        data.append(0xc0)
    page(13)
    item(0x84,FEATURE[kind])
    local(0x55)
    item(0x24,LIMITS[kind])
    item(0x74,8)
    item(0xb0,2)
    data.append(0xc0)
    return bytes(data)


@dataclass(frozen=True)
class Field:
    slot:int
    name:str
    offset:int
    width:int
    maximum:int
    unit:int
    exponent:int


@dataclass(frozen=True)
class Layout:
    kind:int
    input_bytes:int
    feature_bytes:int
    inputs:tuple
    features:tuple

    def fields(self,feature):
        return self.features if feature else self.inputs

    def decode(self,packet,feature=False):
        size=self.feature_bytes if feature else self.input_bytes
        rid=FEATURE[self.kind] if feature else INPUT[self.kind]
        check(type(packet) is bytes and len(packet)==size and packet[0]==rid,"report_header")
        bits=int.from_bytes(packet,"little")
        rows=[{} for _ in range(1 if feature else 1+PACKED[self.kind])]
        for field in self.fields(feature):
            field_value=(bits>>field.offset)&((1<<field.width)-1)
            if field.name=="reserved":
                check(not field_value,"reserved")
            else:
                check(field_value<=field.maximum,"logical_range")
                rows[field.slot][field.name]=field_value
        if feature:
            check(rows[0]["maximum"]==LIMITS[self.kind],"feature_limit")
        return rows

    def encode(self,rows,feature=False):
        size=self.feature_bytes if feature else self.input_bytes
        bits=FEATURE[self.kind] if feature else INPUT[self.kind]
        check(type(rows) is list and len(rows)==(1 if feature else 1+PACKED[self.kind]),"slots")
        for field in self.fields(feature):
            if field.name=="reserved":
                continue
            slot=rows[field.slot]
            check(type(slot) is dict and field.name in slot,"missing_field")
            n=slot[field.name]
            check(uint(n,field.maximum),"logical_range")
            bits|=n<<field.offset
        report=bits.to_bytes(size,"little")
        check(self.decode(report,feature)==rows,"unexpected_field")
        return report


def expected(kind):
    """Independent layout contract. Offsets include the 8-bit report prefix."""
    pad=profile(kind)==PAD
    inputs=[Field(0,"count",8,8,LIMITS[kind],0,0),Field(0,"tick",16,16,65535,4097,-4)]
    if pad:
        inputs.extend((Field(0,"button1",32,1,1,0,0),Field(0,"button2",33,1,1,0,0),
                       Field(0,"reserved",34,6,1,0,0)))
    for i in range(PACKED[kind]):
        start=40+56*i if pad else 32+40*i
        spec=(("tip",1,1),("reserved",7,1),("id",8,255),("x",12,3683),
              ("y",12,2175),("pressure",16,65535)) if pad else (
              ("tip",1,1),("id",5,20),("reserved",2,1),("x",16,65535),("y",16,65535))
        for name,width,bound in spec:
            inputs.append(Field(i+1,name,start,width,bound,0,0))
            start+=width
    return Layout(kind,26 if pad else 29,2,tuple(inputs),
                  (Field(0,"maximum",8,8,LIMITS[kind],0,0),))


def parse(raw):
    """Decode actual field boundaries from HID items, never from C struct layout."""
    check(type(raw) is bytes and 0<len(raw)<=1024,"descriptor_size")
    glob={}
    usage=None
    kind=None
    opened=closed=False
    offset={8:8,11:8}
    rows={8:[],11:[]}
    pos=slot=fingers=0
    while pos<len(raw):
        check(not closed,"descriptor_tail")
        key=raw[pos]
        count=(0,1,2,4)[key&3]
        tag,category=key>>4,(key>>2)&3
        pos+=1
        check(pos+count<=len(raw) and key!=254 and category!=3,"short_item")
        number=int.from_bytes(raw[pos:pos+count],"little")
        pos+=count
        if key==0xc0:
            check(opened and not usage,"unbalanced")
            if slot:
                slot=0
            else:
                closed=True
            continue
        check(count and (opened or not rows[8]),"empty_item")
        if category==1:
            check(tag in (0,1,2,5,6,7,8,9),"global_item")
            if tag==1:
                check(number==0,"logical_minimum")
            if tag==5:
                check(number<16,"exponent")
                number=number-16 if number>=8 else number
            if tag==8:
                check(1<=number<=255,"report_id")
            if tag==9:
                check(number==1,"report_count")
            glob[tag]=number
        elif category==2:
            check(tag==0 and usage is None and 0 in glob and number<=255,"local_usage")
            usage=(glob[0],number)
        elif tag==10:
            if not opened:
                check(number==1 and usage in ((13,4),(13,5)),"application")
                kind=SCREEN if usage==(13,4) else PAD
                opened=True
            else:
                check(not slot and number==2 and usage==(13,0x22),"finger_collection")
                fingers+=1
                slot=fingers
            usage=None
        else:
            check(opened and tag in (8,11) and number in (2,3),"main_item")
            rid=INPUT[kind] if tag==8 else FEATURE[kind]
            check(glob.get(8)==rid and glob.get(9)==1 and glob.get(1)==0,"report_state")
            width=glob.get(7,0)
            maximum=glob.get(2,-1)
            check(1<=width<=32 and 0<=maximum<1<<width,"field_bounds")
            if number==3:
                check(usage is None,"constant_usage")
                name="reserved"
            else:
                check(usage in HUT,"usage")
                name=HUT[usage]
            rows[tag].append(Field(slot,name,offset[tag],width,maximum,glob.get(6,0),glob.get(5,0)))
            offset[tag]+=width
            usage=None
    check(closed and not slot and fingers==PACKED[kind],"collection_end")
    check(all(n%8==0 for n in offset.values()),"alignment")
    layout=Layout(kind,offset[8]//8,offset[11]//8,tuple(rows[8]),tuple(rows[11]))
    check(layout==expected(kind),"profile_mismatch")
    return layout
