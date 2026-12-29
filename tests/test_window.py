import unittest,json
from pathlib import Path
from tools import window as w
from tools import source_memory as sm
from tools import jinghu_memory as jm

M,G=w.M,w.G
class Window(unittest.TestCase):
    def test_high_cap_with_hidden_bank(self):
        self.assertEqual(w.auto_size([(4*G,12*G),[32*G,33*G]]),16*G)
        self.assertEqual(w.auto_size([(4*G,12*G-8192)]),8*G)
        self.assertEqual(w.auto_size([(0,2*G)]),256*M)
        self.assertEqual(w.auto_size([(jm.MAX-3*G,jm.MAX)]),256*M)
    def test_outside_only_below(self):
        r=w.outside([(M,2*M),(32*G,33*G)],4*G,(0,33*G),4096,[(M+1,M+2)])
        self.assertEqual(r["eligible"],M-4096)
        self.assertEqual(r["rejected"][0]["bytes"],G)
    def test_no_origin_shift(self):
        self.assertEqual(w.outside([(M,2*M)],4*G,(3*M,12*G),4096)["eligible"],0)
    def test_outside_span_not_union(self):
        r=w.outside([(M,2*M),(3*G-M,3*G)],4*G,(0,12*G),16384)
        self.assertEqual(r["span"],3*G)
        self.assertEqual(r["eligible"],2*M)
        with self.assertRaisesRegex(ValueError,"APERTURE"):
            w.outside([(M,2*M),(5*G,5*G+M)],8*G,(0,12*G),4096)
    def test_kept_fragmentation_blocks(self):
        with self.assertRaisesRegex(ValueError,"SLOTS"):
            w.outside([(M,4*M)],4*G,(0,12*G),4096,[(2*M,2*M+5)],1)
    def test_contiguous_head_required(self):
        runs=[(4*G+2*i*M,4*G+(2*i+1)*M) for i in range(1024)]
        with self.assertRaisesRegex(ValueError,"CONTIGUOUS"):
            w.model(runs,[],4096,layout_used=128*M,offset=0,dram_bounds=(0,12*G))
    def test_reserve_bitmap_pv(self):
        r=w.model([(4*G,12*G-8192)],[(M,16*M)],4096,layout_used=128*M,offset=0,dram_bounds=(0,12*G))
        self.assertEqual(r["early_reserve"],128*M)
        self.assertEqual(r["window_excluded"][0]["bytes"],8192)
        self.assertEqual(r["valid_bitmap_bytes"],512)
        self.assertEqual(r["partial_metadata_bytes"],(8*G+16*M)//4096*10+512)
        self.assertIsNone(r["xnu_owned_bytes"])
    def test_invalid_page_and_overflow(self):
        for p in (8192,0,True):
            with self.assertRaises(ValueError):w.outside([],0,(0,G),p)
        with self.assertRaises(ValueError):w.round_up(jm.MAX,4096)
    def test_memory_source_extraction_locks(self):
        locked=json.loads((sm.ROOT/"reports/memory/source-delta.json").read_text("utf8"))
        self.assertFalse(locked["device_verified"])
        self.assertEqual(locked["static_union_bytes"],10128646144)
        self.assertEqual(locked["active_dynamic"],10)
        self.assertEqual(locked["dynamic_below_4g_bytes"],155*M)
        self.assertEqual(locked["differences"]["added"],[])
        self.assertEqual(locked["differences"]["removed"],[])
        self.assertTrue(any(n.get("unit_mismatch") for n in locked["nodes"]))
        for cases in locked["counterfactuals"].values():
            self.assertLess(cases["plus_bank2_comment_prefix"]["bytes"],10*G)
            self.assertLess(cases["plus_heap"]["bytes"],11*G)
    def test_malformed_descriptor(self):
        with self.assertRaises(ValueError):sm.parse_mu("not a descriptor")
