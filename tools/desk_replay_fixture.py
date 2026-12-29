"""Deterministic, invented offline timelines. No values are hardware defaults."""
import argparse
import json

if __package__:
    from .desk_replay import CONTRACT, FIX, ROOT
else:
    from desk_replay import CONTRACT, FIX, ROOT


def packet(*pieces):
    return (b"\x57\x00\x39" + b"".join(pieces)).ljust(68, b"\0").hex()


LINK = b"\x22\x31\x38\x80\xa2\x04\x00\x00\x00\x03" + bytes(6)
KEY = b"\x05\x00\x00\x45" + bytes(5)
UP = b"\x05" + bytes(8)


def tick(n, rate):
    return (n * 1_000_000_000 + rate // 2) // rate


def build_epoch(number, action, angle, width, height, rate, app, start):
    cap = "sim-801"
    rotated = (angle == 90 or angle == 270)
    period = 1_000_000
    queued = 60 if number == 4 else rate
    presents, scans, touch, receipts = [], [], [], []
    for i in range(queued + 1):
        at = start + 2 * period + tick(i, queued)
        job = [i+1, at+period, at+3*period] if number != 1 else [None, None, None]
        presents.append([i+1, at, *job])
    for i in range(rate + 1):
        index = i // 2 + 1 if number == 4 else i+1
        if number == 2 and index == 42:
            index = 41
        if number == 5 and i == 60:
            continue
        scans.append([i+1, start + 8*period + tick(i, rate), index])
        if number == 5 and i == 80:
            scans.append(scans[-1][:])
    te = [[i+1, start+4*period+tick(i, 120)] for i in range(121)]
    for i in range(121):
        if number == 4 and i == 2:
            continue
        contacts = []
        if i in (1, 2, 3):
            contacts.append([0, int(i > 1), 220])
        if i in (3, 4, 120):
            contacts.append([50, 75, 240])
        touch.append([i+1, start + tick(i, 120), contacts])
        if number == 4 and i == 8:
            touch.append(touch[-1][:])
    cover = [[1, start + 10*period, "rx_open", packet(KEY) if number == 4 else packet(LINK, KEY)],
             [2, start + 12*period, "rx_open", packet(KEY)],
             [3, start + 15*period, "disconnect", None],
             [4, start + 18*period, "rx_open", packet(KEY)],
             [5, start + 20*period, "rx_open", packet(LINK, KEY)],
             [6, start + 26*period, "rx_open", packet(UP)],
             [7, start + 350*period, "rx_open", packet(KEY)]]
    def ack(source, seq, at, kind, phase, cid, point, explicit=None):
        delivered = at+period
        present = explicit or next(p[0] for p in presents if p[1] >= delivered)
        receipts.append(dict(capture_id=cap, epoch=number, source=source, seq=seq, slot=0, kind=kind,
                             phase=phase, contact_id=cid, point=point, received_ns=delivered,
                             present_id=present))
    # The four independent corner references describe clockwise rotation.
    corner = {0:[0,0], 90:[width-1,0], 180:[width-1,height-1], 270:[0,height-1]}[angle]
    if number == 3:
        corner[0] -= 1
    ack("touch", 2, start+tick(1,120), "touch", "down", 1, corner)
    if number != 4:
        ack("cover", 1, cover[0][1], "key", "down", None, None)
    ack("cover", 5, cover[4][1], "key", "down", None, None, 42 if number == 2 else None)
    ack("cover", 6, cover[5][1], "key", "up", None, None)
    assert (width < height) == rotated
    return dict(capture_id=cap, epoch=number, transition=action, mode_hz=rate,
                suspension_ns=[start-50*period, start-5*period] if action=="resume" else None,
                begin_ns=start, end_ns=start+1_010_000_000, rotation=angle, touch_rotation=angle,
                desktop_px=[width, height], application=app, scan_source="dpu_scanout",
                compositor="software" if number == 1 else "g925",
                presents=presents, scans=scans, te=te, touch=touch, cover=cover, receipts=receipts)


def samples():
    handoff = json.loads((ROOT/"fixtures/input/gop-handoff.json").read_bytes())
    for block in handoff.values():
        block.update(capture_id="sim-801", firmware="synthetic-desk")
    epochs = [build_epoch(n, *spec, 20_000_000+(n-1)*1_100_000_000) for n, spec in enumerate([
        ("start", 0, 1600, 1068, 60, "word"),
        ("mode_switch", 0, 3200, 2136, 120, "pdf"),
        ("rotate", 90, 1068, 1600, 120, "chatgpt"),
        ("resume", 270, 2136, 3200, 120, "codex_desktop"),
        ("rotate", 180, 3200, 2136, 120, "desktop"),
    ], 1)]
    cap = dict(capture_id="sim-801", at_utc=None, log_sha256=None, firmware_sha256=None,
               handoff=handoff, panel_build_id=0x80, sensor="GT7997F",
               input_format="residual-u16-51x76-v1", cover_format="wn8030-rx68-subset-v1",
               tuning=dict(threshold=100, min_area=1, max_area=36, max_jump_px=180),
               boot=dict(gop_visible_ns=1_000_000,exit_boot_services_ns=5_000_000,
                         windowserver_ready_ns=10_000_000), epochs=epochs)
    return {"blank": {**CONTRACT, "kind": "template", "capture": None},
            "synthetic": {**CONTRACT, "kind": "synthetic", "capture": cap}}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    for label, data in samples().items():
        path = FIX / (label + ".json")
        if args.write:
            text = json.dumps(data, indent=2)
            for seg in (data["capture"] or {}).get("epochs", []):
                for key in ("presents", "scans", "te", "touch", "cover"):
                    rows = seg[key]
                    old = json.dumps(rows, indent=2).replace("\n", "\n        ")
                    new = "[\n" + ",\n".join("          "+json.dumps(r) for r in rows) + "\n        ]"
                    text = text.replace(old, new)
            path.write_text(text + "\n", encoding="utf8", newline="\n")
        if data != json.loads(path.read_bytes()):
            raise SystemExit("fixture discrepancy: " + label)
        print(label, "fixture reproduced")


if __name__ == "__main__":
    main()
