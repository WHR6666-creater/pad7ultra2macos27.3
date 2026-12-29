import json,unittest,struct,random
from tools.o80_platform import ROOT,validate,trace,ramlog

class Platform(unittest.TestCase):
    def setUp(self):
        self.d=json.loads((ROOT/"reports/platform.json").read_text("utf8"))
        self.samples=[dict(mpidr=n,ipi_ack=True,cntfrq=1000000,tick0=4,tick1=91,timer_irq=27) for n in self.d["mpidr"]]
    def test_replay(self):
        self.assertEqual(trace(self.d,self.samples[::-1]),1000000)
        self.assertEqual(self.d["timer_intid"],[29,30,27,26])
        self.assertEqual(self.d["board_id_expression"],"0x9080101")
        self.assertIsNone(self.d["observed_cntfrq"])
        self.assertEqual(list(map(len,self.d["clusters"])),[2,2,4,2])
    def test_bad_trace(self):
        for k,v in [("mpidr",0),("ipi_ack",False),("timer_irq",11),("tick1",0),("cntfrq",0),("cntfrq",1001000)]:
            rows=[dict(r) for r in self.samples]
            rows[-1][k]=v
            with self.subTest(k=k), self.assertRaises(ValueError):trace(self.d,rows)
        with self.assertRaises(ValueError):trace(self.d,self.samples[:-1])
    def test_broken_resources(self):
        for k,v in [("stride",0),("stride",65536),("distributor",self.d["gic"]["redistributors"]),
                    ("redistributors",[2**64-65536,0x280000])]:
            with self.assertRaises(ValueError): validate({**self.d,"gic":{**self.d["gic"],k:v}})
        with self.assertRaises(ValueError):validate({**self.d,"ppi":[16,14,11,10]})
    def test_ring_replay(self):
        rng=random.Random(801)
        for capacity in (1,2,7,256,65537):
            for length in (0,capacity-1,capacity,capacity+1,3*capacity+3):
                s=rng.randbytes(length)
                b=bytearray(capacity)
                for i,x in enumerate(s):b[i%capacity]=x
                head=struct.pack("<III",0x43474244,length%capacity,min(length,capacity))
                self.assertEqual(ramlog(head+bytes(b)),s[-capacity:])
    def test_bad_logs(self):
        with self.assertRaises(ValueError):ramlog(b"")
        for magic,pos,size in ((0,1,1),(0x43474244,0,2),(0x43474244,4,4),(0x43474244,1,5)):
            with self.assertRaises(ValueError):ramlog(struct.pack("<III",magic,pos,size)+b"1234")
