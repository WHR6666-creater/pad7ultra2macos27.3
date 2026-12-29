"""Audit selected MiCode O80 panel fields from a pinned text snapshot. Not a DTS compiler."""
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
REPO = "MiCode/Xiaomi_Kernel_OpenSource"
PIN = "0b426219a9a24b56c1593ebc84edb8a3f3b897b0"
NODE = r"dsi_panel_o80_42_02_0a_(p[123])_dualdsi_dsc_cmd"


def clean(text):
    return re.sub(r"//[^\n]*|/\*.*?\*/", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)


def property_value(text, name):
    hits = re.findall(r"(?m)^\s*" + re.escape(name) + r"\s*=\s*([^;]+);", text)
    if len(hits) != 1:
        raise ValueError("property_count:" + name)
    return hits[0].strip()


def numeric(text, name):
    hit = re.fullmatch(r"(?:/bits/\s*8\s*)?<\s*(0x[0-9a-fA-F]+|[0-9]+)\s*>",
                       property_value(text, name))
    if hit is None:
        raise ValueError("scalar:" + name)
    return int(hit[1], 0)


def selection(overlay):
    text = clean(overlay)
    if numeric(text, "lcd_detect_type") != 2:
        raise ValueError("selection_not_by_build_id")
    ids = property_value(text, "build_id")
    if not re.fullmatch(r"<\s*(?:0x[0-9a-fA-F]{1,2}\s+)*0x[0-9a-fA-F]{1,2}\s*>", ids):
        raise ValueError("build_id")
    keys = [f"0x{int(value, 16):02X}" for value in ids[1:-1].split()]
    labels = [re.fullmatch('"' + NODE + '"', s.strip())
              for s in property_value(text, "build_id_name").split(",")]
    if len(keys) != len(labels) or len(set(keys)) != len(keys) or not all(labels):
        raise ValueError("ambiguous_selection")
    return {key: label[1] for key, label in zip(keys, labels)}


def panel(text):
    text = clean(text)
    if property_value(text, "dsi-panel-type") != '"dsi_cmd_mode"':
        raise ValueError("panel_type")
    if property_value(text, "dsi-panel-dsc-compression-mode") != '"dsc"':
        raise ValueError("dsc_mode")
    attributes = ("width", "height", "port-mask", "lane-number", "lane-rate",
                  "dsc-pic-height", "dsc-pic-width", "dsc-slice-height", "dsc-slice-width",
                  "dsc-bpc", "dsc-bpp", "brightness-max-level")
    fields = {attr: numeric(text, "dsi-panel-" + attr) for attr in attributes}
    if (fields["port-mask"] != 3 or fields["width"] * 2 != 3200 or fields["height"] != 2136 or
            fields["dsc-pic-width"] != fields["width"] or fields["dsc-pic-height"] != fields["height"]):
        raise ValueError("geometry")
    for dim in ("width", "height"):
        step = fields["dsc-slice-" + dim]
        if not step or fields[dim] % step:
            raise ValueError("slice_geometry")
    extra = "dsi-panel-actual-brightness-max-level"
    fields["actual-brightness-max-level"] = numeric(text, extra) if extra in text else None
    modes = {}
    for node in re.finditer(r"((?:default|normal_[0-9]+hz)_index_[0-9]+)\s*\{([^{}]*)\}", text):
        timing = {attr: numeric(node[2], "dsi-panel-" + attr)
                  for attr in ("frame-rate", "te-rate", "base-rate", "v-front-porch", "vrr-type")}
        key = str(timing["frame-rate"])
        if key in modes:
            raise ValueError("duplicate_mode")
        modes[key] = {**timing, "node": node[1], "line": text.count("\n", 0, node.start()) + 1}
    if set(modes) != {"120", "90", "60"}:
        raise ValueError("timings")
    return {"panel": fields, "timings": modes}


def evaluate_capture(data, build_id, observed_hz, te_hz):
    """Compare an externally measured refresh AND TE. Never infer refresh from TE."""
    if type(build_id) is not int or not 0 <= build_id <= 255:
        raise ValueError("panel_id")
    variant = data["selection"].get(f"0x{build_id:02X}")
    if variant is None or variant not in data["variants"]:
        raise ValueError("unknown_panel")
    if type(observed_hz) is not int or type(te_hz) is not int:
        raise ValueError("independent_frame_rate_and_te_required")
    mode = data["variants"][variant]["timings"].get(str(observed_hz))
    if not mode or mode["te-rate"] != te_hz:
        raise ValueError("panel_timing_conflict")
    return variant


def extract():
    base = ROOT / "refs" / REPO / PIN / "xring-dts/O1"
    overlay = base / "overlay/product/pad/pad_o80/o80_pad_display_overlay.dtsi"
    raw = overlay.read_bytes()
    units = selection(raw.decode("utf-8"))
    if set(units.values()) != {"p1", "p2", "p3"}:
        raise ValueError("panel_set")
    by_revision = {}
    for revision in sorted(set(units.values())):
        name = f"dsi_panel_o80_42_02_0a_{revision}_dualdsi_dsc_cmd"
        path = base / "panel" / (name + ".dtsi")
        blob = path.read_bytes()
        text = blob.decode("utf-8")
        overlay_text = clean(raw.decode("utf-8"))
        if (f"{name}: {name}" not in text or
                not re.search("&" + name + r'\s*\{\s*status\s*=\s*"okay";', overlay_text)):
            raise ValueError("panel_overlay_mismatch")
        by_revision[revision] = {"file": str(path.relative_to(base).as_posix()),
                                 "sha256": hashlib.sha256(blob).hexdigest(), **panel(text)}
    return {"board": "O80", "repo": REPO, "commit": PIN, "root": "xring-dts/O1",
            "selector": overlay.relative_to(base).as_posix(),
            "selector_sha256": hashlib.sha256(raw).hexdigest(),
            "selection": units, "variants": by_revision, "status": "static-source",
            "selected_on_device": None, "measured_refresh_hz": None, "device_verified": False}


if __name__ == "__main__":
    output = ROOT / "reports/input/panels.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        result = extract()
    except (OSError, ValueError) as exc:
        result = {"status": "blocked", "reason": type(exc).__name__}
    output.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(result["status"])
    raise SystemExit(2 if result["status"] == "blocked" else 0)
