"""Independent, synthetic checks for the subset of Format 2 used in the OS report."""
import unittest

from tools import os_profile as p

PROFILE = "macos-27.3-26C5035r"


class LayerTests(unittest.TestCase):
    def setUp(self):
        self.override = {}
        self.layers = [
            {"arch": {"name": "arm64e", "page_size": 4096}, "components": {"include": ["Arch"]}},
            {"components": {"include": ["SOC"]}},
            {"os": {"name": PROFILE, "target": "macosx", "arch": "arm64e", "abi": []},
             "ipsw": {"version": "27.3", "build": "26C5035r", "url": "beta-test-locator"},
             "kernel": {"prelink": {"kernelcache_sha256": "ab" * 32}}},
            {"schema_version": 2, "board": {"os_profile": "ipados-default", "example": True},
             "components": {"include": ["Test"]},
             "os_overrides": {PROFILE: self.override, "other": {"ipsw": {"build": "26C91"}}}},
        ]

    def resolve(self):
        return p.resolve(PROFILE, self.layers)

    def test_windows_and_posix_index(self):
        for nl in ("\n", "\r\n"):
            index = nl.join(("100644 blob DEAD\tprofiles/os/ipados-27.3-x/profile.toml",
                             "100644 blob BEEF\tprofiles/os/" + PROFILE + "/profile.toml", ""))
            names = p.indexed_profiles(index)
            self.assertEqual(names, {PROFILE})
            self.assertEqual(p.select("macos-27", names), PROFILE)

    def test_ambiguous_alias_and_missing_exact_profile(self):
        with self.assertRaises(ValueError):
            p.select("macos-27", {PROFILE, "macos-27.3-26C62"})
        with self.assertRaises(ValueError):
            p.select("macos-27.3-26C62", {PROFILE})
        with self.assertRaises(ValueError):
            p.select("27", {PROFILE})
        self.assertEqual(p.select(PROFILE, {PROFILE, "macos-27.3-26C62"}), PROFILE)

    def test_precedence_and_list_replacement(self):
        result = self.resolve()
        self.assertEqual(result["components.include"], ["Test"])
        self.assertEqual(result["ipsw.build"], "26C5035r")
        self.assertIn("ipsw.target_not_confirmed", result["blocked"])
        self.assertIn("profile.abi_evidence_missing", result["blocked"])
        self.assertIn("board.inspection_only", result["blocked"])

    def test_old_label_with_final_release_override_and_stale_dependencies(self):
        self.override["ipsw"] = {"build": "26C62"}
        result = self.resolve()
        self.assertEqual(result["selected_profile"], PROFILE)
        self.assertEqual(result["ipsw.version"], "27.3")
        self.assertEqual(result["ipsw.build"], "26C62")
        self.assertNotIn("ipsw.target_not_confirmed", result["blocked"])
        self.assertIn("kernel.prelink.inherited_digest_or_missing", result["blocked"])
        self.assertIn("ipsw.inherited_locator_or_missing", result["blocked"])
        self.assertEqual(self.layers[2]["ipsw"]["build"], "26C5035r")

    def test_runtime_disagreement_removed(self):
        self.layers[-1]["payload"] = {"runtime": {"build": "26C91"}}
        self.assertIn("payload.runtime.build_conflict", self.resolve()["blocked"])
        self.override["remove"] = ["payload.runtime"]
        self.assertIsNone(self.resolve()["payload.runtime.build"])
        self.assertNotIn("payload.runtime.build_conflict", self.resolve()["blocked"])

    def test_abi_architecture_conflict(self):
        self.override["os"] = {"arch": "arm64"}
        self.assertIn("profile.arch_conflict", self.resolve()["blocked"])

    def test_foreign_source_has_no_effect_on_target(self):
        os = {"source": {"26C62": {"build": "26C62", "product": "macOS 27.3"}},
              "member": [{"source": "26C62"}]}
        kernel = {"xnu": {"version": "test", "commit": "ab" * 20}}
        self.assertEqual(p.oneplus(os, kernel)["role"], "comparison-only")
        self.assertEqual(self.resolve()["ipsw.build"], "26C5035r")
        os["member"].append({"source": "26C91"})
        with self.assertRaises(ValueError):
            p.oneplus(os, kernel)


if __name__ == "__main__":
    unittest.main()
