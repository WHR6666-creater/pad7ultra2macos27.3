"""No browser, network, device or generated reports required."""

from pathlib import Path
import os, unittest, tempfile, re, hashlib, base64
from tools import arrival as a


class ArrivalTests(unittest.TestCase):
    def setUp(self):
        self.control = a.r.parse_json(a.r.read_bytes(a.FIX / "synthetic.json"))
        self.normal = {**self.control, "kind": "manual"}

    def test_clean_template(self):
        self.assertEqual(a.blank(), a.r.parse_json((a.FIX / "arrival.json").read_bytes()))
        self.assertEqual(a.read_manual(a.FIX / "arrival.json")["status"], "incomplete")

    def test_excludes_expansion(self):
        for on in (None, "on", "off"):
            self.assertEqual(
                a.evaluate({**self.normal, "expansion": on})["status"], "matching-labels"
            )
            self.assertEqual(
                a.evaluate({**self.normal, "physical_ram_gb": 8, "expansion": on})["status"],
                "different-product",
            )

    def test_all_sku_combinations(self):
        for p in (None, *a.CHOICES["product"]):
            for gb in (None, *a.CHOICES["physical_ram_gb"]):
                for s in (None, *a.CHOICES["storage_gb"]):
                    obj = dict(self.normal, product=p, physical_ram_gb=gb, storage_gb=s)
                    result = a.evaluate(obj)
                    self.assertEqual(
                        result["status"] == "matching-labels", p == a.NAME and (gb, s) in ((12, 512), (16, 1024))
                    )
                    self.assertEqual({k: result[k] for k in a.SAFE}, a.SAFE)

    def test_empty_or_nonmatching(self):
        self.assertEqual(a.evaluate(a.blank())["missing"], [*a.WANTED, "hyperos_build"])
        self.assertEqual(a.evaluate(dict(self.normal, storage_gb=1024))["mismatch"], ["storage_gb"])

    def test_type_confusion(self):
        for k, v in (
            ("product", ["other"]),
            ("physical_ram_gb", 12.0),
            ("adapter", True),
            ("storage_gb", "512"),
            ("expansion", 1),
            ("hyperos_build", True),
            ("kind", {}),
            ("keyboard_cover", "unknown"),
        ):
            with self.assertRaises(ValueError):
                a.evaluate(dict(self.normal, **{k: v}))

    def test_unknown_fields_rejected(self):
        for field in (
            "account",
            "mac",
            "serial",
            "shell",
            "permission_granted",
            "firmware",
            "device_identifier",
        ):
            with self.assertRaises(ValueError):
                a.evaluate({**self.normal, field: "private"})

    def test_version_is_format_only(self):
        for s in ("3.0.4.0.ABCDEFG", "OS4.0.11.0.EXAMPLE"):
            out = a.evaluate(dict(self.normal, hyperos_build=s))
            self.assertEqual(out["status"], "matching-labels")
            self.assertNotIn(s, str(out))
            self.assertFalse(out["device_verified"])
        for s in (
            "26C62",
            "ANDROID",
            "x@y.com",
            "OS2.0.1.0.EXAMPLE\n",
            "OS2.0.1.0.ABC1234",
            "1" * 1024,
        ):
            with self.assertRaises(ValueError):
                a.evaluate(dict(self.normal, hyperos_build=s))

    def test_power_always_unknown(self):
        for name in a.CHOICES["adapter"]:
            for cable in a.CHOICES["cable"]:
                result = a.evaluate(dict(self.normal, adapter=name, cable=cable))
                self.assertIsNone(result["measured_watts"])
                self.assertIsNone(result["charging_protocol"])

    def test_blank_input_no_private_output(self):
        (a.ROOT / "build").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=a.ROOT / "build") as tmp:
            path = Path(tmp) / "arrival.json"
            for raw in (
                b'{"serial":"never_echo"}',
                b'{"a":1,"a":2}',
                b"A" * 4097,
                b"\xff",
                b"[]",
                a.r.encode(self.control).encode("utf8"),
            ):
                path.write_bytes(raw)
                out = a.read_manual(path)
                self.assertEqual(out["status"], "invalid")
                self.assertNotIn("never_echo", str(out))
                self.assertNotIn(str(path), str(out))
            path.write_bytes(a.r.encode(self.normal).encode("utf8"))
            self.assertEqual(a.read_manual(path)["status"], "matching-labels")
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_invalid_local_paths_rejected(self):
        for p in (
            a.FIX / "synthetic.json",
            a.FIX / ".." / "arrival" / "arrival.json",
            a.FIX / "not-here" / "arrival.json",
        ):
            self.assertEqual(a.read_manual(p)["status"], "invalid")

    def test_no_external_content_or_output(self):
        page = a.html().decode()
        self.assertEqual(page.count("<script>"), 1)
        js = page.split("<script>")[1].split("</script>")[0]
        token = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + token + "'", page)
        self.assertIn("connect-src 'none'", page)
        self.assertNotRegex(
            js,
            r"\b(fetch|open|sendBeacon|XMLHttpRequest|WebSocket|localStorage|sessionStorage|indexedDB|navigator|eval|innerHTML)\b",
        )
        self.assertNotRegex(page.lower(), r"(<form\b|href=|src=|https?://|@@)")
        for name in (*a.CHOICES, "hyperos_build"):
            self.assertEqual(page.count('id="' + name + '"'), 1)

    def test_memory_is_conservative(self):
        by_page = a.facts()
        self.assertIn("9.994 GB", a.html().decode("utf8"))
        self.assertIn("9.308 GiB", a.html().decode("utf8"))
        self.assertEqual(by_page["16384"]["decimal_gb"], "9.994420")
        self.assertEqual(by_page["16384"]["binary_gib"], "9.30802917")
        self.assertEqual(by_page["16384"]["static_shortfall_10_gib"], 742998016)
        self.assertEqual(by_page["4096"]["static_shortfall_10_gib"], 742989824)
        for v in by_page.values():
            self.assertEqual(v["bank_bytes"][2], 0)
            self.assertEqual(v["static_shortfall_10_gib"] + (1 << 30), v["static_shortfall_11_gib"])
            self.assertEqual(sum(v["bank_bytes"]), v["total_bytes"])
