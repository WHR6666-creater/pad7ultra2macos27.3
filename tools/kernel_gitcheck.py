"""Read-only Git placement audit of 26C62 XNU memory metadata. No generated diffs or patched tree."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))
from tools import kernel_memory as memory, kernel_series as series
from tools.os_records import digest, parse_json, publish, read_bytes
from tools.os_profile import require

OUTPUT = ROOT / "reports/kernel-gitcheck"
GIT_REV = "c8dff95af823bd04181a583c03f3fbb954551c30"
GIT_SOURCE = "1a7c6a46af07d7586fe5f42cc04fd4e83ec99ce28d19dd91259fde3ebd56c811"
GIT_EXE = Path(r"C:\Program Files\Git\cmd\git.exe")
GIT_VERSION = "2.55.0.windows.2"
COUNTER = "bsd/vm/vm_unix.c"
COUNTER_SECTION = "b6fccdeff54a5d9114ea681926ddb0643b15d64433521069c080b1455a4f40f5"
COUNTER_LINES = "ba6c618dbb0593ee6d66937f1c80e32c79b7514f0c6b7deda3f76a861980c6f2"
HEADER = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?")


@dataclass(frozen=True)
class Shape:
    path: str
    line: int
    old_start: int
    old_length: int
    new_start: int
    new_length: int
    leading: int
    trailing: int
    previous_delta: int

    @property
    def net(self):
        return self.new_length - self.old_length

    @property
    def delta_error(self):
        return self.new_start - self.old_start - self.previous_delta


def shapes(body, scope):
    """Separate implementation: count only the first character of each line, never build a postimage."""
    require(body.endswith("\n") and "\r" not in body and "\0" not in body, "shape.format")
    lines = body[:-1].split("\n")
    file = None
    previous = Counter()
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.startswith(("diff ", "--- ")):
            file = None
        if line.startswith("+++ b/"):
            name = line[6:].partition("\t")[0]
            file = name if name in scope else None
        if file is None or not line.startswith("@@"):
            continue
        found = HEADER.fullmatch(line)
        require(found is not None, "shape.header")
        old, a, new, b = [int(x or 1) for x in found.groups()]
        require(0 < old < 2**31 and 0 < new < 2**31 and 0 < a < 8192 and 0 < b < 8192, "shape.range")
        number = i
        end = i
        while end < len(lines) and lines[end][:1] in {" ", "+", "-"}:
            if lines[end].startswith(("--- a/", "+++ b/", "-- ")):
                break
            end += 1
        markers = "".join(row[0] for row in lines[i:end])
        require(a == len(markers) - markers.count("+") and b == len(markers) - markers.count("-")
                and ("+" in markers or "-" in markers), "shape.length")
        yield Shape(file, number, old, a, new, b, len(markers) - len(markers.lstrip(" ")),
                    len(markers) - len(markers.rstrip(" ")), previous[file])
        i = end
        previous[file] += b - a


def first_exact(total, shape, positions):
    """One-based equivalent for interior, non-overlapping, exact text hits only.

    No candidate search or content reconstruction. Inputs are the already-observed exact hits.
    The search starts at the destination hint and prefers a later line on equal distance.
    """
    require(type(total) is int and total >= 0 and shape.old_start > 1 and shape.new_start > 0
            and shape.old_length > 0 and shape.leading > 0 and shape.trailing > 0, "search.scope")
    require(all(type(n) is int and 1 <= n <= total - shape.old_length + 1 for n in positions)
            and len(set(positions)) == len(positions), "search.positions")
    start = min(total + 1, shape.new_start)
    return min(positions, key=lambda pos: (abs(pos - start), -pos), default=None)


def interpret(shape, match):
    """Relate old/new coordinates without treating an offset as a hunk-length error."""
    require(type(match) is int and match > 0 and match - shape.previous_delta > 0, "shape.match")
    return {"declared_old": shape.old_start, "declared_new": shape.new_start,
            "old_count": shape.old_length, "new_count": shape.new_length,
            "prior_net_lines": shape.previous_delta, "new_if_coordinates_consistent": (
                shape.old_start + shape.previous_delta), "strict_delta_error": shape.delta_error,
            "observed_context_start": match, "offset_from_new_hint": match - shape.new_start,
            "implied_preceding_input_shift": match - shape.previous_delta - shape.old_start,
            "leading_context": shape.leading, "trailing_context": shape.trailing}


def route():
    files = ("scripts/unixnu/cli.py", "scripts/unixnu/kernel.py", "scripts/unixnu/patches.py",
             "scripts/unixnu/util.py", "scripts/build-xnu-4k-baseline.sh")
    cli, kernel, patches, util, shell = [
        series.rehearsal("candidate", f).splitlines() for f in files]
    require("order = patches.plan(ctx, modules) if ctx.schema_version == 2 else []" in cli[337]
            and cli[340].strip() == "if args.check:" and cli[342].strip() == "return"
            and cli[345].strip() == "cmd_build(ctx)", "route.release")
    require(kernel[285].strip() == "if ctx.schema_version == 2:"
            and kernel[286].strip() == "env['UNIXNU_PATCH_LIST'] = str(patches.prepare(ctx, modules, env=env))"
            and 'if [ -z "$' + '{UNIXNU_PATCH_LIST:-}" ]; then' == shell[46].strip(), "route.format")
    require(patches[62].strip() == "for path in selected:"
            and patches[64].strip() == "git(work, 'apply', str(path))"
            and util[78].strip() == "return run(['git', '-C', repo, *args], capture=capture)",
            "route.command")
    return {"revision": series.osdelta.PINS["candidate"][1], "schema": 2,
            "release_check_stops_at_plan": True, "ordered_apply_command": "git -C <work> apply <path>",
            "recount_requested": False, "legacy_shell_loop_skipped_with_patch_list": True,
            "evidence_lines": dict(zip(files, ([338, 341, 343, 346], [286, 287], [63, 65], [79], [47])))}


def git_contract():
    lock = parse_json(read_bytes(ROOT / "reports/rehearsal/git-for-windows--git.json"))
    require(lock["resolved_sha"] == GIT_REV and lock["slug"] == "git-for-windows/git"
            and lock["remote_resolved"] is True and lock["local_modifications"] is False, "git.lock")
    root = ROOT / "refs/git-for-windows/git" / GIT_REV
    for name in ("COPYING", "apply.c"):
        path = root / name
        require(path.resolve() == path.absolute(), "git.path")
        data = read_bytes(path)
        oid = hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()
        require(digest(data) == lock["files"][name] and oid == lock["git_blob_ids"][name], "git.source")
    require(digest(data) == GIT_SOURCE, "git.version")
    code = data.decode("utf8").splitlines()
    require(all(mark in code[n-1] for n, mark in {
        118: "state->p_context = UINT_MAX;", 1574: "&fragment->oldpos, &fragment->oldlines",
        1575: "&fragment->newpos, &fragment->newlines", 1882: "if (oldlines || newlines)",
        2870: "match_fragment(state", 2879: "if (i & 1)", 2884: "backwards_lno--;",
        2894: "forwards_lno++;", 3124: "frag->oldpos == 1", 3132: "!trailing",
        3134: "pos = frag->newpos ? (frag->newpos - 1) : 0;",
        3140: "applied_pos = find_pos(", 3147: "leading <= state->p_context",
        3195: "int offset = applied_pos - pos;", 3369: "apply_one_fragment("}.items()), "git.logic")
    return {"source": lock["slug"], "revision": GIT_REV, "apply_c_sha256": GIT_SOURCE,
            "hunk_lengths_checked": True, "interior_lookup_starts_at": "destination_line",
            "equal_distance_preference": "later_line", "default_reduction_of_context": False,
            "inter_hunk_delta_is_a_separate_local_rule": True,
            "applies_only_to_reviewed_source_revision": True}


def review_numbers(strict):
    """Cross-check all 95 lengths and declared starts independently against the pinned text."""
    require(strict["source_checked"] is True and strict["rejected_slots"] == [146]
            and strict["strict_subset_consistent"] is False, "review.baseline")
    scope = set(strict["target_files"])
    require(scope == set(memory.FILES) and tuple(e["slot"] for e in strict["entries"]) ==
            tuple(memory.EXPECTED), "review.scope")
    count, issues, slots = 0, [], {}
    for entry in strict["entries"]:
        number = entry["slot"]
        body = series.rehearsal(entry["role"], entry["path"])
        require(digest(body.encode()) == entry["sha256"], "review.drift")
        sections = list(shapes(body, scope))
        require(len(sections) == len(entry["events"]) == memory.EXPECTED[number][1], "review.count")
        for shape, event in zip(sections, entry["events"]):
            count += 1
            require((shape.path, shape.line, shape.old_start, shape.new_start, shape.net, shape.delta_error) ==
                    tuple(event[key] for key in ("file", "patch_line", "declared_before", "declared_after",
                                                "net_lines", "header_delta_error")), "review.disagreement")
            key = (number, event["hunk"])
            if shape.delta_error:
                issues.append(key)
            if key in ((122, 1), (146, 18), (146, 21), (146, 22)):
                slots[key] = (shape, event)
    require(count == 95 and issues == [(146, 22)], "review.unexpected")
    prior, prior_event = slots[146, 21]
    current, observed = slots[146, 22]
    require(current.path == prior.path and current.previous_delta == prior.net == 13
            and prior_event["shift_from_header"] == 0 and observed["exact_hits"] == 1
            and current.delta_error == -1 and current.leading == current.trailing == 3,
            "review.anomaly")
    match = current.new_start + observed["shift_from_header"]
    require(match > prior.new_start + prior.new_length and match == 2660, "review.position")
    # These calculations take dimensions and the previously measured location only.
    # No exception-path context or code is passed to Git.
    report = interpret(current, match)
    repeat, event = slots[146, 18]
    candidates = event["candidate_lines"]
    # For an interior match, the smallest possible image containing the recorded hits suffices.
    projected = first_exact(max(candidates) + repeat.old_length - 1, repeat, candidates)
    require(projected == repeat.new_start == 1995 and event["state"] == "repeated_at_dual_anchor",
            "review.repeated")
    control, example = slots[122, 1]
    require(control.path == COUNTER and control.leading == control.trailing == 3
            and control.old_length == current.old_length == 6 and example["shift_from_header"] == -92,
            "review.control")
    return {"ordered_slots": len(strict["entries"]), "selected_sections": count, "count_errors": 0,
            "coordinate_disagreements": [{"slot": 146, "hunk": 22, **report}],
            "repeated_context": {"slot": 146, "hunk": 18, "candidate_lines": candidates,
                                 "predicted_first_exact": projected},
            "strict_report_rewritten": False, "slot_146_run_in_git": False,
            "metadata_alone_proves_git_failure": False, "series_applicability": "unverified"}


def counter_control():
    """Read one verbatim, contiguous file section. It contains only counter declarations."""
    raw = series.rehearsal("candidate", series.OS_PATCH + "window-memory-excluded-ranges.patch").encode()
    section = b"".join(raw.splitlines(keepends=True)[23:38])
    require(digest(section) == COUNTER_SECTION, "control.section")
    parsed = list(shapes(section.decode(), (COUNTER,)))
    require(len(parsed) == 1 and parsed[0].new_start == 3456, "control.scope")
    data = series.rehearsal("xnu", COUNTER).encode().splitlines(keepends=True)
    context = data[3363:3369]
    require(digest(b"".join(context)) == COUNTER_LINES and all(line.startswith((b"extern ", b"SYSCTL_", b"\n"))
                for line in context), "control.content")
    require(context == [l[1:] for l in section.splitlines(keepends=True)[5:] if l.startswith(b" ")],
            "control.context")
    return parsed[0], section, context


def invoke(command, folder, env, stdin=b""):
    allowed = (("version", "--build-options"), ("rev-parse", "--is-inside-work-tree"),
               ("apply", "--check", "--verbose", "-"))
    require(command in allowed and (digest(stdin) == COUNTER_SECTION if command == allowed[2]
                                   else not stdin), "git.arguments")
    require(folder.resolve() == folder.absolute() and folder.parent == OUTPUT, "git.folder")
    return subprocess.run([str(GIT_EXE), *command], cwd=folder, env=env, input=stdin,
                          capture_output=True, timeout=15)


def git_environment():
    # Do not discover an ancestor checkout or read host Git options. No clone, index or worktree.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
               GIT_CEILING_DIRECTORIES=str(OUTPUT), GIT_ATTR_NOSYSTEM="1", GIT_OPTIONAL_LOCKS="0",
               GIT_TERMINAL_PROMPT="0", LC_ALL="C", LANG="C")
    return env


def verify_host(folder, env):
    for program, expected in (
            (GIT_EXE, "22fead8244ef3a7225fb800099a4e43eca8bcec0466774917669599c2f19a05a"),
            (GIT_EXE.parent.parent / "mingw64/bin/git.exe",
             "77965c1ffd7d5d0f7d55ddbec10ad540efa61e58f36eae565cde0f36fab8fe53")):
        require(program.resolve() == program.absolute(), "git.path")
        with program.open("rb") as stream:
            require(hashlib.file_digest(stream, "sha256").hexdigest() == expected, "git.program")
    version = invoke(("version", "--build-options"), folder, env)
    lines = version.stdout.decode("utf8").splitlines()
    require(version.returncode == 0 and "git version " + GIT_VERSION in lines
            and "built from commit: " + GIT_REV in lines, "git.build")
    repo = invoke(("rev-parse", "--is-inside-work-tree"), folder, env)
    require(repo.returncode == 128 and b"not a git repository" in repo.stderr, "git.not_isolated")


def observe(check, hint, expected):
    """Read only the status line. No diagnostic source excerpts are retained."""
    require(not check.stdout and b"Checking patch bsd/vm/vm_unix.c..." in check.stderr,
            "control.output")
    if expected is None:
        require(check.returncode == 1 and b"patch does not apply" in check.stderr, "control.rejection")
        return None
    require(check.returncode == 0, "control.acceptance")
    offsets = re.findall(rb"Hunk #1 succeeded at (\d+) \(offset (-?\d+) lines?\)", check.stderr)
    if expected == hint:
        require(not offsets, "control.unexpected_shift")
    else:
        require(len(offsets) == 1 and tuple(map(int, offsets[0])) == (expected, expected - hint),
                "control.search_order")
    return expected - hint


def check_control():
    shape, section, context = counter_control()
    env = git_environment()
    require(OUTPUT.resolve() == OUTPUT.absolute(), "output.path")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    result = []
    with tempfile.TemporaryDirectory(prefix="counter-", dir=OUTPUT) as temp:
        work = Path(temp)
        verify_host(work, env)
        path = work / COUNTER
        path.parent.mkdir(parents=True)
        # Unique placements, equal and unequal duplicate distances, then one missing line.
        cases = ((0,), (-92,), (-8,), (-7,), (-1,), (1,), (-9, 9), (-7, 11), ())
        for offsets in cases:
            target = [b"synthetic placeholder\n"] * 3500
            positions = [shape.new_start + offset for offset in offsets]
            if not positions:
                start = shape.new_start - 1
                target[start:start+6] = [b"synthetic replacement\n", *context[1:]]
            for position in positions:
                target[position-1:position-1+shape.old_length] = context
            expected = first_exact(len(target), shape, positions)
            content = b"".join(target)
            path.write_bytes(content)
            before = path.stat()
            checked = invoke(("apply", "--check", "--verbose", "-"), work, env, section)
            measured = observe(checked, shape.new_start, expected)
            require(path.read_bytes() == content and before.st_mtime_ns == path.stat().st_mtime_ns
                    and set(work.rglob("*")) == {path, path.parent, path.parent.parent}, "control.mutation")
            result.append({"positions_relative_to_hint": list(offsets), "matched_offset": measured,
                           "git_exit_code": checked.returncode, "input_unchanged": True})
    return {"host_git": GIT_VERSION, "revision": GIT_REV, "not_a_repository": True,
            "command": "git apply --check --verbose -", "source_slot": 122,
            "original_section_lines": [24, 38], "original_section_sha256": COUNTER_SECTION,
            "context_file": COUNTER, "context_lines": [3364, 3369], "context_sha256": COUNTER_LINES,
            "temporary_context_removed": not work.exists(), "cases": result,
            "scope": "control_only", "inter_hunk_mismatch_directly_tested": False}


def audit(sources=False, git_check=False):
    status = {"status": "synthetic", "host_git_invoked": False, "patches_written": 0,
              "upstream_scripts_executed": False, "source_checked": False,
              "device_accessed": False, "target_ready": False, "full_plan_tested": False,
              "strict_subset_consistent": None, "slot_146_verified_by_git": False}
    if sources or git_check:
        route_record = route()
        git_record = git_contract()
        strict = memory.audit(True)
        measured = review_numbers(strict)
        status.update(status="source-metadata-reviewed", source_checked=True, build_route=route_record,
                      git_source=git_record, metadata=measured, strict_subset_consistent=False)
        if git_check:
            status.update(status="counter-control-verified", host_git_invoked=True, control=check_control())
    else:
        shape = Shape("example", 1, 50, 6, 62, 11, 3, 3, 13)
        position = first_exact(90, shape, [55])
        require(position == 55 and shape.delta_error == -1, "synthetic.coordinates")
        status["illustration"] = interpret(shape, position)
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", action="store_true", help="Recheck the locked 22 slots and Git source")
    parser.add_argument("--git-check", action="store_true", help="Also run isolated counter-only Git checks")
    parser.add_argument("--require-clean", action="store_true", help="Retain the strict rejection")
    args = parser.parse_args(argv)
    name = "git-check" if args.git_check else "sources" if args.sources else "offline"
    try:
        report = audit(args.sources, args.git_check)
    except (ValueError, OSError, subprocess.SubprocessError, ImportError, KeyError, IndexError, TypeError,
            AttributeError, RuntimeError) as exc:
        reason = str(exc) if type(exc) is ValueError and re.fullmatch("[a-zA-Z0-9_.]+", str(exc)) else "invalid_input"
        report = {"status": "invalid", "reason": reason, "source_checked": False, "target_ready": False,
                  "slot_146_verified_by_git": False}
    note = (f"# Git 行号与片段检查\n\n当前状态为 {report['status']}。未向 Git 提交第 146 项，"
            f"严格审计结论保持原样。详见[说明](../../docs/kernel-gitcheck.md)与[记录]({name}.json)。\n")
    publish(OUTPUT, name, report, note)
    print(name, report["status"], report.get("reason", ""), "target blocked")
    return 2 if report["status"] == "invalid" or args.require_clean else 0


if __name__ == "__main__":
    raise SystemExit(main())
