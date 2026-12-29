"""Published receipts must not imply a device boot, signed firmware or available RAM."""
import json
import unittest

from tools.bringup import evidence as e, sources


class Proof(unittest.TestCase):
    def setUp(self):
        self.base = json.loads((sources.PROJECT/"reports/xnu-host/link.json").read_bytes())
        self.kernel = e.read("kernel")
        self.repeat = e.read("repeat")

    def check_bad(self):
        with self.assertRaises((KeyError, ValueError)):
            e.validate_kernel(self.kernel, self.base, self.repeat)

    def test_public_check(self):
        self.assertEqual(e.verify(), sources.EXTENDED_IMAGE[1])

    def test_remove_exports(self):
        self.kernel["additional_exports"].pop()
        self.check_bad()

    def test_alter_prepared_source(self):
        self.kernel["prepared_tree"] = "0"*40
        self.check_bad()

    def test_different_compiler(self):
        self.kernel["compiler_sha256"] = "0"*64
        self.check_bad()

    def test_4k_instead_of_16k(self):
        self.kernel["page_shift"] = 12
        self.check_bad()

    def test_hidden_extra_archive(self):
        self.kernel["libraries"]["other.a"] = {"members": 1}
        self.check_bad()

    def test_drop_existing_library(self):
        del self.kernel["libraries"]["libArmCpu.a"]
        self.check_bad()

    def test_unverified_hardware(self):
        self.kernel["registered_drivers_verified"] = True
        self.check_bad()

    def test_aliased_outputs(self):
        self.repeat["separate_outputs"] = False
        self.check_bad()

    def test_wrong_map(self):
        self.repeat["matching"]["map"]["sha256"] = "0"*64
        self.check_bad()

    def test_wrong_kernel_sha(self):
        self.repeat["matching"]["kernel"]["sha256"] = self.base["kernel"]["sha256"]
        self.check_bad()

    def test_stale_record(self):
        self.kernel["extension_files"]["O80Transfer.c"] = "e"*64
        self.check_bad()
