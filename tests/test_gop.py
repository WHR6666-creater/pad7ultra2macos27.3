import json
from pathlib import Path
import unittest

from tools.gop import MAX32, MAX64, inspect, validate


class GopTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / "fixtures/input/gop-synthetic.json"
        self.obj = json.loads(path.read_text(encoding="utf-8"))
        self.mode = self.obj["mode"]

    def test_stride_and_exclusion(self):
        result = inspect(self.obj)
        self.assertEqual(result["layout"]["pitch_bytes"], 3264 * 4)
        self.assertEqual(result["layout"]["required_bytes"], 27887616)
        self.assertEqual(result["exclude"][0]["end"], self.mode["base"] + self.mode["size"])
        self.assertIsNone(result["refresh_hz"])
        self.assertFalse(result["map_authorized"])
        self.assertFalse(result["device_verified"])

    def test_exact_or_short(self):
        size = self.mode["pixels_per_line"] * self.mode["height"] * 4
        validate({**self.mode, "size": size})
        with self.assertRaisesRegex(ValueError, "buffer_too_small"):
            validate({**self.mode, "size": size - 1})

    def test_pixel_order_and_rotations(self):
        for fmt, name in [(0, "RGBX8"), (1, "BGRX8")]:
            for rot in (0, 90, 180, 270):
                self.mode.update(format=fmt, rotation=rot)
                result = inspect(self.obj)
                self.assertEqual(result["logical_format"], name)
                self.assertEqual(result["layout"]["logical_width"], 2136 if rot % 180 else 3200)

    def test_rejected_modes(self):
        for key, value in [("width", True), ("height", 0), ("base", -1), ("base", 0),
                           ("base", 7), ("format", 2), ("format", 3), ("rotation", 45),
                           ("pixels_per_line", 3199), ("width", MAX32 + 1),
                           ("size", MAX64 + 1), ("rotation", 90.0), ("format", "BGR")]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate({**self.mode, key: value})
        with self.assertRaises(ValueError):
            validate({**self.mode, "pitch_bytes": 3200})
        with self.assertRaises(ValueError):
            validate({})

    def test_u64_wrap(self):
        for change in ({"base": MAX64 - 3}, {"height": MAX32, "pixels_per_line": MAX32}):
            with self.assertRaisesRegex(ValueError, "overflow"):
                validate({**self.mode, **change})

    def test_board_and_geometry(self):
        with self.assertRaises(ValueError):
            inspect({**self.obj, "board": "O81A"})
        with self.assertRaises(ValueError):
            inspect({**self.obj, "kind": "device-verified"})
        self.mode["width"] = 1920
        validate(self.mode)
        with self.assertRaisesRegex(ValueError, "panel_geometry"):
            inspect(self.obj)


if __name__ == "__main__":
    unittest.main()
