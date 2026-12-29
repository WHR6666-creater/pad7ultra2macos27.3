import random, unittest
from unittest.mock import patch
from tools import bank_budget as b


class BudgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src, cls.p, cls.low, cls.high, cls.gaps = b.basis()
        cls.banks = cls.p["banks"]
        cls.r = b.analyze()
        cls.pages = cls.r["page_results"]

    def test_status_never_grants(self):
        self.assertEqual(self.r["status"], "blocked")
        self.assertFalse(self.r["device_verified"])
        self.assertIsNone(self.r["device_acceptance"])
        for k in ("handoff_candidate_bytes", "xnu_owned_bytes", "runtime_free_bytes"):
            self.assertIsNone(self.r[k])
        for page in self.pages.values():
            for row in page["cases"].values():
                self.assertEqual(row["authorized_increment_bytes"], 0)
                self.assertTrue(row["no_bank2"])

    def test_conventions(self):
        v = self.pages["16384"]["cases"]["base"]["after_loader_shape"]
        self.assertEqual((v["bytes"], v["GB"], v["GiB"]), (9994420224, "9.994420", "9.30802917"))
        self.assertEqual(v["deficit_to_10GB_bytes"], 5579776)
        self.assertEqual(v["deficit_to_10GiB_bytes"], 742998016)
        self.assertEqual(
            self.pages["4096"]["cases"]["base"]["after_loader_shape"]["bytes"] - v["bytes"], 8192
        )
        self.assertEqual(b.volume(10**10)["deficit_to_10GiB_bytes"], 737418240)

    def test_false_volume(self):
        for x in (None, False, 1.0, -1, 12 * b.G + 1, "10 GB"):
            with self.assertRaises(ValueError):
                b.volume(x)

    def test_no_real_addresses(self):
        note = b.render(self.r)
        self.assertNotIn("0x", note)
        self.assertIsNone(self.r["android_context"])
        self.assertIn("9.994420 GB", note)
        self.assertEqual(self.r, b.analyze())

    def test_damaged_basis(self):
        old = dict(self.src, bank0_unclassified=[])
        with patch.object(b.rec, "read_bytes", return_value=b.rec.encode(old).encode("utf8")):
            with self.assertRaisesRegex(ValueError, "E_BUDGET_PIN"):
                b.basis()

    def test_four_low_runs(self):
        for data in self.pages.values():
            items = data["bank0_loss_if_missing"]
            self.assertEqual(
                [int(z["portion_bytes"] // 65536) for z in items], [3776, 5000, 10879, 4848]
            )
            q = data["cases"]["base"]
            self.assertEqual(q["required_low_slots"], 4)
            self.assertEqual(sum(z["portion_bytes"] for z in items), q["bank0_after_filter_bytes"])
            self.assertEqual(
                q["slot_sensitivity"]["1"]["retained_bytes"], items[2]["portion_bytes"]
            )
            for i, z in enumerate(items):
                got = b.study(
                    self.low[:i] + self.low[i + 1 :],
                    self.high,
                    16384 if data is self.pages["16384"] else 4096,
                    self.banks,
                )
                self.assertEqual(got["after_loader_shape"], z["remaining_before_overhead"])

    def test_extreme_scenario_no_box_trick(self):
        for page, data in self.pages.items():
            cases = data["cases"]
            self.assertGreater(data["full_low_negative"]["deficit_to_11GiB_bytes"], 192 * b.M)
            x = cases["heap_and_gaps"]
            self.assertEqual(x["required_low_slots"], 13)
            self.assertGreater(x["after_loader_shape"]["deficit_to_10GiB_bytes"], 25 * b.M)
            self.assertEqual(
                x["after_loader_shape"]["bytes"] - cases["low_gaps"]["after_loader_shape"]["bytes"],
                128 * b.M,
            )
            self.assertEqual(
                x["arithmetic"]["bytes"],
                self.src["counterfactuals"][page]["gap_and_heap_only"]["bytes"],
            )

    def test_monotone_slots(self):
        for data in self.pages.values():
            for x in data["cases"].values():
                v = [p["lost_to_slots_bytes"] for p in x["slot_sensitivity"].values()]
                self.assertEqual(v, sorted(v, reverse=True))
                self.assertEqual(v[-1], 0)
                self.assertEqual(
                    x["arithmetic"]["bytes"] - x["additional_low_filter_bytes"],
                    x["after_loader_shape"]["bytes"],
                )

    def test_disallowed_high(self):
        for bad in (
            self.low + [self.banks[2]],
            self.low + self.low,
            self.low + [(0, 0)],
            [(False, 1)],
            [(0, 4 * b.G)],
        ):
            with self.assertRaises(ValueError):
                b.study(bad, self.high, 4096, self.banks)
        with self.assertRaises(ValueError):
            b.study(self.low, self.high, 65536, self.banks)

    def test_missing_and_fragmented_main(self):
        a, z = self.high[0]
        for bad in (
            [],
            [(a, a + b.M), (a + 3 * b.M, z)],
            [(a + 1, z)],
            self.high + [self.banks[2]],
        ):
            with self.assertRaises(ValueError):
                b.study(self.low, bad, 4096, self.banks)

    def test_minimum_and_alignment(self):
        cases = [(0, b.M, 1), (1, b.M, 0), (1, b.M + 65535, 0), (1, b.M + 65536, 1)]
        for a, z, n in cases:
            y = b.study([(a, z)], self.high, 16384, self.banks)
            self.assertEqual(y["bank0_after_filter_bytes"], n * b.M)

    def test_fragment_oracle(self):
        rng = random.Random(0x80B)
        for i in range(80):
            low = []
            cells = []
            for block in range(19):
                origin = block * 8 * b.M
                a = origin + rng.randint(1, b.M)
                z = a + rng.randint(2337, 6 * b.M)
                # Enumerate complete 64 KiB cells at aligned addresses, without using range helpers.
                whole = sum(
                    1 for p in range(origin, origin + 8 * b.M, 65536) if a <= p and p + 65536 <= z
                )
                if whole >= 16:
                    cells.append(whole * 65536)
                low.append((a, z))
            rng.shuffle(low)
            record = b.study(low, self.high, b.m.PAGES[i % 2], self.banks)
            for slots, stats in record["slot_sensitivity"].items():
                self.assertEqual(
                    stats["retained_bytes"], sum(sorted(cells, reverse=True)[: int(slots)])
                )
