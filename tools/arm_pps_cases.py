"""Bounded in-memory vectors for four local, integer-only board functions.

No files, target addresses, transport, request builder or device interfaces.
The three baselines are fixed expectations, the host library and call(name,...).
"""
import ctypes as ct
import struct

MASK = 0xffffffff
DECODE = "jh_power_decode"
PPS = "jh_pps_check"
OVERLAP = "jh_fixed5_overlap"
CONTRACT = "jh_contract_check"
U = ct.c_uint32
P = ct.POINTER(U)
SIGNATURES = {
    DECODE: (ct.c_int, (U, P)),
    PPS: (ct.c_int, (U, P)),
    OVERLAP: (U, (U, U, U, U)),
    CONTRACT: (ct.c_int, (P, U, U, U, U, P)),
}

# Existing host fixture pd-pps-points.json, transcribed without runtime access.
# The last column is always an unchanged saved synthetic object.
SOURCE = (0x1912c, 0x2d12c, 0x3c12c, 0x4b12c, 0x64145, 0xc1a42241)
REDUCED = (*SOURCE[:4], 0x6412c, 0xc1a4223c)
SAVED = (
    (1, 1, 5000, 2000, 0x100320c8),
    (1, 1, 5000, 3000, 0x1004b12c),
    (1, 2, 9000, 3000, 0x2004b12c),
    (1, 3, 12000, 3000, 0x3004b12c),
    (1, 4, 15000, 3000, 0x4004b12c),
    (1, 5, 20000, 3000, 0x5004b12c),
    (1, 5, 20000, 3250, 0x50051545),
    (2, 6, 5000, 2000, 0x6001f428),
    (2, 6, 5000, 3000, 0x6001f43c),
    (2, 6, 5000, 3250, 0x6001f441),
    (2, 6, 9000, 3000, 0x6003843c),
    (2, 6, 9000, 3250, 0x60038441),
    (2, 6, 12000, 3000, 0x6004b03c),
    (2, 6, 12000, 3250, 0x6004b041),
    (2, 6, 15000, 3000, 0x6005dc3c),
    (2, 6, 15000, 3250, 0x6005dc41),
    (2, 6, 20000, 3000, 0x6007d03c),
    (2, 6, 20000, 3250, 0x6007d041),
)
LIMITED = 0xc9a42241
SINK5 = 0x190c8
BASE = (5000, 1, 65000, 20000, 3250)


def words(values):
    return struct.pack("<" + "I"*len(values), *values)


def decode_vectors():
    # None denotes a malformed supported supply, () a different supply type.
    offers = [
        (SINK5, (1, 5000, 5000, 2000, 0)),
        (0x19001, (1, 5000, 5000, 10, 0)),
        (0x191f4, (1, 5000, 5000, 5000, 0)),
        (0x641f4, (1, 20000, 20000, 5000, 0)),
        (SOURCE[5], (2, 3400, 21000, 3250, 0)),
        (REDUCED[5], (2, 3400, 21000, 3000, 0)),
        (LIMITED, (2, 3400, 21000, 3250, 1)),
        (0xc1a42164, (2, 3300, 21000, 5000, 0)),
        (0xc0422101, (2, 3300, 3300, 50, 0)),
        (0xc1a42101, (2, 3300, 21000, 50, 0)),
    ]
    for word, mv, ma in zip(SOURCE[:5], (5000,9000,12000,15000,20000), (3000,)*4+(3250,)):
        offers.append((word,(1,mv,mv,ma,0)))
    for word in (0,0x18d2c,0x6452c,0x19000,0x191f5,0xc1a42165,0xc1a42041,
                 0xc1a62241,0xc0422201,0xc1a42200,0xc1a422c1,0xc1a52241,
                 0xc3a42241,0xc5a42241):
        offers.append((word,None))
    for word in (MASK,0x40000000,0x80000000,0xd1a42241,0xe1a42241):
        offers.append((word,()))
    for word,decoded in offers:
        code = -1 if decoded is None else int(bool(decoded))
        yield DECODE,(word,bytearray([165]*20)),code,words(decoded) if decoded else bytes(20)
    for word in (SOURCE[0],SOURCE[5],0,MASK):
        yield DECODE,(word,0),-1,None


def point_vectors():
    for kind,idx,mv,ma,_ in SAVED:
        high = ma>3000
        cable_issue = 24 if high else 0
        for c,m,limit,reason in (
            (5000,1,65000,0), (3000,0,60000,cable_issue+(64 if mv*ma>60000000 else 0)),
            (5000,0,0,16 if high else 0), (0,0,0,20 if high else 4),
        ):
            yield PPS,(SOURCE[idx-1],words((c,m,limit,mv,ma))),1 if kind==1 else reason,None
    for word,trace,code in (
        (SOURCE[-1],None,-1), (0,BASE,-1), (MASK,BASE,1), (LIMITED,BASE,0),
        (LIMITED,(5000,1,0,20000,3250),32), (LIMITED,(0,0,0,21000,5000),54),
        (LIMITED,(3000,0,60000,21000,5000),90),
        (SOURCE[-1],(5000,1,65000,20020,3250),64),
        (SOURCE[-1],(5000,1,65000,19980,3250),0),
        (SOURCE[-1],(5000,1,65000,3300,50),2),
        (SOURCE[-1],(5000,1,65000,3400,50),0),
        (SOURCE[-1],(5000,1,65000,12000,5000),2),
        (0xc1a42164,(5000,1,105000,21000,5000),0),
        (0xc1a42164,(5000,1,104999,21000,5000),64),
        (REDUCED[-1],BASE,2),
    ):
        yield PPS,(word,0 if trace is None else words(trace)),code,None
    for offset,value in ((0,3000),(0,0),(0,4999),(0,MASK),(1,2),(1,MASK),(2,240001),
                         (2,MASK),(3,3280),(3,21020),(3,19999),(3,MASK),(4,0),(4,3251),
                         (4,5050),(4,MASK)):
        trace=list(BASE)
        trace[offset]=value
        yield PPS,(SOURCE[-1],words(trace)),-1,None


def overlap_vectors():
    for supply,sink,common in ((SOURCE[0],SINK5,2000),(SINK5,SOURCE[0],2000),
                               (0x19001,SINK5,10),(SOURCE[0],SOURCE[0],3000)):
        for mv,ma in ((4999,3000),(5000,0),(5000,1),(5000,1999),(5000,2000),
                      (5001,2001),(5499,3000),(5500,3000),(5501,3000),(5500,3001),
                      (MASK,3000),(5500,MASK)):
            answer=min(ma,common) if 5000<=mv<=5500 and ma<=3000 else 0
            yield OVERLAP,(supply,sink,mv,ma),answer,None
    for word in (0,MASK,SOURCE[1],SOURCE[4],SOURCE[5],0x19000):
        yield OVERLAP,(word,SINK5,5500,3000),0,None
        yield OVERLAP,(SOURCE[0],word,5500,3000),0,None


def contract_vectors():
    for kind,index,mv,ma,saved in SAVED:
        high=ma>3000
        lower_status=(-1 if kind==1 else 26+(64 if mv*ma>60000000 else 0)) if high else 0
        trace=(5000,1,65000,mv,ma)
        for caps,i,declared,obs,expected in (
            (SOURCE,index,kind,trace,0),
            (SOURCE,index,3-kind,trace,-1),
            (SOURCE,1 if index!=1 else 2,kind,trace,-1),
            (SOURCE,index,kind,(5000,1,65000,mv-20,ma),-1),
            (SOURCE,index,kind,(5000,1,65000,mv,ma-50),-1),
            (SOURCE,index,kind,(5000,0,65000,mv,ma),16 if high else 0),
            (SOURCE,index,kind,(3000,0,65000,mv,ma),(8 if kind==1 else 24) if high else 0),
            (SOURCE,index,kind,(5000,1,mv*ma//1000-1,mv,ma),64),
            (REDUCED,index,kind,(3000,0,60000,mv,ma),lower_status),
        ):
            yield CONTRACT,(words(caps),len(caps),saved,i,declared,words(obs)),expected,None
    saved=SAVED[-1][-1]
    for caps,count,index,kind,obs,expected in (
        (None,6,6,2,BASE,-1),(SOURCE,6,6,2,None,-1),(SOURCE,0,6,2,BASE,-1),
        (SOURCE+(0,0),8,6,2,BASE,-1),(SOURCE,6,0,2,BASE,-1),(SOURCE,6,7,2,BASE,-1),
        (SOURCE,6,6,0,BASE,-1),(SOURCE,6,6,MASK,BASE,-1),
        ((0,)+SOURCE[1:],6,6,2,BASE,-1),((SOURCE[1],)+SOURCE[1:],6,6,2,BASE,-1),
        ((SOURCE[0],)+SOURCE[:5],6,6,2,BASE,-1),(SOURCE+(SOURCE[0],),7,6,2,BASE,-1),
        (SOURCE[:5]+(LIMITED,),6,6,2,(5000,1,0,20000,3250),32),
        (SOURCE,6,6,2,(0,0,0,20000,3250),20),
    ):
        yield CONTRACT,(words(caps) if caps else 0,count,saved,index,kind,
                        words(obs) if obs else 0),expected,None
    # Generic parser length extremes. No charger claim for this alternative table.
    for caps in (SOURCE[:1],SOURCE[:1]+(0x1e12c,)+SOURCE[1:]):
        yield CONTRACT,(words(caps),len(caps),SAVED[0][-1],1,1,words((5000,1,65000,5000,2000))),0,None


def vectors():
    yield from decode_vectors()
    yield from point_vectors()
    yield from overlap_vectors()
    yield from contract_vectors()


def _host(fn,name,args):
    """Own ctypes blocks only for the host call. No pointers cross into call()."""
    buffers=[]
    params=[]
    for spec,value in zip(SIGNATURES[name][1],args):
        if spec is U:
            params.append(value)
        elif value==0:
            params.append(None)
        else:
            block=(U*(len(value)//4)).from_buffer_copy(value)
            buffers.append((value,block))
            params.append(block)
    result=fn(*params)&MASK
    output=None
    for value,block in buffers:
        if type(value) is bytearray:
            output=bytes(block)
        elif bytes(block)!=value:
            raise AssertionError(name+" host modified input")
    return result,output


def run(call,lib):
    """Invoke both backends, compare uint32 results and every output byte."""
    previous=[]
    totals={name:0 for name in SIGNATURES}
    totals.update(cases=0,output_blocks=0,null_arguments=0,invalid=0,
                  consistent_contracts=0,denied_contracts=0)
    try:
        for name,(result,signature) in SIGNATURES.items():
            fn=getattr(lib,name)
            previous.append((fn,fn.argtypes,fn.restype))
            fn.argtypes=signature
            fn.restype=result
        for index,(name,args,code,expected) in enumerate(vectors()):
            baseline=_host(getattr(lib,name),name,args)
            if baseline!=(code&MASK,expected):
                raise AssertionError((name,index,"host reference",baseline[0],code&MASK))
            result=call(name,*args)
            output=next((bytes(arg) for arg in args if type(arg) is bytearray),None)
            if type(result) is not int or (result&MASK,output)!=baseline:
                raise AssertionError((name,index,"target result or output",result,baseline[0]))
            totals[name]+=1
            totals["cases"]+=1
            totals["output_blocks"]+=int(expected is not None)
            totals["null_arguments"]+=sum(int(t is P and arg==0)
                                           for t,arg in zip(SIGNATURES[name][1],args))
            totals["invalid"]+=int(code<0)
            if name==CONTRACT:
                totals["consistent_contracts" if code==0 else "denied_contracts"]+=1
    finally:
        for fn,argtypes,restype in previous:
            fn.argtypes=argtypes
            fn.restype=restype
    return totals
