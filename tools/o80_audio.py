"""Read-only O80 PCM timeline model. No device interface or file playback."""
from hashlib import sha256
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports/audio"
GEOMETRY = dict(format="S16LE", rate=48000, channels=2, position="FL,FR",
                period_frames=960, ring_periods=4)
OPS = ("open", "volume", "start", "period", "mute", "unmute", "stop", "close")
IDENTITY = dict(kind="synthetic", board="O80", device="jinghu", build="26C62")
NEVER = dict(device_verified=False, audio_device_opened=False, hardware_route=None,
             hardware_volume=None, speaker_output_verified=False, capture_verified=False,
             firmware_loaded=False, hardware_writes=0)


def require(valid, code):
    if not valid:
        raise ValueError(code)


def load():
    return json.loads((ROOT/"fixtures/audio/replay.json").read_text("utf8"))


def publish(name, obj):
    OUT.mkdir(exist_ok=True, parents=True)
    (OUT/name).write_text(json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True)+"\n",
                          encoding="utf8")


def profile(plan):
    require(isinstance(plan, dict) and all(plan.get(k) == v for k, v in IDENTITY.items()), "identity")
    g = plan.get("geometry")
    require(isinstance(g, dict) and g == GEOMETRY and all(type(g[k]) is type(v)
            for k, v in GEOMETRY.items()), "format")
    n = plan.get("periods")
    require(type(n) is int and 1 <= n <= 64, "period_count")
    return n


def impulses(plan):
    """Generate two-channel synthetic impulses in RAM, never an audio file."""
    n = profile(plan)
    rows = plan.get("impulses")
    require(isinstance(rows, list) and len(rows) <= 1920, "impulses")
    used = set()
    block = bytearray(960*4)
    for item in rows:
        frame, channel, val = (item[k] for k in ("frame", "channel", "sample"))
        require(type(frame) is int and 0 <= frame < 960 and channel in ("FL", "FR")
                and type(val) is int and -32768 <= val <= 32767 and
                (frame, channel) not in used, "impulse")
        used.add((frame, channel))
        struct.pack_into("<h", block, frame*4+(2 if channel == "FR" else 0), val)
    return bytes(block)*n


def timeline(plan, n):
    """A synthetic period clock, unrelated to real IRQ latency or hardware ticks."""
    rows = plan.get("timeline")
    require(isinstance(rows, list) and 0 < len(rows) <= 512, "event_count")
    state = "new"
    muted, level, gains, silent = False, None, [], 0
    for row in rows:
        require(isinstance(row, list) and len(row) == 4, "event")
        op, frame, ns, value = row
        require(op in OPS and all(type(x) is int for x in row[1:]), "event")
        require(frame == len(gains)*960 and ns*48000 == frame*1_000_000_000, "clock")
        require(0 <= value <= 32768 and (op == "volume" or value == 0), "value")
        if op == "open" and state == "new":
            state = "ready"
        elif op == "volume" and state in ("ready", "active"):
            level = value
        elif op == "start" and state == "ready" and level is not None:
            state = "active"
        elif op == "mute" and state == "active" and not muted:
            muted = True
        elif op == "unmute" and state == "active" and muted:
            muted = False
        elif op == "period" and state == "active" and len(gains) < n:
            gains.append(0 if muted else level)
            silent += int(muted)
        elif op == "stop" and state == "active" and len(gains) == n:
            state = "stopped"
        elif op == "close" and state == "stopped":
            state = "closed"
        else:
            raise ValueError("state")
    require(state == "closed" and len(gains) == n, "incomplete")
    return gains, silent, level


def replay(plan, pcm):
    """Only return aggregates after validating the complete stream."""
    try:
        n = profile(plan)
        require(isinstance(pcm, bytes) and len(pcm) == n*3840, "bytes")
        gains, muted, final = timeline(plan, n)
    except (ValueError, KeyError, TypeError) as exc:
        return dict(**NEVER, status="blocked", reason=str(exc), stats=None)
    stats = dict(frames=n*960, muted_periods=muted, period_q15=gains, final_q15=final,
                 peak=[0, 0], nonzero=[0, 0], first_frame=[None, None],
                 signed_sum=[0, 0], absolute_sum=[0, 0], weighted_sum=[0, 0])
    for index, pair in enumerate(struct.iter_unpack("<hh", pcm)):
        gain = gains[index//960]
        for i, sample in enumerate(pair):
            magnitude = (abs(sample)*gain) >> 15
            if magnitude:
                scaled = magnitude if sample > 0 else -magnitude
                if not stats["nonzero"][i]:
                    stats["first_frame"][i] = index
                stats["nonzero"][i] += 1
                stats["peak"][i] = max(stats["peak"][i], magnitude)
                stats["absolute_sum"][i] += magnitude
                stats["signed_sum"][i] += scaled
                stats["weighted_sum"][i] += (index+1)*scaled
    return dict(**NEVER, status="host-only", identity=IDENTITY, stats=stats,
                geometry=plan["geometry"], frame_bytes=4, period_bytes=3840,
                ring_bytes=15360, period_ns=20_000_000, ring_ns=80_000_000,
                synthetic_bytes=len(pcm), synthetic_sha256=sha256(pcm).hexdigest(),
                modeled_ns=n*20_000_000, actual_latency_ns=None)


if __name__ == "__main__":
    publish("replay.json", dict(**NEVER, status="blocked", reason="incomplete", stats=None))
    plan = load()
    result = replay(plan, impulses(plan))
    require(result["status"] == "host-only", "fixture")
    publish("replay.json", result)
    print("Read-only synthetic PCM:", result["stats"])
