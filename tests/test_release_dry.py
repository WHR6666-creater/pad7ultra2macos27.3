"""No cached repositories or platform code are needed for these regression tests."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import shutil
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from tools import release_dry as dry


class ReleaseDryTests(unittest.TestCase):
    def setUp(self):
        self.result, self.board, self.record, self.profile = dry.static_projection()
        self.feeds = tomllib.loads((dry.DEVICE / "feeds.toml").read_text(encoding="utf8"))
        self.synthetic = {
            "selected": dry.FINAL, "os_name": dry.FINAL, "version": "27.3", "build": "26C62",
            "runtime_build": None, "arch": "arm64e", "target": "macosx",
            "kernelcache_sha256": self.profile["digests"]["kernelcache_sha256"],
            "xnu_revision": self.profile["xnu_revision"], "config_name": dry.PRIMARY,
            "example_rejected": True, "pages": {"inherited": 4096, "alternative": 16384,
                                                "explicit_off_over_16k": 4096},
        }

    def check_board(self):
        dry.check_sample(self.board, self.feeds, self.record)

    def test_explicit_mapping_is_not_a_release_artifact(self):
        self.check_board()
        self.assertEqual(self.result["package_mapping"], dry.PRIMARY)
        self.assertNotIn("kernel", self.board)
        self.assertNotIn("os_overrides", self.board)
        self.assertFalse(self.result["schema_parser_executed"])
        self.assertFalse(self.result["bootable"])
        self.assertFalse(self.result["device_verified"])
        self.assertEqual(self.result["native_target"], "blocked")
        self.assertIsNone(self.result["artifact_product_version"])
        self.assertIsNone(self.result["artifact_product_build_version"])
        self.assertFalse(self.result["target_abi_verified"])

    def test_missing_selector_cannot_fall_back(self):
        beta = dry.osdelta.BETA
        self.assertEqual(dry.explicit_selection([beta, dry.FINAL], dry.FINAL), dry.FINAL)
        with self.assertRaisesRegex(ValueError, "selector.profile_absent"):
            dry.explicit_selection([beta], dry.FINAL)
        for name in ("macos-27", "macos-27.3", beta, "macos-27.3.1-26C91", None):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "selector.full_name_required"):
                dry.explicit_selection([beta, dry.FINAL], name)

    def test_legacy_board_is_untouched(self):
        main = tomllib.loads((dry.DEVICE.parent / "board.toml").read_text(encoding="utf8"))
        self.assertEqual(main["board"]["os_profile"], dry.osdelta.BETA)
        self.assertIs(main["board"]["example"], True)
        self.assertNotIn(dry.FINAL, main["package"]["defconfig"])

    def test_default_downgrade(self):
        self.board["board"]["os_profile"] = dry.osdelta.BETA
        with self.assertRaisesRegex(ValueError, "sample.default"):
            self.check_board()

    def test_example_guard_cannot_be_disabled(self):
        for value in (False, 1, "true"):
            self.board["board"]["example"] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "sample.example"):
                self.check_board()

    def test_non_inspection_inputs_are_rejected(self):
        for key in ("kernel", "firmware", "payload", "userdata", "os_overrides", "bootimg", "arch"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "sample.scope"):
                dry.check_sample({**self.board, key: {}}, self.feeds, self.record)

    def test_no_alternate_or_cross_version_mapping(self):
        for mapping in ({}, {dry.FINAL: dry.ALT}, {dry.osdelta.BETA: dry.PRIMARY},
                        {dry.FINAL: "../unexpected"}, {dry.FINAL: dry.PRIMARY, dry.osdelta.BETA: dry.PRIMARY}):
            self.board["package"]["defconfig"] = mapping
            with self.subTest(mapping=mapping), self.assertRaisesRegex(ValueError, "sample.defconfig"):
                self.check_board()

    def test_no_extra_component(self):
        self.board["components"]["include"].append("Foreign")
        with self.assertRaisesRegex(ValueError, "sample.resources"):
            self.check_board()

    def test_soc_pin_cannot_drift(self):
        self.feeds["source"][0]["commit"] = "f" * 40
        with self.assertRaisesRegex(ValueError, "sample.feed"):
            self.check_board()

    def test_porting_identity(self):
        self.record["device"]["os_profile"] = dry.osdelta.BETA
        with self.assertRaisesRegex(ValueError, "sample.porting_identity"):
            self.check_board()

    def test_porting_does_not_claim_live_results(self):
        self.record["area"][0]["status"] = "device-verified"
        with self.assertRaisesRegex(ValueError, "sample.porting_scope"):
            self.check_board()

    def test_synthetic_layer_conflicts(self):
        dry.check_resolved(self.synthetic, self.profile)
        changes = {"arch": "arm64", "selected": dry.osdelta.BETA, "os_name": dry.osdelta.BETA,
                   "build": "26C5035r", "version": "27.3.1", "runtime_build": "26C91",
                   "target": "ipados", "config_name": dry.ALT, "example_rejected": False,
                   "kernelcache_sha256": "f" * 64, "xnu_revision": "0" * 40}
        for key, wrong in changes.items():
            with self.subTest(field=key), self.assertRaises(ValueError):
                dry.check_resolved({**self.synthetic, key: wrong}, self.profile)

    def test_page_override_priority(self):
        for name in self.synthetic["pages"]:
            bad = {**self.synthetic["pages"], name: 65536}
            with self.subTest(case=name), self.assertRaisesRegex(ValueError, "resolved.page_drift"):
                dry.check_resolved({**self.synthetic, "pages": bad}, self.profile)

    def test_unexpected_inputs_and_device_tree_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            for i, (path, contents, error) in enumerate((
                ("local.toml", "", "sample.unexpected_file"),
                ("configs/" + dry.PRIMARY, "# CONFIG_XNU_ARM64_16K_PAGES is not set\n", "sample.page_config"),
                ("configs/" + dry.ALT, "CONFIG_XNU_ARM64_16K_PAGES=n\n", "sample.page_config"),
                ("dts/jinghu.dts", "invalid tree", "sample.dts"),
            )):
                folder = Path(temp).resolve() / str(i)
                shutil.copytree(dry.DEVICE, folder)
                (folder / path).write_text(contents, encoding="utf8")
                with self.subTest(path=path), self.assertRaisesRegex(ValueError, error):
                    dry.read_sample(folder)

    def test_default_cli_never_runs_parser(self):
        with patch.object(dry, "reviewed_projection", side_effect=AssertionError), redirect_stdout(io.StringIO()):
            self.assertEqual(dry.main([]), 0)
            self.assertEqual(dry.main(["--require-target"]), 2)

    def test_reports_cannot_promote_or_mask_failures(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(dry, "OUT", Path(temp)), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(dry.main(["--report"]), 0)
            output = Path(temp) / "offline.json"
            self.assertEqual(dry.parse_json(output.read_bytes())["configuration"], "checked")
            with patch.object(dry, "DEVICE", Path(temp)):
                self.assertEqual(dry.main(["--report"]), 2)
            self.assertEqual(dry.parse_json(output.read_bytes())["configuration"], "invalid")
            with patch.object(dry, "reviewed_projection", side_effect=ValueError("parser.review_required")):
                self.assertEqual(dry.main(["--reviewed", "--report"]), 2)
            data = dry.parse_json((Path(temp) / "format2.json").read_bytes())
            self.assertEqual(data["blocked"], ["parser.review_required"])
            self.assertFalse(data["bootable"])


if __name__ == "__main__":
    unittest.main()
