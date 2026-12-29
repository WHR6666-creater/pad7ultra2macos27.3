"""Read-only GOP layout checks. No MMIO or frame-buffer mapping."""
import argparse
import json
from pathlib import Path

MAX64 = 2**64 - 1
MAX32 = 2**32 - 1
FORMAT = {0: "RGBX8", 1: "BGRX8"}
ROTATIONS = (0, 90, 180, 270)


def number(value, limit):
    if type(value) is not int or not 0 <= value <= limit:
        raise ValueError("invalid_uint")
    return value


def validate(mode):
    numbers = {"base", "size", "width", "height", "pixels_per_line", "format", "rotation"}
    if not isinstance(mode, dict) or set(mode) != numbers:
        raise ValueError("mode_fields")
    for key in numbers:
        number(mode[key], MAX64 if key in {"base", "size"} else MAX32)
    base, size = mode["base"], mode["size"]
    w, h, stride = mode["width"], mode["height"], mode["pixels_per_line"]
    if not w or not h or not base or base % 4:
        raise ValueError("geometry")
    if mode["format"] not in FORMAT:
        raise ValueError("unsupported_format")
    if mode["rotation"] not in ROTATIONS:
        raise ValueError("rotation")
    if stride < w:
        raise ValueError("pitch")
    pitch = stride * 4
    if h * pitch > MAX64 or base + size > MAX64:
        raise ValueError("overflow")
    if h * pitch > size:
        raise ValueError("buffer_too_small")
    lw, lh = (h, w) if mode["rotation"] % 180 else (w, h)
    return {"logical_width": lw, "logical_height": lh,
            "pitch_bytes": pitch, "required_bytes": pitch * h,
            "end_exclusive": base + size}


def inspect(snapshot):
    if not isinstance(snapshot, dict) or snapshot.get("board") != "O80":
        raise ValueError("board")
    kind = snapshot.get("kind")
    if kind not in ("synthetic", "capture"):
        raise ValueError("kind")
    mode = snapshot.get("mode")
    layout = validate(mode)
    if sorted((mode["width"], mode["height"])) != [2136, 3200]:
        raise ValueError("unexpected_panel_geometry")
    # The whole advertised aperture, including padding, must be excluded by the RAM audit.
    return {"board": "O80", "kind": kind, "status": "evaluated", "layout": layout,
            "logical_format": FORMAT[mode["format"]], "rotation": mode["rotation"],
            "exclude": [{"start": mode["base"], "end": layout["end_exclusive"],
                         "reason": "framebuffer", "source": "GOP.FrameBufferBase+Size"}],
            "map_authorized": False, "refresh_hz": None, "device_verified": False}


def unique(items):
    result = {}
    for key, val in items:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = val
    return result


def checked_cli(inspector):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.out and args.out.resolve() == args.input.resolve():
        parser.error("input and output must differ")
    try:
        obj = json.loads(args.input.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
        result = inspector(obj)
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
        result = {"status": "blocked", "reason": "input_error"}
    except ValueError as exc:
        result = {"status": "blocked", "reason": str(exc)}
    body = json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(body, encoding="utf-8")
    else:
        print(body, end="")
    return int(result["status"] == "blocked") * 2


if __name__ == "__main__":
    raise SystemExit(checked_cli(inspect))
