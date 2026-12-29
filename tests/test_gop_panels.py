import json
from pathlib import Path
import unittest

from tools.gop_panels import evaluate_capture, selection, panel


class PanelTests(unittest.TestCase):
    def test_selection(self):
        string = """
        lcd_detect_type = <2>;
        build_id = <0x40 0xC0>;
        build_id_name = "dsi_panel_o80_42_02_0a_p2_dualdsi_dsc_cmd", // p10
                        "dsi_panel_o80_42_02_0a_p3_dualdsi_dsc_cmd";
        """
        self.assertEqual(selection(string), {"0x40": "p2", "0xC0": "p3"})
        for old, new in [("0x40", "0xc0"), ("<2>", "<1>"), ("p2", "p4"), ("0x40 ", "")]:
            with self.assertRaises(ValueError):
                selection(string.replace(old, new))

    def test_source_shapes(self):
        result = json.loads((Path(__file__).resolve().parents[1] /
                             "fixtures/input/panel-timings.json").read_text(encoding="utf-8"))
        for key, revision in [(0x11, "p1"), (0x41, "p2"), (0xC0, "p3")]:
            self.assertEqual(evaluate_capture(result, key, 120, 120), revision)
            self.assertEqual(evaluate_capture(result, key, 90, 90), revision)
            self.assertEqual(evaluate_capture(result, key, 60, 120 if revision == "p3" else 60), revision)
        self.assertIsNone(result["measured_refresh_hz"])
        for args in ((0xC0, 60, 60), (0x50, 60, 120), (0xC0, None, 120), (0xC0, 120, None),
                     (0xFF, 60, 120), (0x10, 30, 30), (True, 120, 120)):
            with self.assertRaises(ValueError):
                evaluate_capture(result, *args)

    def test_panel_geometry_and_multiple_profiles(self):
        fields = {"width": 1600, "height": 2136, "port-mask": 3, "lane-number": 4,
                  "lane-rate": 990000000, "dsc-pic-height": 2136, "dsc-pic-width": 1600,
                  "dsc-slice-height": 24, "dsc-slice-width": 800, "dsc-bpc": 10,
                  "dsc-bpp": 8, "brightness-max-level": 16383}
        text = 'dsi-panel-type = "dsi_cmd_mode";\ndsi-panel-dsc-compression-mode = "dsc";\n'
        text += "".join(f"dsi-panel-{key} = <{v}>;\n" for key, v in fields.items())
        for i, rate in enumerate((120, 90, 60)):
            text += f"normal_{rate}hz_index_{i} {{\n"
            text += "".join(f"dsi-panel-{key} = <{v}>;\n" for key, v in
                            {"frame-rate": rate, "te-rate": rate, "base-rate": 120,
                             "v-front-porch": 64, "vrr-type": 2}.items())
            text += "};\n"
        self.assertEqual(panel(text)["timings"]["90"]["te-rate"], 90)
        for old, new in [("800", "799"), ("<1600>", "<3200>"), ("<60>", "<90>"),
                         ("<24>", "<0>"), ("dsi_cmd_mode", "dsi_video_mode")]:
            with self.assertRaises(ValueError):
                panel(text.replace(old, new))


if __name__ == "__main__":
    unittest.main()
