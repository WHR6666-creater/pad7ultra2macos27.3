"""Read explicitly tagged Goodix captures offline. Never searches for a frame by probing offsets."""
import base64
import binascii
import struct

if __package__:
    from .input_replay import ROWS, COLS, checked_cli, replay, number, MAX64
else:
    from input_replay import ROWS, COLS, checked_cli, replay, number, MAX64

LINUX = "linux-thp-field-le-v1"
WOA = "woa-full-tlv-le-v1"
CELLS = ROWS * COLS
MATRIX = struct.Struct(f"<{CELLS}h")


def header_ok(data):
    return data[0] & 128 and struct.unpack_from("<H", data, 3)[0] == len(data) and (
        1 <= data[10] <= 16 and sum(data[:14]) == struct.unpack_from("<H", data, 14)[0])


def decode_raw(data, source):
    if not isinstance(data, bytes):
        raise ValueError("raw_type")
    if source == LINUX:
        if len(data) != 9100 or header_ok(data):
            raise ValueError("linux_field")
        off, sequence = 186, None
    elif source == WOA:
        if not 16 + 12 + MATRIX.size + 4 <= len(data) <= 9600 or len(data) % 2:
            raise ValueError("full_length")
        if not header_ok(data):
            raise ValueError("header")
        expected, = struct.unpack_from("<I", data, len(data) - 4)
        if sum(struct.unpack(f"<{len(data)//2 - 2}H", data[:-4])) != expected:
            raise ValueError("word_sum")
        limit, pos, off, sequence = len(data) - 4, 16, None, data[1]
        for _ in range(data[10]):
            if pos + 4 > limit:
                raise ValueError("tlv_header")
            span, tag = struct.unpack_from("<HH", data, pos)
            if span < 4 or pos + span > limit:
                raise ValueError("tlv_length")
            if tag == 10:
                if off is not None or span != 12 + MATRIX.size:
                    raise ValueError("mutual_shape")
                off = pos + 12
            pos += span
        if pos != limit or off is None:
            raise ValueError("tlv_layout")
    else:
        raise ValueError("source")
    matrix = MATRIX.unpack_from(data, off)
    lo, hi = min(matrix), max(matrix)
    if lo < 3000 or hi > 25000 or lo == hi or not 4000 <= sum(matrix) // CELLS <= 24000:
        raise ValueError("sample_range")
    return sequence, off, matrix


def baseline_of(quiet_frames):
    n = len(quiet_frames)
    if not 3 <= n <= 31 or n % 2 == 0 or any(len(f) != CELLS for f in quiet_frames):
        raise ValueError("calibration")
    return tuple(sorted(values)[n // 2] for values in zip(*quiet_frames))


def residuals(matrix, baseline, flip_rows):
    if len(matrix) != CELLS or len(baseline) != CELLS or type(flip_rows) is not bool:
        raise ValueError("raw_shape")
    delta = []
    for v, bg in zip(matrix, baseline):
        if not (type(v) is int and type(bg) is int and 3000 <= v <= 25000 and
                3000 <= bg <= 25000 and abs(bg - v) <= 4500):
            raise ValueError("raw_excursion")
        delta.append(bg - v)
    for i in range(0, CELLS, COLS):
        row = delta[i:i+COLS]
        common = sorted(row)[COLS // 2]
        delta[i:i+COLS] = [d - common for d in row]
    parts = [sorted(delta[c::COLS])[ROWS // 2] for c in range(COLS)]
    result = []
    for i, d in enumerate(delta):
        r, c = divmod(i, COLS)
        if d > parts[c]:
            result.append([ROWS - 1 - r if flip_rows else r, c, d - parts[c]])
    return result


def decode_b64(text, source):
    if not isinstance(text, str) or len(text) > 12800:
        raise ValueError("base64_length")
    try:
        data = base64.b64decode(text, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("base64") from exc
    return decode_raw(data, source)


def replay_raw(obj):
    if (not isinstance(obj, dict) or obj.get("board") != "O80" or
            obj.get("device") != "jinghu" or obj.get("sensor") != "GT7997F" or
            obj.get("kind") not in ("synthetic", "capture")):
        raise ValueError("identity")
    grid = obj.get("grid")
    if (obj.get("axes") != "x-col-y-reversed-row" or grid != [ROWS, COLS] or
            any(type(v) is not int for v in grid)):
        raise ValueError("axes")
    source = obj.get("format")
    if source not in (LINUX, WOA):
        raise ValueError("format")
    quiet, records = obj.get("quiet"), obj.get("frames")
    if (not isinstance(quiet, list) or not 3 <= len(quiet) <= 31 or len(quiet) % 2 == 0 or
            not isinstance(records, list) or not records):
        raise ValueError("capture_length")
    previous, wire_seq, offsets = 0, None, set()
    calibration, frames = [], []
    for i, entry in enumerate(quiet + records):
        if not isinstance(entry, dict) or set(entry) != {"sequence", "data_b64"}:
            raise ValueError("record")
        sequence = number(entry["sequence"], MAX64)
        if sequence <= previous:
            raise ValueError("sequence")
        rolling, off, matrix = decode_b64(entry["data_b64"], source)
        if wire_seq is not None and (rolling - wire_seq) % 256 != 1:
            raise ValueError("wire_sequence_gap")
        previous, wire_seq = sequence, rolling
        offsets.add(off)
        if i < len(quiet):
            calibration.append(matrix)
            if i + 1 == len(quiet):
                baseline = baseline_of(calibration)
        else:
            frames.append({"sequence": sequence, "samples": residuals(matrix, baseline, True)})
    result = replay({**obj, "frames": frames, "format": "residual-u16-51x76-v1"})
    result.update({"raw_format": source, "axes": obj["axes"], "quiet_frames": len(quiet),
                   "matrix_offsets": sorted(offsets), "frame_sum_checked": source == WOA})
    return result


if __name__ == "__main__":
    raise SystemExit(checked_cli(replay_raw))
