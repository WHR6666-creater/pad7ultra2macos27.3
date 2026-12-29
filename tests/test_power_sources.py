import copy
import unittest
from tools import o80_power as p
from tools import refresh_20261229 as r


class ThermalEvidence(unittest.TestCase):
    def test_comments_ignored_and_scope(self):
        s = p.strip_comments(
            'zone {\n/* power = <60000>; */\n power = <100>;\n nested { // }\n key = "a{b";\n };\n};\n'
        )
        self.assertEqual(p.value(p.node(s, "zone"), "power"), 100)
        self.assertEqual(p.prop(p.node(s, "nested"), "key"), '"a{b"')

    def test_duplicate_unclosed_or_bad_cell(self):
        for text in ["x=<0x100000000>;", "x=<-5>;", "x=<1 2>;", "x=<3>;\nx=<5>;", "x=<1>"]:
            with self.assertRaises(ValueError):
                p.value(text, "x")
        with self.assertRaises(ValueError):
            p.node("shell {\n map { };", "shell")
        with self.assertRaises(ValueError):
            p.node("shell {};\nshell {};", "shell")

    def test_properties_are_scoped_to_direct_node(self):
        data = "node {\n sub {\n max_power = <40>;\n };\n };"
        with self.assertRaises(ValueError):
            p.value(p.node(data, "node"), "max_power")
        self.assertEqual(p.value(p.node(data, "sub"), "max_power"), 40)
        p.active_if_present('child {\n status = "disabled";\n };')
        with self.assertRaisesRegex(ValueError, "inactive_node"):
            p.active_if_present('status = "disabled";')

    def test_disallow_an_uninspected_thermal_override(self):
        with self.assertRaisesRegex(ValueError, "power_override"):
            p.thermal('#include "O1_thermal.dtsi"', "", "sustainable-power = <999>;")

    def test_disallow_wrong_include_order(self):
        top = '#include "o80_pad_charger_overlay.dtsi"\n#include "o80_pad_charger_mca_overlay.dtsi"'
        with self.assertRaisesRegex(ValueError, "include_order"):
            p.charge(top, "", "")

    def test_budget_single_cell_basis(self):
        x = p.budgets(12000, 3870)
        self.assertEqual(x["nominal_wh"], 46.44)
        self.assertEqual(x["full_nominal_mean_w"]["8"], 5.805)
        self.assertEqual(x["with_10pct_reserve_mean_w"]["8"], 5.2245)
        self.assertIsNone(x["actual_runtime_h"])
        with self.assertRaises(ValueError):
            p.budgets(12000, 7740)
        with self.assertRaises(ValueError):
            p.budgets(True, 3870)


class SupplementalPins(unittest.TestCase):
    def test_scope(self):
        pairs = r.expected()
        self.assertEqual(
            set(r.TIPS), {r.MI, r.WIN, r.COMMON, r.MAIN, r.ONE, r.DARWIN, r.VIOLIN, r.MU, r.LINUX}
        )
        self.assertEqual(len(set(pairs)), len(pairs))
        self.assertEqual([x[1] for x in pairs if x[0] == r.ONE], [t[1] for t in r.TAGS.values()])
        self.assertEqual(r.TIPS[r.ONE]["sha"], r.TAGS["v1.0.1"][1])
        self.assertNotIn(r.YH, r.TIPS)

    def test_micode_uses_selected_only(self):
        self.assertTrue(
            all(
                path.startswith("xring-dts/O1/soc/") and path.endswith((".dts", ".dtsi"))
                for path in r.MI_BLOBS
            )
        )
        self.assertTrue(all(r.SHA.fullmatch(s) for s in r.MI_BLOBS.values()))

    def test_reject_crossed_tag_and_file_tampering(self):
        tag, obj = next(iter(r.TAGS.items()))
        base = dict(
            slug=r.ONE,
            url="https://github.com/" + r.ONE,
            expected_ref=tag,
            resolved_sha=obj[1],
            annotated_tag_sha=obj[0],
            availability="selected-source",
            errors={},
            local_modifications=False,
            source_obtained=True,
            remote_resolved=True,
            files=dict.fromkeys(r.FILES[r.ONE], "0" * 64),
            blob_ids=dict.fromkeys(r.FILES[r.ONE], "1" * 40),
        )
        r.validate_row(base, r.ONE, obj[1], base["blob_ids"])
        for name, v in (
            ("resolved_sha", obj[0]),
            ("annotated_tag_sha", obj[1]),
            ("files", {}),
            ("blob_ids", {}),
            ("errors", {"LICENSE": "error"}),
            ("source_obtained", False),
            ("remote_resolved", False),
            ("local_modifications", True),
            ("expected_ref", "v0.17.0"),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                r.validate_row({**base, name: v}, r.ONE, obj[1], base["blob_ids"])
        corrupt = copy.deepcopy(base)
        corrupt["blob_ids"]["LICENSE"] = "a" * 40
        with self.assertRaises(ValueError):
            r.validate_row(corrupt, r.ONE, obj[1], base["blob_ids"])
