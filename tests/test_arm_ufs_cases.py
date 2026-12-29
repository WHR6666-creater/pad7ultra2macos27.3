"""Unit checks for the host-to-interpreter boundary. No shared libraries, files or target code."""
from collections import Counter
import unittest

from tools import arm_ufs_cases as u


class Script:
    """A shape-only double for both ABIs. The marker is not a controller descriptor."""
    def __init__(self, test, defect=None):
        self.test = test
        self.defect = defect
        self.host_rows = iter(u.vectors())
        self.target_rows = iter(u.vectors())
        for name in (u.OPEN, u.NEXT, u.COMPLETE):
            setattr(self, name, self.host(name))

    @staticmethod
    def fill(vector, args):
        if vector.expected_plan is not None:
            args[0][:] = vector.expected_plan
        if vector.name == u.NEXT and vector.status == 0:
            args[1][:] = bytes([91])*u.CHUNK_BYTES

    def host(self, name):
        def invoke(*args):
            v = next(self.host_rows)
            self.test.assertEqual(name, v.name)
            self.test.assertEqual(len(invoke.argtypes), len(args))
            self.test.assertEqual(len(v.args), len(args))
            for index, (actual, expected) in enumerate(zip(args, v.args)):
                if type(expected) is int:
                    self.test.assertEqual(actual, expected if index == 4 else None)
                else:
                    self.test.assertEqual(bytes(actual), bytes(expected))
            self.fill(v, args)
            if self.defect == "host_input":
                args[1][0] ^= 1
            if self.defect == "host_plan":
                args[0][0] ^= 1
            if self.defect == "host_status":
                return v.status ^ 1
            return v.status
        return invoke

    def call(self, name, *args):
        v = next(self.target_rows)
        self.test.assertEqual((name, args), (v.name, v.args))
        self.test.assertEqual(tuple(map(type, args)), tuple(map(type, v.args)))
        self.test.assertLessEqual(len(args), 8)
        self.test.assertTrue(all(type(a) in (bytes, bytearray, int) for a in args))
        self.fill(v, args)
        if self.defect == "status":
            return (v.status ^ 1) & u.MASK
        if self.defect == "signed":
            return v.status
        if self.defect == "plan":
            args[0][-1] ^= 1
        if self.defect == "chunk" and name == u.NEXT:
            args[1][-1] ^= 1
        if self.defect == "rejected" and name == u.NEXT and v.status == -6:
            args[1][9] ^= 1
        return v.status & u.MASK


class ArmUfsCases(unittest.TestCase):
    def test_abi_sizes_and_fresh_byte_blocks(self):
        self.assertEqual((u.PLAN.size, u.REQUEST.size, u.EVIDENCE.size, u.SPAN.size, u.REPLY.size),
                         (72, 48, 136, 16, 64))
        rows = list(u.vectors())
        self.assertEqual(len({v.label for v in rows}), len(rows))
        self.assertEqual(rows, list(u.vectors()))
        self.assertTrue(100 <= len(rows) <= 300)
        writable = [a for v in rows for a in v.args if type(a) is bytearray]
        self.assertEqual(len(set(map(id, writable))), len(writable))
        for row in rows:
            self.assertIn(row.name, {u.OPEN, u.NEXT, u.COMPLETE})
            self.assertEqual(len(row.args), 5 if row.name == u.OPEN else 2)
            for i, arg in enumerate(row.args):
                if type(arg) is int:
                    if i == 4:
                        self.assertIn(arg, (0, 1, 2, 64, 65))
                    else:
                        self.assertEqual(arg, 0)
                else:
                    self.assertIn(type(arg), (bytes, bytearray))
                    self.assertLessEqual(len(arg), 1040)
                    if i == 0:
                        self.assertIs(type(arg), bytearray)
                        self.assertEqual(len(arg), u.PLAN.size)
                    if row.name == u.NEXT and i == 1:
                        self.assertIs(type(arg), bytearray)
                        self.assertEqual(len(arg), 80)

    def test_exact_counts_and_unsigned_returns(self):
        lib = Script(self)
        summary = u.run(lib.call, lib)
        self.assertEqual(summary, {"cases": 206, "open": 73, "next": 46, "complete": 87,
                                   "ok": 50, "finished": 6, "denied": 82, "quarantined": 68,
                                   "output_blocks": 248, "output_bytes": 18216, "differences": 0})
        self.assertTrue(all(type(v) is int for v in summary.values()))
        self.assertIsNone(next(lib.host_rows, None))
        self.assertIsNone(next(lib.target_rows, None))
        self.assertEqual(set(v.status for v in u.vectors()), set(range(-8, 2)))

    def test_comparisons_cover_both_outputs_and_rejected_results(self):
        for defect in ("status", "signed", "plan", "chunk", "rejected", "host_input",
                       "host_plan", "host_status"):
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                lib = Script(self, defect)
                u.run(lib.call, lib)

    def test_series_replay_all_outputs_become_next_inputs(self):
        previous = {}
        sizes = []
        for row in u.sequences():
            if not row.label.startswith("series-"):
                continue
            index = int(row.label.split("-")[1])
            if row.name != u.OPEN:
                self.assertEqual(bytes(row.args[0]), previous[index])
            previous[index] = row.expected_plan
            if row.name == u.COMPLETE and row.status == 0 and index == 1:
                sizes.append(u.REPLY.unpack(row.args[1])[2]//u.BLOCK)
        self.assertEqual(sizes, [16, 16, 5])
        self.assertEqual(len(previous), 6)
        for final in previous.values():
            p = u.Cursor(*u.PLAN.unpack(final))
            self.assertEqual((p.state, p.completed, p.pending), (3, p.total, 0))

    def test_tags_wrap_but_cursor_does_not(self):
        edge = [u.Cursor(*u.PLAN.unpack(row.expected_plan)) for row in u.sequences()
                if row.name == u.NEXT and row.label.startswith("progress-")]
        self.assertEqual([p.tag for p in edge[:3]], [255, 1, 2])
        self.assertEqual([p.ordinal for p in edge[:3]], [255, 256, 257])
        self.assertGreater(edge[-1].completed*u.BLOCK, 1 << 32)
        self.assertEqual(edge[-1].base+edge[-1].total, u.MASK)

    def test_every_response_byte_has_a_control(self):
        rows = [row for row in u.states() if row.label.startswith("noncanonical-byte-")]
        self.assertEqual(len(rows), 32)
        differences = Counter()
        for row in rows:
            p = u.Cursor(*u.PLAN.unpack(row.args[0]))
            original = u.reply(p)
            changed = [i for i, (a, b) in enumerate(zip(original, row.args[1])) if a != b]
            self.assertEqual(len(changed), 1)
            differences.update(changed)
            self.assertEqual(row.status, -7)
            out = u.Cursor(*u.PLAN.unpack(row.expected_plan))
            self.assertEqual(out.state, 4)
            self.assertEqual(out.completed, p.completed)
        self.assertEqual(differences, Counter(range(32, 64)))

    def test_capacity_and_large_offset_boundaries(self):
        rows = {v.label: v for v in u.openings()}
        self.assertEqual(rows["cut-limit"].status, 0)
        self.assertEqual(rows["cut-over-limit"].status, -5)
        self.assertEqual(rows["cut-null"].status, -5)
        plan = u.Cursor(*u.PLAN.unpack(rows["capacity-last-32"].expected_plan))
        self.assertEqual(plan.base+plan.total, u.MASK)
        raw = u.EVIDENCE.unpack(rows["capacity-last-32"].args[2])[-1]
        self.assertEqual(int.from_bytes(raw[:8], "big"), u.MASK)
        self.assertEqual(int.from_bytes(raw[8:12], "big"), u.BLOCK)
