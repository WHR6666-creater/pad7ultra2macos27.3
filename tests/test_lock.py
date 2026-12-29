import unittest,json,re
from tools.catalog import ROOT,catalog
from tools.board import BOARD

class Lock(unittest.TestCase):
    def setUp(self):
        self.rows=json.loads((ROOT/"repo-lock.json").read_text("utf8"))
        self.by={r["slug"]:r for r in self.rows}

    def test_p0_pins(self):
        _,p0=catalog()
        self.assertEqual(set(self.by),set(p0))
        self.assertEqual(len(self.rows),10)
        for r in self.rows:
            self.assertTrue(r["source_obtained"] and r["remote_resolved"])
            self.assertFalse(r["compiled"] or r["local_modifications"])
            self.assertRegex(r["resolved_sha"],r"^[0-9a-f]{40}$")
            self.assertEqual(r["selected_paths"],sorted(r["files"]))
            self.assertFalse(r["manifest_differences"])
            for digest in r["files"].values(): self.assertRegex(digest,r"^[a-f0-9]{64}$")
    def test_derived_refs(self):
        main=self.by["UniXNU/UniXNU"]
        violin=self.by["liang1228/UniXNU-violin"]
        self.assertEqual(main["gitlinks"]["drivers/DarwinBoot"],self.by["UniXNU/DarwinBoot"]["resolved_sha"])
        pin=next(f for f in violin["feeds"] if f["kind"]=="soc")
        self.assertEqual(pin["commit"],self.by["liang1228/UniXNU-xring-o1-common"]["resolved_sha"])
        for r in self.rows:
            if r["slug"].startswith("yzddmr6/"):
                self.assertNotEqual(r["annotated_tag_sha"],r["resolved_sha"])
                self.assertIn(r["resolved_sha"],{p["sha"] for p in r["manifest_references"]})
    def test_evidence_binds_to_lock(self):
        for e in json.loads((BOARD/"board.draft.json").read_text("utf8"))["items"]:
            if e["repository"] not in self.by: continue
            row=next(r for r in self.rows if r["slug"]==e["repository"] and r["resolved_sha"]==e["commit"])
            self.assertEqual(row["files"][e["file"]],e["sha256"])
    def test_o80_holdouts(self):
        s=json.loads((ROOT/"reports/memory/source-delta.json").read_text("utf8"))
        self.assertIn("perf",{r["label"] for r in s["disabled_references"]})
        self.assertEqual(s["layout_header_values"]["XR_CMA_MEM_SIZE"],108<<20)
        self.assertEqual(s["dynamic_request_bytes"],811<<20)
        for tests in s["counterfactuals"].values():
            self.assertLess(tests["gap_and_heap_only"]["bytes"],10<<30)
            self.assertLess(tests["full_bank2_negative"]["bytes"],11<<30)
            self.assertTrue(all(r["authorized_increment_bytes"]==0 for r in tests.values()))
