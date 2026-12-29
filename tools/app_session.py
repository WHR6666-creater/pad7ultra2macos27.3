"""Replay redacted O80 application records locally. No app, device or network operations."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import re
import sys

if __package__:
    from . import acceptance, app_session_assets as assets, os_records as records
else:
    import acceptance
    import app_session_assets as assets
    import os_records as records

need = assets.need
SCHEMA = "jinghu-app-session-v1"
# (binary identity, sample identity, disposable scope). Desktop & CLI have separate binaries.
CASES = {
    "word_zh_input": ("word", "word", "word"),
    "word_save": ("word", "word", "word"),
    "pdf_zoom": ("pdf", "pdf", "pdf"),
    "chatgpt_login": ("chatgpt", None, "chat"),
    "chatgpt_message": ("chatgpt", None, "chat"),
    "codex_cli": ("cli", "workspace", "cli"),
    "codex_desktop": ("desktop", "workspace", "desktop"),
    "computer_use": ("desktop", "workspace", "desktop"),
    "clash_system_proxy": ("clash", None, "proxy"),
    "clash_tun": ("clash", None, "tun"),
}
REQUIRES = {"word_save": "word_zh_input", "chatgpt_message": "chatgpt_login",
            "computer_use": "codex_desktop"}
APPS = sorted({app for app, _, _ in CASES.values()})
NETWORK = {"clash_system_proxy": {"proxy"}, "clash_tun": {"routes", "dns"}}
TARGET = dict(acceptance.TARGET)
DEMO_UNIT = records.digest(b"app-demo-unit")
DEMO_FW = records.digest(b"app-demo-firmware")
HEADER = {"schema", "kind", "target", "protection_policy", "unit_tag", "firmware_sha256",
          "app_sha256", "assets_sha256", "rounds"}
FIELDS = {"case", "binding", "scope_tag", "sample_sha256", "original_after_sha256",
          "before", "during", "after", "events", "log_sha256", "trace_sha256"}


def code(data):
    return records.digest(records.encode(data).encode("utf-8"))


def ident(value):
    need(type(value) is str and re.fullmatch("[0-9a-f]{64}", value) and len(set(value)) > 1, "id")
    return value


def exact(data, fields):
    need(type(data) is dict and set(data) == set(fields), "fields")


def plan(sample):
    edited, fragment = sample["edited_text_sha256"], sample["edit_sha256"]
    project = sample["assets_sha256"]["workspace"]
    # Ordered checkpoints. Null denotes missing observation, not an observed denial.
    # The two None-valued *expected* pairs below must be equal nonempty digests.
    return {
        "word_zh_input": dict(disposable_copy=True, page=1, composition=True,
                              candidate_selected=True, committed=True, punctuation=True,
                              paragraph_edit=True, caret_correct=True, fragment=fragment, text=edited),
        "word_save": dict(open_text=edited, page_count_before=3, page_anchors_before=True,
                          expected_fonts_before=True, saved=True, saved_bytes=None, closed=True,
                          reopened=True, reopened_bytes=None, reopened_text=edited, page_count_after=3,
                          page_anchors_after=True, expected_fonts_after=True, charts_retained=True,
                          disposable_copy_closed=True),
        "pdf_zoom": dict(initial_page=1, initial_percent=100, zoom_first=150, zoom_second=200,
                         continuous_zoom=True, text_sharp=True, chart_visible=True, next_page=2,
                         last_page=3, previous_page=2, return_page=1, restored_percent=100,
                         same_anchor=True, text_and_chart_intact=True),
        "chatgpt_login": dict(isolated_profile=True, explicit_consent=True, login=True, quit=True,
                              restarted=True, same_session=True, profile_restored=True),
        "chatgpt_message": dict(authorized_session=True, synthetic_only=True, sent=True,
                                sent_tag=None, received=True, reply_to_tag=None, content_retained=False,
                                temporary_history_cleared=True, profile_restored=True),
        "codex_cli": dict(isolated_copy=True, worktree=project, sample_read=True, local_result_matches=True,
                          exit_code=0, outside_scope=False, worktree_after=project, cleaned_up=True),
        "codex_desktop": dict(isolated_copy=True, project_open=True, visible_file=project,
                              task_view=True, task_bound_to_project=True, outside_scope=False,
                              restored_file=project, view_restored=True),
        "computer_use": dict(denied_before=True, scope_visible=True, consent_explicit=True,
                             consent_granted=True, limited_to_copy=True, authorized_read=project,
                             outside_scope=False, revoked=True, attempted_after_revoke=True,
                             denied_after_revoke=True, file_after=project, setting_restored=True),
        "clash_system_proxy": dict(consent=True, tun_off=True, enabled=True, proxy_effective=True,
                                   expected_traffic=True, tun_still_off=True, disabled=True,
                                   proxy_recovered=True, routes_recovered=True, dns_recovered=True),
        "clash_tun": dict(consent=True, system_proxy_off=True, enabled=True, tunnel_effective=True,
                          route_verified=True, dns_verified=True, system_proxy_still_off=True,
                          disabled=True, routes_recovered=True, dns_recovered=True, proxy_recovered=True),
    }


def template():
    return {"schema": SCHEMA, "kind": "template", "target": TARGET.copy(),
            "protection_policy": "oem_unchanged", "unit_tag": None, "firmware_sha256": None,
            "app_sha256": dict.fromkeys(APPS), "assets_sha256": dict(assets.HASH), "rounds": []}


def binding(doc, batch, name):
    app, key, _ = CASES[name]
    return code({"schema": SCHEMA, "kind": doc["kind"], "case": name, "target": doc["target"],
                 "unit_tag": doc["unit_tag"], "firmware_sha256": doc["firmware_sha256"],
                 "app_sha256": doc["app_sha256"][app], "round_id": batch["round_id"],
                 "at_utc": batch["at_utc"], "sample_sha256": assets.HASH.get(key)})


def trace(row):
    return code({k: v for k, v in row.items() if k != "trace_sha256"})


def state_keys(name):
    if name in NETWORK:
        return ("proxy", "routes", "dns")
    if name == "computer_use":
        return ("permission", "view")
    return ("environment",)


def restore(row):
    name = row["case"]
    keys = state_keys(name)
    for position in ("before", "during", "after"):
        state = row[position]
        exact(state, keys if position != "during" or name in NETWORK else ())
        for tag in state.values():
            ident(tag)
        need(len(set(state.values())) == len(state), "state.ambiguous")
    problems = set()
    if row["before"] != row["after"]:
        problems.add("state_not_restored")
    if name in NETWORK:
        changes = {key for key in keys if row["before"][key] != row["during"][key]}
        if changes != NETWORK[name] or any(row['during'][key] in row['before'].values() for key in changes):
            problems.add("network_scope_or_effect")
    return problems


def checkpoints(row, expected, last):
    events = row["events"]
    need(type(events) is list and len(events) <= 64, "events")
    values, issues = {}, set()
    for event in events:
        exact(event, ("at_ms", "check", "value"))
        at, key, value = event["at_ms"], event["check"], event["value"]
        need(type(at) is int and last < at <= 21_600_000, "time.sequence")
        last = at
        need(type(key) is str and key in expected and key not in values, "event.name")
        values[key] = value
        ref = expected[key]
        if value is None:
            issues.add("incomplete")
        elif ref is None:
            ident(value)
        else:
            if type(ref) is str:
                ident(value)
            else:
                need(type(value) is type(ref) and (type(value) is bool or -32768 <= value <= 32767),
                     "event.value")
            if ref != value:
                issues.add("failed."+key)
    if list(values) != list(expected):
        issues.add("incomplete_or_reordered")
    if row["case"] == "word_save":
        if (not values.get("saved_bytes") or values["saved_bytes"] == assets.HASH["word"]
                or values["saved_bytes"] != values.get("reopened_bytes")):
            issues.add("wrong_saved_copy")
    if row["case"] == "chatgpt_message":
        if not values.get("sent_tag") or values["sent_tag"] != values.get("reply_to_tag"):
            issues.add("unlinked_reply")
    return last, issues, values


def clock(value):
    need(type(value) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",
                                             value), "time.utc")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")


def replay(doc, folder=assets.FIXTURES):
    sample = assets.audit(folder)
    specs = plan(sample)
    exact(doc, HEADER)
    kind = doc["kind"]
    need(doc["schema"] == SCHEMA and kind in ("synthetic", "observation", "template"), "header")
    need(doc["target"] == TARGET and code(doc["target"]) == code(TARGET)
         and doc["protection_policy"] == "oem_unchanged", "target")
    need(doc["assets_sha256"] == sample["assets_sha256"], "samples")
    batches = doc["rounds"]
    if kind == "template":
        need(code(doc) == code(template()), "template")
    else:
        need(type(batches) is list and 1 <= len(batches) <= 16, "rounds")
        ident(doc["unit_tag"])
        ident(doc["firmware_sha256"])
        exact(doc["app_sha256"], APPS)
        for value in doc["app_sha256"].values():
            ident(value)
        need(len(set(doc["app_sha256"].values())) == len(APPS), "app.identity")
        if kind == "observation":
            need(doc["unit_tag"] != DEMO_UNIT and doc["firmware_sha256"] != DEMO_FW
                 and all(doc["app_sha256"][a] != code(["demo-app", a]) for a in APPS), "demo.identity")
    demo_tags = set()
    if kind == "observation":
        for i in (1, 2):
            demo_tags.add(code(["demo-round", i]))
            for name, (_, _, group) in CASES.items():
                demo_tags.update((code(["demo-log", i, name]), code(["demo-scope", i, group]),
                                  code(["demo-pair", i, name])))
    logs, rounds, scopes, replies = set(), set(), set(), set()
    problems = {name: set() for name in CASES}
    counts = dict.fromkeys(CASES, 0)
    last_end = None
    projection = []
    for batch in batches:
        exact(batch, ("round_id", "at_utc", "cases"))
        round_id = ident(batch["round_id"])
        need(round_id not in demo_tags, "demo.round")
        start = clock(batch["at_utc"])
        need(round_id not in rounds and (last_end is None or start > last_end), "round.reused")
        rounds.add(round_id)
        rows = batch["cases"]
        need(type(rows) is list and 1 <= len(rows) <= len(CASES), "round.cases")
        scopes_here, status, last, prior_state = {}, {}, -1, {}
        for row in rows:
            exact(row, FIELDS)
            name = row["case"]
            need(type(name) is str and name in CASES and name not in status, "case")
            _, sample_key, group = CASES[name]
            need(row["binding"] == binding(doc, batch, name) and row["trace_sha256"] == trace(row),
                 "binding")
            log = ident(row["log_sha256"])
            need(log not in logs, "log.reused")
            logs.add(log)
            tag = ident(row["scope_tag"])
            need(tag not in demo_tags and log not in demo_tags, "demo.record")
            if group not in scopes_here:
                need(tag not in scopes, "scope.reused")
                scopes_here[group] = tag
                scopes.add(tag)
            need(scopes_here[group] == tag, "scope.mismatch")
            need(row["sample_sha256"] == assets.HASH.get(sample_key), "sample.wrong_copy")
            if sample_key is not None:
                ident(row["original_after_sha256"])
            else:
                need(row["original_after_sha256"] is None, "sample.unexpected")
            last, issues, values = checkpoints(row, specs[name], last)
            issues.update(restore(row))
            if row["original_after_sha256"] != row["sample_sha256"]:
                issues.add("original_changed")
            need(not any(type(v) is str and v in demo_tags for v in values.values()), "demo.value")
            # The two Clash checks observe a single baseline. Reusing a broken state as
            # a fresh baseline cannot turn a failed recovery into a clean second test.
            sequence = ("net" if name in NETWORK else group, state_keys(name))
            if sequence in prior_state:
                before, after = prior_state[sequence]
                if row["before"] != before or row["before"] != after:
                    issues.add("baseline_discontinuity")
            prior_state[sequence] = (row["before"], row["after"])
            if name == "chatgpt_message" and values.get("sent_tag"):
                need(values["sent_tag"] not in replies, "message.reused")
                replies.add(values["sent_tag"])
            if name in REQUIRES and not status.get(REQUIRES[name]):
                issues.add("prerequisite")
            status[name] = not issues
            problems[name].update(issues)
            counts[name] += int(not issues)
            projection.append({"case": name, "observed": "not_met" if issues else "met", "repetitions": 1,
                               "at_utc": batch["at_utc"], "log_sha256": log,
                               "firmware_sha256": doc["firmware_sha256"]})
        last_end = start + timedelta(milliseconds=max(0, last))
        for name in CASES.keys() - status.keys():
            problems[name].add("missing_case")
    # Verify correspondence only. Never export or merge observation rows into acceptance.py.
    original = acceptance.template()
    if kind != "template":
        original.update(kind=kind, observations=projection, power=[])
    gate = acceptance.validate(original)
    need(len(gate["cases"]) == 33 and set(CASES) <= set(acceptance.CASES)
         and gate["status"] == "blocked" and gate["device_verified"] is False, "acceptance")
    output = []
    for name in CASES:
        if counts[name] < 2:
            problems[name].add("repeat_required")
        output.append({"case": name, "consistent_rounds": counts[name], "issues": sorted(problems[name]),
                       "consistent": not problems[name], "device_verified": False})
    return {"schema": SCHEMA, "kind": kind, "target": TARGET.copy(), "status": "blocked",
            "device_verified": False, "device_result": None, "legacy_cases": len(gate["cases"]),
            "sample": sample, "rounds": len(batches), "cases": output,
            "all_consistent": all(c["consistent"] for c in output),
            "gate": "manual_review_required" if kind == "observation" else "no_device_evidence"}


def synthetic():
    sample = assets.audit()
    specs = plan(sample)
    doc = template()
    doc.update(kind="synthetic", unit_tag=DEMO_UNIT, firmware_sha256=DEMO_FW,
               app_sha256={a: code(["demo-app", a]) for a in APPS})
    for i in (1, 2):
        batch = {"round_id": code(["demo-round", i]), "at_utc": f"2000-01-0{i}T00:00:00Z", "cases": []}
        tick = 0
        for name, (_, key, group) in CASES.items():
            baseline = {k: code(["demo-baseline", i, "net" if name in NETWORK else group, k])
                        for k in state_keys(name)}
            active = {}
            if name in NETWORK:
                active = {k: code(["demo-active", i, group, k]) if k in NETWORK[name] else v
                          for k, v in baseline.items()}
            row = {"case": name, "sample_sha256": assets.HASH.get(key),
                   "original_after_sha256": assets.HASH.get(key), "binding": binding(doc, batch, name),
                   "scope_tag": code(["demo-scope", i, group]), "before": baseline,
                   "during": active, "after": dict(baseline), "events": [],
                   "log_sha256": code(["demo-log", i, name])}
            for check, wanted in specs[name].items():
                tick += 100
                value = code(["demo-pair", i, name]) if wanted is None else wanted
                row["events"].append({"at_ms": tick, "check": check, "value": value})
            row["trace_sha256"] = trace(row)
            batch["cases"].append(row)
        doc["rounds"].append(batch)
    return doc


def observation(folder, expected):
    ident(expected)
    raw = assets.read_local(folder, "app-session.json")
    need(records.digest(raw) == expected, "input.digest")
    doc = records.parse_json(raw)
    need(doc.get("kind") == "observation", "input.kind")
    return replay(doc, folder)


def render(data):
    lines = ["# 日常应用离线回放", "",
             "这是两轮自造记录。主机仅核对固定样本和事件关系，实机结果为空。"
             "未打开应用、登录、发送消息、授权或切换网络设置。", "",
             "| 检查项 | 对应的原验收标准 | 一致的合成轮次 | 实机状态 |",
             "| --- | --- | ---: | --- |"]
    for row in data["cases"]:
        lines.append(f"| {row['case']} | {acceptance.CASES[row['case']]} | "
                     f"{row['consistent_rounds']} | 待核 |")
    lines += ["", "## 自编样本", "",
              "三页中文 DOCX 使用两个显式分页标志，三页 PDF 含嵌入的中文字体和三幅图。"
              "示例工作区只有一份纯文本。", "", "| 样本 | SHA-256 |", "| --- | --- |"]
    for key, value in data["sample"]["assets_sha256"].items():
        name = assets.ASSETS[key]
        lines.append(f"| [{name}](../../fixtures/app-session/{name}) | {value} |")
    return "\n".join([*lines, "", "操作限制和数据定义见[核对说明](../../docs/app-session.md)。", ""])


def examples():
    """Publish only deterministic samples. No path or material from an observation is accepted."""
    doc = synthetic()
    output = replay(doc)
    need(output["all_consistent"] and output["kind"] == "synthetic", "demo")
    for name, obj in (("template.json", template()), ("synthetic.json", doc)):
        path = assets.FIXTURES/name
        need(not path.is_symlink(), "output")
        path.write_bytes(records.encode(obj).encode("utf-8"))
    dest = assets.ROOT/"reports/app-session"
    records.publish(dest, "summary", output, render(output))
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group(required=True)
    flags.add_argument("--check-assets", action="store_true")
    flags.add_argument("--demo", action="store_true")
    flags.add_argument("--make-examples", action="store_true")
    flags.add_argument("--input-dir")
    parser.add_argument("--sha256")
    args = parser.parse_args(argv)
    try:
        if args.input_dir is not None:
            need(bool(args.input_dir) and args.sha256 is not None, "input")
            report = observation(args.input_dir, args.sha256)
            # A locally consistent envelope is never equivalent to authorizing device use.
            exitcode = 2
        else:
            need(args.sha256 is None, "input")
            if args.check_assets:
                report = {"kind": "assets", "sample": assets.audit(), "device_verified": False}
            else:
                report = examples() if args.make_examples else replay(synthetic())
                need(report["all_consistent"] and not report["device_verified"], "demo")
            exitcode = 0
    except (ValueError, OSError, OverflowError, RecursionError, UnicodeError):
        report = {"status": "blocked", "device_verified": False, "device_result": None,
                  "error": "invalid_input_or_sample"}
        exitcode = 1
    # Do not print local paths, digests of private logs, arbitrary values, or exception messages.
    sys.stdout.write(records.encode(report))
    return exitcode


if __name__ == "__main__":
    raise SystemExit(main())
