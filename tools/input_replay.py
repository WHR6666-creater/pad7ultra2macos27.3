"""Replay normalized O80 touch matrices without assuming a Goodix byte layout."""
from dataclasses import dataclass

if __package__:
    from .gop import MAX64, ROTATIONS, checked_cli, number
else:
    from gop import MAX64, ROTATIONS, checked_cli, number

ROWS, COLS, WIDTH, HEIGHT = 51, 76, 3200, 2136
MAX_CONTACTS = 10
PHASES = ("up", "down", "move", "hold")


@dataclass(frozen=True)
class Tuning:
    rotation: int
    threshold: int
    min_area: int
    max_area: int
    max_jump_px: int

    def __post_init__(self):
        if number(self.rotation, 270) not in ROTATIONS or not (
                number(self.threshold, 65535) and number(self.min_area, ROWS * COLS)
                and self.min_area <= number(self.max_area, ROWS * COLS)
                and number(self.max_jump_px, 4096)):
            raise ValueError("tuning")


def decode(samples):
    """Sparse [row, column, positive residual] triples. Missing values are zero."""
    cells = {}
    if not isinstance(samples, list) or len(samples) > ROWS * COLS:
        raise ValueError("sample_count")
    for item in samples:
        if not isinstance(item, list) or len(item) != 3:
            raise ValueError("sample_shape")
        pos = number(item[0], ROWS - 1), number(item[1], COLS - 1)
        value = number(item[2], 65535)
        if pos in cells or not value:
            raise ValueError("duplicate_or_zero")
        cells[pos] = value
    return cells


def project(weighted, weight, bins, extent):
    denominator = weight * (bins - 1)
    return (weighted * (extent - 1) + denominator // 2) // denominator


def rotate(x, y, degrees):
    return {0: (x, y), 90: (HEIGHT - 1 - y, x), 180: (WIDTH - 1 - x, HEIGHT - 1 - y),
            270: (y, WIDTH - 1 - x)}[degrees]


def segment(cells, t):
    remaining = {p for p, value in cells.items() if value >= t.threshold}
    points = []
    for start in sorted(remaining):
        if start not in remaining:
            continue
        stack = [start]
        remaining.remove(start)
        weight = wx = wy = area = 0
        while stack:
            r, c = stack.pop()
            value = cells[r, c]
            weight += value
            wx += c * value
            wy += r * value
            area += 1
            for row in range(r - 1, r + 2):
                for col in range(c - 1, c + 2):
                    pos = row, col
                    if pos in remaining:
                        remaining.remove(pos)
                        stack.append(pos)
        if t.min_area <= area <= t.max_area:
            x = project(wx, weight, COLS, WIDTH)
            y = project(wy, weight, ROWS, HEIGHT)
            x, y = rotate(x, y, t.rotation)
            points.append((x, y, area))
            if len(points) > MAX_CONTACTS:
                raise ValueError("capacity")
    return points


def distance2(a, b):
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2


def assign(previous, points, jump):
    """Maximize retained contacts, then minimize total squared displacement."""
    ids = sorted(previous)
    gate = jump ** 2
    miss = (MAX_CONTACTS + 1) * (gate + 1)
    n, m = len(ids), len(points) + len(ids)
    costs = []
    for key in ids:
        row = [distance2(previous[key], p) for p in points]
        costs.append([d if d <= gate else miss * 2 for d in row] + [miss] * n)
    u, v = [0] * (n + 1), [0] * (m + 1)
    owners, via = [0] * (m + 1), [0] * (m + 1)
    for i in range(1, n + 1):
        owners[0] = i
        col, used = 0, set()
        best = [MAX64] * (m + 1)
        while owners[col]:
            used.add(col)
            row = owners[col]
            for j in range(1, m + 1):
                if j not in used:
                    reduced = costs[row - 1][j - 1] - u[row] - v[j]
                    if reduced < best[j]:
                        best[j], via[j] = reduced, col
            delta, nxt = min((best[j], j) for j in range(1, m + 1) if j not in used)
            for j in range(m + 1):
                if j in used:
                    u[owners[j]] += delta
                    v[j] -= delta
                else:
                    best[j] -= delta
            col = nxt
        while col:
            owners[col] = owners[via[col]]
            col = via[col]
    used_ids = set(previous)
    current = {}
    for j, point in enumerate(points, 1):
        if owners[j]:
            key = ids[owners[j] - 1]
        else:
            key = next(k for k in range(1, 2 * MAX_CONTACTS + 1) if k not in used_ids)
            used_ids.add(key)
        current[key] = point
    return current


def event(key, point, phase, w, h):
    x, y, area = point
    return {"id": key, "x": x, "y": y, "area": area, "phase": phase,
            "touching": phase != "up", "x_absolute": project(x, 1, w, 65536),
            "y_absolute": project(y, 1, h, 65536)}


class Tracker:
    def __init__(self, tuning):
        self.tuning = tuning
        self.previous = {}
        self.sequence = 0
        self.dimensions = (HEIGHT, WIDTH) if tuning.rotation % 180 else (WIDTH, HEIGHT)

    def frame(self, seq, samples):
        if number(seq, MAX64) <= self.sequence:
            raise ValueError("sequence")
        points = segment(decode(samples), self.tuning)
        current = assign(self.previous, points, self.tuning.max_jump_px)
        w, h = self.dimensions
        events = [event(key, self.previous[key], "up", w, h)
                  for key in sorted(self.previous.keys() - current.keys())]
        for key, point in sorted(current.items()):
            phase = "down"
            if key in self.previous:
                phase = "move" if distance2(self.previous[key], point) else "hold"
            events.append(event(key, point, phase, w, h))
        self.previous, self.sequence = current, seq
        return {"sequence": seq, "width": w, "height": h, "active": len(current),
                "events": events}


def replay(obj):
    if (not isinstance(obj, dict) or obj.get("board") != "O80" or
            obj.get("device") != "jinghu" or obj.get("sensor") != "GT7997F"):
        raise ValueError("board_or_sensor")
    if obj.get("kind") not in ("synthetic", "capture") or obj.get("format") != "residual-u16-51x76-v1":
        raise ValueError("frame_format")
    tuning = obj.get("tuning")
    if not isinstance(tuning, dict) or set(tuning) != set(Tuning.__annotations__):
        raise ValueError("tuning_fields")
    tracker = Tracker(Tuning(**tuning))
    if not isinstance(obj.get("frames"), list) or not obj["frames"]:
        raise ValueError("frames")
    batches = []
    for frame in obj["frames"]:
        if not isinstance(frame, dict) or set(frame) != {"sequence", "samples"}:
            raise ValueError("frame_fields")
        batches.append(tracker.frame(frame["sequence"], frame["samples"]))
    return {"status": "evaluated", "kind": obj["kind"], "device_verified": False,
            "sensor": "GT7997F", "format": obj["format"], "board": "O80",
            "batches": batches, "darwin_hid_live": False}


if __name__ == "__main__":
    raise SystemExit(checked_cli(replay))
