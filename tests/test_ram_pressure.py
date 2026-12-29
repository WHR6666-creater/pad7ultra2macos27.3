from copy import deepcopy
import unittest
from tools import ram_pressure as rp

mu, M, G = rp.mu, rp.M, rp.G


class PoolOverlap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = mu.policy()
        cls.held, cls.low, cls.high = rp.inputs()
        cls.report = rp.collect()

    def paired(self, case, before):
        loc = rp.place(self.p, self.low, self.high, case)
        return rp.make(self.p, self.held, self.low + self.high, loc, before)

    def test_budget_and_order(self):
        self.assertEqual(len(self.held), 26)
        self.assertEqual([len(self.low), len(self.high)], [4, 6])
        self.assertEqual(sum(x["size"] for x in self.low), 155 * M)
        self.assertEqual(sum(x["size"] for x in self.high), 656 * M)
        self.assertEqual(sum(x["size"] for x in self.low if x["no_map"]), 39 * M)

    def test_population_and_rejections(self):
        r = self.report
        self.assertEqual(r["comparisons"] + 2 * len(r["rejected"]), 2 * r["trees"])
        self.assertEqual(r["trees"], 136)
        self.assertEqual(r["random_pairs"], 64)
        self.assertTrue(
            all(x["reason"] == "E_NO_MAIN" and x["candidate_bytes"] is None for x in r["rejected"])
        )
        self.assertGreater(len(r["rejected"]), 0)
        self.assertEqual(r["bank2_claimed_bytes"], 0)
        for field in ("handoff_candidate_bytes", "xnu_owned_bytes", "runtime_free_bytes"):
            self.assertIsNone(r[field])

    def test_low_only_preserves_main(self):
        for pg in (4096, 16384):
            x = self.report["cases"]["all_low"]
            a = x["early_fixed"][str(pg)]
            self.assertEqual(x["early_fixed"], x["late_resolved"])
            self.assertEqual(a["bank0_remaining_bytes"], 1605828608 - 811 * M)
            self.assertEqual(a["bank1_remaining_bytes"], 8000 * M - (8192 if pg == 4096 else 16384))

    def test_same_capacity_different_contiguous_clip(self):
        c = self.report["cases"]
        for pg in ("4096", "16384"):
            for name in ("head", "tail", "middle"):
                a, b = c[name]["early_fixed"][pg], c[name]["late_resolved"][pg]
                self.assertEqual(
                    b["synthetic_candidate_bytes"],
                    c["all_low"]["late_resolved"][pg]["synthetic_candidate_bytes"],
                )
                self.assertEqual(a["bank0_remaining_bytes"], 1605828608 - 155 * M)
                self.assertEqual(
                    a["additional_loss_from_clipping_bytes"],
                    b["synthetic_candidate_bytes"] - a["synthetic_candidate_bytes"],
                )
            self.assertEqual(c["head"]["early_fixed"][pg]["bank1_remaining_bytes"], 512 * M)
            self.assertEqual(c["middle"]["early_fixed"][pg]["bank1_remaining_bytes"], 4 * G)
            self.assertEqual(
                c["tail"]["early_fixed"][pg]["additional_loss_from_clipping_bytes"],
                8192 if pg == "4096" else 0,
            )

    def test_each_pool_required(self):
        data = self.paired("middle", False)
        for k in data[2]["dynamic"]:
            d = deepcopy(data)
            del d[2]["dynamic"][k]
            reason = mu.evaluate(self.p, d, mu.observation(self.p, *d))
            self.assertEqual(reason["status"], "blocked")
            self.assertIn("dynamic_reservation", reason["reasons"])

    def test_cross_capture_or_overlap(self):
        d = self.paired("head", False)
        dyn = d[2]["dynamic"]
        ref = dyn["/reserved-memory/xring_isp_faceid"]
        ref["start"] = dyn["/reserved-memory/xring_heap_cpa"]["start"]
        a = mu.evaluate(self.p, d, mu.observation(self.p, *d))
        self.assertIn("dynamic_overlap", a["reasons"])
        ref["capture_id"] = "foreign"
        a = mu.evaluate(self.p, d, mu.observation(self.p, *d))
        self.assertIn("mixed_dynamic_sources", a["reasons"])

    def test_restrict_to_declared_alloc_range(self):
        with self.assertRaisesRegex(ValueError, "E_POOL_PLACEMENT"):
            rp.take([(4 * G, 8 * G)], self.low[0], "first")
        with self.assertRaisesRegex(ValueError, "E_POOL_REQUEST"):
            rp.take([(0, G)], dict(self.low[0], alignment=3), "first")

    def test_untagged_or_early_reg_without_room(self):
        loc = rp.place(self.p, self.low, self.high, "middle")
        k = self.high[0]["name"]
        a = self.p["main"] + 256 * M
        loc[k] = (a, a + self.high[0]["size"])
        data = rp.make(self.p, self.held, self.low + self.high, loc, True)
        with self.assertRaisesRegex(ValueError, "E_NO_MAIN"):
            mu.geometry(self.p, data[0])
        del loc[k]
        with self.assertRaisesRegex(ValueError, "E_POOL_BIND"):
            rp.make(self.p, self.held, self.low + self.high, loc, True)

    def test_no_detached_dynamic_or_live_swap(self):
        d1 = self.paired("all_low", False)
        d2 = self.paired("tail", False)
        obs = mu.observation(self.p, *d1)
        self.assertEqual(d1[:2], d2[:2])
        self.assertNotEqual(d1[2]["capture_id"], d2[2]["capture_id"])
        self.assertIn("E_UNBOUND_HANDOFF", mu.evaluate(self.p, d2, obs)["reasons"])
        for dynamic in d2[2]["dynamic"].values():
            dynamic["capture_id"] = d1[2]["capture_id"]
        d1[2]["dynamic"] = d2[2]["dynamic"]
        self.assertIn("E_UNBOUND_METADATA", mu.evaluate(self.p, d1, obs)["reasons"])
        data = self.paired("head", False)
        data[2]["live"].append(dict(start=self.p["main"], size=16 * M, owner="kernel"))
        reference = mu.observation(self.p, *data)
        data[2]["live"].clear()
        self.assertIn("E_UNBOUND_METADATA", mu.evaluate(self.p, data, reference)["reasons"])

    def test_loader_outcomes_partition(self):
        for phases in self.report["random_outcomes"].values():
            for counts in phases.values():
                self.assertEqual(sum(counts.values()), 64)
            self.assertEqual(phases["early_fixed"]["E_NO_MAIN"], len(self.report["rejected"]))
            self.assertTrue(phases["late_resolved"]["E_WINDOW_OUTSIDE_DRAM"])
            self.assertTrue(phases["early_fixed"]["E_WINDOW_INPUT"])
        head = self.report["cases"]["head"]["early_fixed"]["4096"]
        self.assertEqual(head["loader_model"], "blocked")
        self.assertIsNone(head["loader_eligible_bytes"])
