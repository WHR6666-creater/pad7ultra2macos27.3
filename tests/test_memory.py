from pathlib import Path
import json
import tempfile
from copy import deepcopy
import subprocess
import sys
import random
import unittest
from tools import jinghu_memory as m

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT/"fixtures/o80-synthetic.json"

class Memory(unittest.TestCase):
    def setUp(self):
        self.s=json.loads(SAMPLE.read_text("utf8"))

    def test_totals(self):
        r=m.audit(self.s)
        self.assertEqual(r["static_union_bytes"],10128646144)
        self.assertEqual(r["static_union_bytes"]/2**20,9659.4296875)
        p=r["pages"]
        self.assertEqual(p["4096"]["handoff_candidate_bytes"],10128646144-128*2**20)
        self.assertEqual(p["16384"]["handoff_candidate_bytes"],p["4096"]["handoff_candidate_bytes"]-8192)
        self.assertEqual(p["4096"]["banks"]["Bank0"]["bytes"],1605828608)
        self.assertEqual(p["4096"]["banks"]["Bank2"]["bytes"],0)
        self.assertEqual(p["16384"]["deficit_bytes"]["10"],10*2**30 - (10128646144 - 128*2**20 - 8192))
        self.assertIsNone(r["runtime_free_bytes"])
        self.assertIsNone(r["xnu_owned_bytes"])
        self.assertFalse(r["device_verified"])

    def test_duplicates_adjacent_nested_and_order(self):
        r=m.audit(self.s)
        self.s["ram"].append(self.s["ram"][0])
        self.s["windows"].append(self.s["windows"][0])
        self.assertEqual(m.audit(self.s)["pages"],r["pages"])
        self.assertEqual(m.merge([(20,30),(11,19),(10,20),(32,34),(20,30)]),[(10,30),(32,34)])
        self.assertEqual(m.subtract([(1,9),(12,80)],[(7,14),(2,3),(64,100)]),[(1,2),(3,7),(14,64)])
        before=m.audit(self.s)
        for k in ("ram","windows","exclude"):
            self.s[k].reverse()
        self.assertEqual(m.audit(self.s),before)

    def test_unknown_even_if_marked_conventional(self):
        self.s["windows"][-1]["owner"]="conventional"
        self.assertEqual(m.audit(self.s)["pages"]["4096"]["banks"]["Bank2"]["bytes"],0)

    def test_only_intersection_and_page_edges(self):
        self.assertEqual(m.intersect([(0,9),(14,20)],[(5,16),(17,18)]),[(5,9),(14,16),(17,18)])
        self.assertEqual(m.align([(1,8193),(8194,12288)],4096),[(4096,8192)])
        self.assertEqual(m.align([(m.MAX-30,m.MAX)],4096),[])
        self.assertEqual(m.align([(1<<36,(1<<36)+16384)],16384),[(1<<36,(1<<36)+16384)])

    def test_boundaries_and_bad_types(self):
        for v in [True,False,None,-1,0.5,"-1","",2**64,"0x10000000000000000","0x1g",[]]:
            with self.subTest(v=v),self.assertRaises(ValueError):m.u64(v)
        for v in [dict(start=10,end=10),dict(start=3,end=2),dict(start=m.MAX,size=1),
                  dict(start=0,size=0),dict(start=1,end=2,size=1)]:
            with self.assertRaises(ValueError):m.interval(v)
        self.assertEqual(m.interval(dict(start="0x100000004",size=1)),(2**32+4,2**32+5))

    def test_blocked(self):
        for k,v in (("board","O81A"),("device","violin"),("expected_firmware","v99"),
                    ("build","26C91"),("build","26C5035r"),("unresolved",["CMA"])):
            row=m.audit({**self.s,k:v})
            self.assertEqual(row["status"],"blocked")
            self.assertNotIn("pages",row)
        self.s["windows"][0]["firmware"]="other"
        self.assertIn("E_SOURCE_FIRMWARE",m.audit(self.s)["reasons"])

    def test_required_fields(self):
        for key in ("source","firmware","page_size","ram","windows","exclude","installed_bytes"):
            x=deepcopy(self.s)
            del x[key]
            with self.subTest(k=key), self.assertRaises(ValueError): m.audit(x)
        for key in ("ram","windows","exclude"):
            x=deepcopy(self.s)
            del x[key][0]["source"]
            with self.assertRaises(ValueError): m.audit(x)

    def test_owner_conflict(self):
        self.s["windows"].append({**self.s["windows"][0],"owner":"tee"})
        self.s["ram"].append({**self.s["ram"][0],"bank":"Bank1"})
        self.assertEqual(m.audit(self.s)["reasons"],["E_BANK_OVERLAP_Bank0_Bank1","E_OWNER_CONFLICT"])

    def test_runtime_excluded(self):
        self.s["windows"][0]["attributes"]="0x8000000000000000"
        self.assertEqual(m.audit(self.s)["static_union_bytes"],10128646144-236*2**20)

    def test_cli_reproducible_and_no_stale_output(self):
        (ROOT/"build").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/"build") as tmp:
            def run(p):
                return subprocess.run([sys.executable,"tools/jinghu_memory.py","--input",str(p),"--out",tmp],
                    cwd=ROOT,capture_output=True).returncode
            def read():
                return [(Path(tmp)/f"summary.{ext}").read_bytes() for ext in ["json","md"]]
            self.assertEqual(run(SAMPLE),0)
            first=read()
            self.assertEqual(run(SAMPLE),0)
            self.assertEqual(first,read())
            self.assertEqual(run("fixtures/o80-damaged.json"),2)
            bad=read()
            self.assertEqual(json.loads(bad[0])["status"],"blocked")
            self.assertNotIn(b"evaluated",bad[1])
            self.assertEqual(run("fixtures/nonexistent.json"),2)

    def test_randomized_byte_oracle(self):
        # Independent coverage bitmaps. A full page must survive every byte.
        rng=random.Random(8122026)
        for page in m.PAGES:
            n=8*page
            for _ in range(160):
                groups=[]; maps=[]
                for i in range(3):
                    spans=[tuple(sorted(rng.sample(range(n+1),2))) for _ in range(rng.randrange(1,7))]
                    mask=bytearray(n)
                    for a,b in spans: mask[a:b]=b"\x01"*(b-a)
                    groups.append(spans)
                    maps.append(mask)
                expected={a for a in range(0,n,page) if all(maps[0][a:a+page]) and all(maps[1][a:a+page])
                          and not any(maps[2][a:a+page])}
                actual=m.align(m.subtract(m.intersect(groups[0],groups[1]),groups[2]),page)
                self.assertEqual(expected,{i for a,b in actual for i in range(a,b,page)})
