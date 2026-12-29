import base64, hashlib, unittest
from unittest.mock import patch
from tools import memory_lab as lab


class Lab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = lab.data()

    def test_baselines(self):
        self.assertEqual(self.payload["parts"], [247463936, 327680000, 712966144, 317718528])
        self.assertEqual(self.payload["pages"]["16384"]["rows"][-1], [9994420224, 15])
        self.assertEqual(self.payload["pages"]["4096"]["rows"][-1], [9994428416, 15])

    def test_128_combinations(self):
        for page, stats in self.payload["pages"].items():
            self.assertEqual(len(stats["rows"]), 64)
            sizes = self.payload["parts"]
            for i, (n, kept) in enumerate(stats["rows"]):
                wanted = i // 4
                slots = i % 4 + 1
                self.assertEqual(kept & wanted, kept)
                self.assertEqual(kept.bit_count(), min(wanted.bit_count(), slots))
                options = sorted([x for j, x in enumerate(sizes) if 1 << j & wanted], reverse=True)
                self.assertEqual(n - stats["primary"], sum(options[:slots]))
                self.assertEqual(
                    sum(x for j, x in enumerate(sizes) if 1 << j & kept), sum(options[:slots])
                )
                self.assertTrue(stats["primary"] <= n <= stats["upper"] < 10 * lab.b.G)
                self.assertEqual(n % int(page), 0)

    def test_rounding(self):
        a, b = self.payload["pages"]["4096"], self.payload["pages"]["16384"]
        for record, other in zip(a["rows"], b["rows"], strict=True):
            self.assertEqual(record[1], other[1])
            self.assertEqual(record[0] - other[0], 8192)

    def test_known_loss(self):
        page = self.payload["pages"]["16384"]
        self.assertEqual(page["rows"][15 * 4][1], 4)
        self.assertEqual(page["rows"][11 * 4 + 3][0], page["upper"] - 712966144)
        self.assertEqual(page["rows"][0][0], page["primary"])

    def test_self_contained(self):
        raw = lab.html()
        self.assertEqual(lab.html(), raw)
        text = raw.decode("utf8")
        self.assertIn("静态算例", text)
        self.assertIn("Bank2 在此始终计 0 B", text)
        self.assertNotRegex(text, r"(<form\b|src=|href=|https?://|@@)")
        js = text.split("<script>")[1].split("</script>")[0]
        self.assertNotRegex(
            js,
            r"\b(fetch|open|XMLHttpRequest|WebSocket|localStorage|sessionStorage|indexedDB|navigator|sendBeacon|eval|innerHTML)\b",
        )
        token = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + token + "'", text)
        self.assertIn("connect-src 'none'", text)

    def test_ranking_inconsistent(self):
        with patch.object(lab.b.tables, "outside", return_value=[]):
            with self.assertRaises(ValueError):
                lab.data()

    def test_unknown(self):
        self.assertEqual(lab.SAFE["bank2_counted_bytes"], 0)
        self.assertEqual(lab.SAFE["authorized_increment_bytes"], 0)
        self.assertFalse(lab.SAFE["device_verified"])
        for key in ("handoff_candidate_bytes", "xnu_owned_bytes", "runtime_free_bytes"):
            self.assertIsNone(lab.SAFE[key])
