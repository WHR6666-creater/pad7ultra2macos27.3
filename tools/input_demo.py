"""Build in-memory synthetic captures for both source profiles and export their audit only."""
import base64
import json
from pathlib import Path
import struct

if __package__:
    from .input_raw import CELLS, COLS, LINUX, WOA, MATRIX, replay_raw
else:
    from input_raw import CELLS, COLS, LINUX, WOA, MATRIX, replay_raw


def pack_frame(source, sequence, matrix, lead=170):
    if source == LINUX:
        field = bytearray(9100)
        MATRIX.pack_into(field, 186, *matrix)
        return bytes(field)
    if source != WOA or lead < 4 or lead % 2:
        raise ValueError("demo_format")
    total = 16 + lead + 12 + MATRIX.size + 4
    data = bytearray(total)
    data[0:2] = bytes((128, sequence % 256))
    data[10] = 2
    struct.pack_into("<H", data, 3, total)
    struct.pack_into("<H", data, 14, sum(data[:14]))
    struct.pack_into("<HH", data, 16, lead, 1)
    struct.pack_into("<HH", data, 16 + lead, 12 + MATRIX.size, 10)
    MATRIX.pack_into(data, 16 + lead + 12, *matrix)
    struct.pack_into("<I", data, total - 4, sum(struct.unpack(f"<{total//2 - 2}H", data[:-4])))
    return bytes(data)


def resting():
    return [9800 + (13 * i % 29) for i in range(CELLS)]


def demo(source):
    baseline = resting()
    frames = []
    for j in range(7):
        matrix = baseline[:]
        if j > 2:
            for i in range(CELLS):
                row, col = divmod(i, COLS)
                matrix[i] += (220 if row == 11 else 0) + (-160 if col == 20 else 0)
        if j in (4, 5):
            for c in (6, 7):
                matrix[COLS * 2 + c] -= 490
        if j == 5:
            for c in (29, 30):
                matrix[COLS * 45 + c] -= 370
        payload = pack_frame(source, 253 + j, matrix)
        frames.append({"sequence": j + 1, "data_b64": base64.b64encode(payload).decode("ascii")})
    return {"kind": "synthetic", "board": "O80", "device": "jinghu", "sensor": "GT7997F",
            "axes": "x-col-y-reversed-row", "grid": [51, 76], "format": source,
            "tuning": {"rotation": 0, "threshold": 160, "min_area": 2,
                       "max_area": 50, "max_jump_px": 200},
            "quiet": frames[:3], "frames": frames[3:]}


if __name__ == "__main__":
    out = Path(__file__).resolve().parents[1] / "reports/input"
    out.mkdir(parents=True, exist_ok=True)
    results = [replay_raw(demo(source)) for source in (LINUX, WOA)]
    if results[0]["batches"] != results[1]["batches"]:
        raise SystemExit("capture profile mismatch")
    (out / "raw-replay.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n",
                                         encoding="utf-8")
    print("Matched two synthetic input profiles")
