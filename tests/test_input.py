import json
from pathlib import Path
import random
import unittest

from tools.input_replay import Tuning, Tracker, assign, distance2, decode, replay, MAX64


def tracker(rot=0, minimum=1, maximum=10, jump=140):
    return Tracker(Tuning(rot, 100, minimum, maximum, jump))


class TouchTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / "fixtures/input/gt7997f-synthetic.json"
        self.obj = json.loads(path.read_text(encoding="utf-8"))

    def test_replay_state_transitions(self):
        result = replay(self.obj)
        self.assertFalse(result["device_verified"])
        self.assertFalse(result["darwin_hid_live"])
        batches = result["batches"]
        self.assertEqual([b["active"] for b in batches], [0, 0, 1, 2, 2, 1, 0])
        self.assertEqual([[e["phase"] for e in b["events"]] for b in batches],
                         [[], [], ["down"], ["move", "down"], ["hold", "hold"],
                          ["up", "move"], ["up"]])
        self.assertEqual(batches[5]["events"][1]["id"], 2)
        self.assertFalse(batches[-1]["events"][0]["touching"])
        for frame in self.obj["frames"]:
            frame["samples"].reverse()
        self.assertEqual(replay(self.obj), result)

    def test_centroid_and_diagonal(self):
        e = tracker().frame(1, [[0, 0, 100], [1, 1, 300]])["events"][0]
        self.assertEqual((e["x"], e["y"], e["area"]), (32, 32, 2))

    def test_edge_and_rotation(self):
        for rot, expected in [(0, (0, 0)), (90, (65535, 0)),
                              (180, (65535, 65535)), (270, (0, 65535))]:
            b = tracker(rot).frame(1, [[0, 0, 65535], [50, 75, 100]])
            e, opposite = b["events"]
            self.assertEqual((e["x_absolute"], e["y_absolute"]), expected)
            for key in ("x_absolute", "y_absolute"):
                self.assertEqual(e[key] + opposite[key], 65535)
            self.assertEqual(b["width"], 2136 if rot % 180 else 3200)

    def test_noise_area_and_palm(self):
        t = tracker(minimum=2, maximum=3)
        self.assertEqual(t.frame(1, [[7, 5, 99], [10, 2, 210]])["events"], [])
        self.assertEqual(t.frame(2, [[0, i, 100] for i in range(4)])["active"], 0)
        self.assertEqual(t.frame(3, [[0, i, 100] for i in range(2)])["active"], 1)
        self.assertEqual(t.frame(4, [])["events"][0]["phase"], "up")
        self.assertEqual(t.frame(5, [])["events"], [])

    def test_rejected_frame_preserves_state(self):
        t = tracker()
        t.frame(1, [[5, 5, 333]])
        for seq, samples in [(1, []), (0, []), (MAX64 + 1, []), (True, []),
                             (2, [[0, i * 2, 200] for i in range(11)]),
                             (2, [[51, 0, 120]])]:
            with self.assertRaises(ValueError):
                t.frame(seq, samples)
        self.assertEqual(t.frame(2, [[5, 5, 333]])["events"][0]["phase"], "hold")

    def test_ten_replacements_and_release(self):
        t = tracker()
        t.frame(1, [[0, i * 2, 200] for i in range(10)])
        events = t.frame(2, [[50, i * 2, 200] for i in range(10)])["events"]
        self.assertEqual([e["phase"] for e in events], ["up"] * 10 + ["down"] * 10)
        self.assertEqual(len(set(e["id"] for e in events)), 20)
        self.assertEqual(len(t.frame(3, [])["events"]), 10)

    def test_full_scale_centroid(self):
        t = tracker(maximum=3876)
        e = t.frame(1, [[r, c, 65535] for r in range(51) for c in range(76)])["events"][0]
        self.assertEqual((e["x"], e["y"], e["area"]), (1600, 1068, 3876))

    def test_invalid_samples(self):
        for bad in ([[0, 0, 0]], [[0, 76, 23]], [[-1, 0, 1]], [[1, 1, True]], None,
                    [[0, 0, 65536]], [[0, 0, 10], [0, 0, 100]], [4], "matrix"):
            with self.assertRaises(ValueError):
                decode(bad)

    def test_bad_input_and_vendor(self):
        for key, value in [("sensor", "NT36536"), ("board", "O81A"), ("device", "violin"),
                           ("frames", None), ("frames", []), ("frames", [None]),
                           ("tuning", {}), ("format", "raw"), ("kind", "device-verified")]:
            with self.assertRaises(ValueError):
                replay({**self.obj, key: value})
        for key, value in [("rotation", 1), ("min_area", 0), ("max_area", 1),
                           ("threshold", 65536), ("max_jump_px", False)]:
            with self.assertRaises(ValueError):
                Tuning(**{**self.obj["tuning"], key: value})

    def test_assignment_needs_global_matching(self):
        # A greedy choice would strand the second contact outside the gate.
        old = {1: (3, 0, 1), 2: (6, 0, 1)}
        self.assertEqual(assign(old, [(0, 0, 1), (4, 0, 1)], 3),
                         {1: (0, 0, 1), 2: (4, 0, 1)})

    def test_random_assignment_against_exhaustive_search(self):
        rng = random.Random(7997)

        def score(prior, pts, gate):
            if not prior:
                return 0, 0
            best = score(prior[1:], pts, gate)
            for j, point in enumerate(pts):
                d = distance2(prior[0], point)
                if d <= gate:
                    neg, cost = score(prior[1:], pts[:j] + pts[j+1:], gate)
                    best = min(best, (neg - 1, cost + d))
            return best

        for _ in range(100):
            def points():
                return [(rng.randrange(16), rng.randrange(16), 1) for _ in range(rng.randrange(6))]
            old, new, jump = points(), points(), rng.randrange(1, 25)
            previous = dict(enumerate(old, 1))
            matched = assign(previous, new, jump)
            distances = [distance2(previous[k], v) for k, v in matched.items() if k in previous]
            self.assertEqual((-len(distances), sum(distances)), score(old, new, jump ** 2))
            self.assertTrue(all(d <= jump ** 2 for d in distances))


if __name__ == "__main__":
    unittest.main()
