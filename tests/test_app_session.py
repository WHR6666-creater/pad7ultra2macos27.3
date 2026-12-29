"""Public fixtures and anonymized in-memory traces. Never run a tested application."""
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools import app_session as app
from tools import app_session_assets as assets
from tools import os_records as records


def row(doc, name, batch=0):
    return next(r for r in doc["rounds"][batch]["cases"] if r["case"] == name)


def event(record, key):
    return next(r for r in record["events"] if r["check"] == key)


def reseal(record):
    record["trace_sha256"] = app.trace(record)


def result(doc, name):
    return next(r for r in app.replay(doc)["cases"] if r["case"] == name)


def case_id(value):
    return app.code(["unit-test", value])


def imaginary():
    """A parser-only observation-shaped example, unrelated to an actual tablet."""
    doc = app.synthetic()
    doc.update(kind="observation", unit_tag=case_id("unit"), firmware_sha256=case_id("firmware"),
               app_sha256={a: case_id(a) for a in app.APPS})
    for i, batch in enumerate(doc["rounds"]):
        batch["round_id"] = case_id(i)
        for record in batch["cases"]:
            name = record["case"]
            record["binding"] = app.binding(doc, batch, name)
            record["log_sha256"] = case_id([name, i])
            record["scope_tag"] = case_id([i, app.CASES[name][2]])
            for e in record["events"]:
                if e["check"] in ("sent_tag", "reply_to_tag", "saved_bytes", "reopened_bytes"):
                    e["value"] = case_id([i, name, "pair"])
            reseal(record)
    return doc


class Replay(unittest.TestCase):
    def setUp(self):
        self.doc = app.synthetic()

    def change(self, name, key, value):
        record = row(self.doc, name)
        event(record, key)["value"] = value
        reseal(record)

    def test_source_fixtures(self):
        info = assets.audit()
        self.assertEqual((info["word_page_starts"], info["pdf_pages"], info["pdf_images"]), (3, 3, 3))
        self.assertTrue(info["embedded_cjk"])
        self.assertEqual(info["edited_text_sha256"],
                         "bc522c84bdcc22714647f47473fb1c5cd8634d067ec2b754295db4e53a6577b7")
        self.assertEqual(info["edit_sha256"], records.digest("湖畔微风，水面平静。".encode("utf-8")))

    def test_examples_are_reproducible(self):
        for name, obj in (("template.json", app.template()), ("synthetic.json", self.doc)):
            raw = (assets.FIXTURES/name).read_bytes()
            self.assertEqual(records.parse_json(raw), obj)

    def test_template_has_no_device_evidence(self):
        out = app.replay(app.template())
        self.assertFalse(out["all_consistent"])
        self.assertEqual(out["rounds"], 0)
        self.assertTrue(all("repeat_required" in r["issues"] for r in out["cases"]))

    def test_ten_from_thirty_three_without_promotion(self):
        out = app.replay(self.doc)
        self.assertEqual(33, out["legacy_cases"])
        self.assertEqual(len(out["cases"]), 10)
        self.assertTrue(out["all_consistent"])
        self.assertEqual(out["status"], "blocked")
        self.assertFalse(out["device_verified"])
        self.assertIsNone(out["device_result"])
        self.assertTrue(all(r["consistent_rounds"] == 2 and not r["device_verified"] for r in out["cases"]))

    def test_target_locked_with_exact_types(self):
        for key, value in (("ProductBuildVersion", "26C5035r"), ("board", "violin"),
                           ("execution", "guest"), ("ram_sku_gb", 12.0), ("storage_sku_gb", 256)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                doc = deepcopy(self.doc)
                doc["target"][key] = value
                app.replay(doc)

    def test_binding_rejects_metadata_drift(self):
        for key in ("unit_tag", "firmware_sha256", "app_sha256", "assets_sha256"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                doc = deepcopy(self.doc)
                if isinstance(doc[key], dict):
                    doc[key]["word"] = case_id("other")
                else:
                    doc[key] = case_id("other")
                app.replay(doc)

    def test_different_round_trace_rejected(self):
        self.doc["rounds"][1]["cases"][0] = deepcopy(self.doc["rounds"][0]["cases"][0])
        with self.assertRaisesRegex(ValueError, "binding"):
            app.replay(self.doc)

    def test_record_digest_not_optional(self):
        event(row(self.doc, "word_save"), "saved")["value"] = False
        with self.assertRaisesRegex(ValueError, "binding"):
            app.replay(self.doc)

    def test_duplicate_round_number_or_overlapping_time(self):
        for key, value in (("round_id", self.doc["rounds"][0]["round_id"]),
                           ("at_utc", "2000-01-01T00:00:03Z")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "round.reused"):
                doc = deepcopy(self.doc)
                doc["rounds"][1][key] = value
                app.replay(doc)

    def test_duplicate_logs_scope_mismatch_and_wrong_sample(self):
        for key, source in (("scope_tag", "pdf_zoom"), ("log_sha256", "word_zh_input"),
                            ("sample_sha256", "pdf_zoom")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                doc = deepcopy(self.doc)
                target = row(doc, "word_save")
                target[key] = row(doc, source)[key]
                reseal(target)
                app.replay(doc)

    def test_scope_not_reused_next_round(self):
        target = row(self.doc, "pdf_zoom", 1)
        target["scope_tag"] = row(self.doc, "pdf_zoom")["scope_tag"]
        reseal(target)
        with self.assertRaisesRegex(ValueError, "scope.reused"):
            app.replay(self.doc)

    def test_missing_or_partial_round(self):
        self.doc["rounds"][0]["cases"].pop()
        self.assertIn("missing_case", result(self.doc, "clash_tun")["issues"])
        self.assertTrue(result(self.doc, "clash_system_proxy")["consistent"])
        self.doc["rounds"].pop(0)
        self.assertTrue(all("repeat_required" in c["issues"] for c in app.replay(self.doc)["cases"]))

    def test_reordering_and_forged_clock(self):
        target = row(self.doc, "pdf_zoom")
        first, second = target["events"][:2]
        first["check"], second["check"] = second["check"], first["check"]
        reseal(target)
        self.assertIn("incomplete_or_reordered", result(self.doc, "pdf_zoom")["issues"])
        first["at_ms"] = second["at_ms"]
        reseal(target)
        with self.assertRaisesRegex(ValueError, "time.sequence"):
            app.replay(self.doc)

    def test_permitted_types_and_no_arbitrary_text(self):
        for name, key, value in (("codex_cli", "exit_code", False),
                                 ("computer_use", "consent_granted", 1),
                                 ("word_save", "saved_bytes", "sample-name"),
                                 ("chatgpt_message", "sent_tag", "example only")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                doc = deepcopy(self.doc)
                record = row(doc, name)
                event(record, key)["value"] = value
                reseal(record)
                app.replay(doc)

    def test_word_ime_and_saved_content_are_linked(self):
        self.change("word_zh_input", "candidate_selected", False)
        self.assertIn("failed.candidate_selected", result(self.doc, "word_zh_input")["issues"])
        self.assertIn("prerequisite", result(self.doc, "word_save")["issues"])
        self.assertTrue(result(self.doc, "pdf_zoom")["consistent"])

    def test_wrong_saved_copy_font_and_pagination(self):
        self.change("word_save", "reopened_bytes", case_id("another"))
        self.change("word_save", "page_count_after", 4)
        self.change("word_save", "expected_fonts_after", False)
        self.change("word_save", "reopened_text", case_id("wrong"))
        issues = result(self.doc, "word_save")["issues"]
        self.assertTrue({"wrong_saved_copy", "failed.page_count_after", "failed.expected_fonts_after",
                         "failed.reopened_text"} <= set(issues))

    def test_original_cannot_change(self):
        target = row(self.doc, "pdf_zoom")
        target["original_after_sha256"] = case_id("changed")
        reseal(target)
        self.assertIn("original_changed", result(self.doc, "pdf_zoom")["issues"])

    def test_pdf_page_zoom_and_anchor(self):
        for key, value in (("return_page", 2), ("zoom_second", 100), ("continuous_zoom", False),
                           ("same_anchor", False), ("chart_visible", False), ("text_sharp", False)):
            self.change("pdf_zoom", key, value)
            self.assertIn("failed."+key, result(self.doc, "pdf_zoom")["issues"])

    def test_chat_login_does_not_imply_message(self):
        self.change("chatgpt_message", "reply_to_tag", case_id("wrong"))
        self.assertIn("unlinked_reply", result(self.doc, "chatgpt_message")["issues"])
        self.assertTrue(result(self.doc, "chatgpt_login")["consistent"])
        self.change("chatgpt_login", "same_session", False)
        self.assertIn("prerequisite", result(self.doc, "chatgpt_message")["issues"])

    def test_repeat_message_not_a_new_test(self):
        target = row(self.doc, "chatgpt_message", 1)
        for name in ("sent_tag", "reply_to_tag"):
            event(target, name)["value"] = event(row(self.doc, "chatgpt_message"), name)["value"]
        reseal(target)
        with self.assertRaisesRegex(ValueError, "message.reused"):
            app.replay(self.doc)

    def test_cli_desktop_and_permissions_separate(self):
        self.change("codex_cli", "exit_code", 1)
        self.assertFalse(result(self.doc, "codex_cli")["consistent"])
        self.assertTrue(result(self.doc, "codex_desktop")["consistent"])
        self.change("codex_desktop", "task_view", False)
        self.assertIn("prerequisite", result(self.doc, "computer_use")["issues"])

    def test_consent_revoke_denial_each_required(self):
        for key, value in (("consent_explicit", False), ("outside_scope", True),
                           ("revoked", False), ("attempted_after_revoke", False),
                           ("denied_after_revoke", False)):
            self.change("computer_use", key, value)
            self.assertIn("failed."+key, result(self.doc, "computer_use")["issues"])
        self.change("computer_use", "denied_after_revoke", None)
        self.assertIn("incomplete", result(self.doc, "computer_use")["issues"])

    def test_permission_restoration_cannot_be_claimed_without_a_matching_state(self):
        target = row(self.doc, "computer_use")
        target["after"]["permission"] = case_id("still-on")
        reseal(target)
        self.assertIn("state_not_restored", result(self.doc, "computer_use")["issues"])

    def test_proxy_does_not_prove_tun_and_vice_versa(self):
        tun = row(self.doc, "clash_tun")
        tun["during"]["dns"] = tun["before"]["dns"]
        reseal(tun)
        self.assertIn("network_scope_or_effect", result(self.doc, "clash_tun")["issues"])
        self.assertTrue(result(self.doc, "clash_system_proxy")["consistent"])
        self.change("clash_system_proxy", "tun_still_off", False)
        self.assertFalse(result(self.doc, "clash_system_proxy")["consistent"])

    def test_unrestored_proxy_cannot_be_rebased_as_tun_baseline(self):
        for name, fields in (("clash_system_proxy", ("after",)), ("clash_tun", ("before", "during", "after"))):
            target = row(self.doc, name)
            for field in fields:
                target[field]["proxy"] = case_id("leaked")
            reseal(target)
        self.assertIn("state_not_restored", result(self.doc, "clash_system_proxy")["issues"])
        self.assertIn("baseline_discontinuity", result(self.doc, "clash_tun")["issues"])

    def test_case_is_not_counted_if_any_required_checkpoint_is_missing(self):
        for name in app.CASES:
            with self.subTest(case=name):
                doc = deepcopy(self.doc)
                record = row(doc, name)
                del record["events"][-1]
                reseal(record)
                self.assertIn("incomplete_or_reordered", result(doc, name)["issues"])

    def test_synthetic_relabel_rejected(self):
        self.doc["kind"] = "observation"
        with self.assertRaisesRegex(ValueError, "demo.identity"):
            app.replay(self.doc)
        shadow = imaginary()
        target = row(shadow, "word_save")
        target["log_sha256"] = row(self.doc, "word_save")["log_sha256"]
        reseal(target)
        with self.assertRaisesRegex(ValueError, "demo.record"):
            app.replay(shadow)


class LocalInput(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.base = Path(self.folder.name)
        (self.base/"workspace").mkdir()
        for name in assets.ASSETS.values():
            (self.base/name).write_bytes((assets.FIXTURES/name).read_bytes())
        self.doc = imaginary()

    def invoke(self, raw, expected=None):
        (self.base/"app-session.json").write_bytes(raw)
        with contextlib.redirect_stdout(io.StringIO()) as capture:
            status = app.main(["--input-dir", str(self.base), "--sha256", expected or records.digest(raw)])
        return status, capture.getvalue()

    def test_parser_only_never_proves_device(self):
        status, report = self.invoke(records.encode(self.doc).encode("utf-8"))
        self.assertEqual(status, 2)
        self.assertNotIn(self.doc["unit_tag"], report)
        self.assertNotIn(self.doc["firmware_sha256"], report)
        self.assertNotIn(str(self.base), report)
        out = json.loads(report)
        self.assertTrue(out["all_consistent"])
        self.assertIsNone(out["device_result"])
        self.assertFalse(out["device_verified"])
        self.assertEqual(out["gate"], "manual_review_required")

    def test_invalid_inputs_do_not_echo_content(self):
        raw = records.encode(self.doc).encode("utf-8")
        for data, expected in ((raw, case_id("wrong")), (b'{"extra":"PRIVATE","extra":1}', None),
                               (b'{"extra":"PRIVATE"}', None), (b'{"extra":NaN}', None),
                               (records.encode(app.synthetic()).encode("utf-8"), None)):
            with self.subTest(expected=expected):
                status, report = self.invoke(data, expected)
                self.assertEqual(status, 1)
                self.assertNotIn("PRIVATE", report)
                self.assertNotIn(str(self.base), report)

    def test_local_copy_must_match_three_pinned_assets(self):
        for name in assets.ASSETS.values():
            with self.subTest(name=name):
                path = self.base/name
                raw = path.read_bytes()
                path.write_bytes(raw+b"x")
                status, _ = self.invoke(records.encode(self.doc).encode("utf-8"))
                self.assertEqual(status, 1)
                path.write_bytes(raw)

    def test_project_is_disposable_and_contains_only_one_file(self):
        (self.base/"workspace"/"unexpected.txt").write_bytes(b"fixture")
        status, _ = self.invoke(records.encode(self.doc).encode("utf-8"))
        self.assertEqual(status, 1)

    def test_missing_sample_and_missing_pin(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(app.main(["--input-dir", str(self.base)]), 1)
        (self.base/"lake.pdf").unlink()
        status, _ = self.invoke(records.encode(self.doc).encode("utf-8"))
        self.assertEqual(status, 1)

    def test_unknown_fields_never_become_exported_data(self):
        record = row(self.doc, "clash_tun")
        record["settings"] = "PRIVATE"
        reseal(record)
        status, report = self.invoke(records.encode(self.doc).encode("utf-8"))
        self.assertEqual(status, 1)
        self.assertNotIn("PRIVATE", report)
