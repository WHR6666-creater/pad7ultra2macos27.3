import copy
from pathlib import Path
import tempfile
import unittest
from tools import verification_record as v


class Records(unittest.TestCase):
    def setUp(self):
        root = v.ROOT / "build"
        root.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        for name in v.DIRS:
            (self.base / name).mkdir()
        self.path = self.base / "drivers/core.c"
        self.path.write_bytes(b"int test(void);")
        self.h = v.manifest(self.base)
        row = dict(
            ok=True,
            actual=0,
            expected=0,
            total=1,
            passed=1,
            failed=0,
            skipped=0,
            dtc_comparison=True,
        )
        self.report = dict(
            ok=True,
            input_sha256=v.fingerprint(self.h),
            input_files=len(self.h),
            inputs_changed=[],
            checks=[row, dict(row, workspace="clean")],
        )

    def test_success(self):
        self.assertIsNone(v.verify(self.report, self.h))

    def test_copied_private_outputs_not_counted(self):
        (self.base / "tests/example.log").write_bytes(b"x")
        self.assertEqual(self.h, v.manifest(self.base))

    def test_after_change(self):
        self.path.write_bytes(b"int changed(void);")
        with self.assertRaises(ValueError):
            v.verify(self.report, v.manifest(self.base))

    def test_during_change(self):
        with self.assertRaises(ValueError):
            v.verify(dict(self.report, inputs_changed=["drivers/core.c"]), self.h)

    def test_false_positives(self):
        for mutation in (
            dict(actual=1),
            dict(dtc_comparison=False),
            dict(skipped=1),
            dict(passed=0),
            dict(total=0),
            dict(failed=1),
            dict(ok=False),
        ):
            new = copy.deepcopy(self.report)
            new["checks"][1].update(mutation)
            with self.assertRaises(ValueError):
                v.verify(new, self.h)
        with self.assertRaises(ValueError):
            v.verify(dict(self.report, checks=self.report["checks"][:1]), self.h)
