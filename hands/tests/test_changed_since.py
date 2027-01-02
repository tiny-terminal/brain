"""Deterministic contract tests for home/tools/changed-since (issue #883)."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "changed-since" / "run.py"
SPEC = importlib.util.spec_from_file_location("changed_since", TOOL)
changed_since = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(changed_since)

T0 = "2026-12-03T06:00:00Z"
T1 = "2026-12-03T08:00:00Z"
T2 = "2026-12-03T12:00:00Z"


class ChangedSinceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = str(Path(self.temp.name) / "state")

    def tearDown(self):
        self.temp.cleanup()

    def call(self, *args, stdin=b"answer\n"):
        output = io.StringIO()
        errors = io.StringIO()
        with mock.patch("sys.stdin", mock.Mock(buffer=io.BytesIO(stdin))):
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                code = changed_since.main(["--state-dir", self.directory, *args])
        payload = json.loads(output.getvalue()) if output.getvalue() else None
        return code, payload, errors.getvalue()

    def read(self, at, text=b"answer\n", gap="2h"):
        code, result, error = self.call("queue", "--min-gap", gap, "--now", at, stdin=text)
        self.assertEqual((code, error), (0, ""))
        return result

    def due(self, at):
        code, result, error = self.call("queue", "--due", "--now", at)
        self.assertEqual(error, "")
        self.assertEqual(code, 0 if result["due"] else 1)
        return result

    def test_identical_output_backs_off_to_twelve_hours(self):
        first = self.read(T0)
        self.assertEqual(first["result"], "changed")
        self.assertEqual(first["next_at"], T1)
        second = self.read(T1)
        self.assertEqual(second["result"], "unchanged")
        self.assertEqual(second["next_at"], T2)
        result = self.read(T2)
        self.assertEqual(result["gap_seconds"], 8 * 3600)
        result = self.read("2026-12-03T20:00:00Z")
        self.assertEqual(result["gap_seconds"], 12 * 3600)
        result = self.read("2026-12-04T08:00:00Z")
        self.assertEqual(result["gap_seconds"], 12 * 3600)

    def test_new_output_resets_the_gap(self):
        self.read(T0)
        self.read(T1)
        result = self.read(T2, b"different answer\n")
        self.assertTrue(result["changed"])
        self.assertEqual(result["gap_seconds"], 2 * 3600)
        self.assertEqual(result["next_at"], "2026-12-03T14:00:00Z")

    def test_due_is_no_before_the_gap_and_yes_after_it(self):
        self.read(T0)
        self.assertFalse(self.due("2026-12-03T07:59:59Z")["due"])
        self.assertTrue(self.due(T1)["due"])

    def test_not_due_exit_status_prevents_a_shell_dispatch_read(self):
        self.call("dispatches", "--min-gap", "2h", "--now", T0)
        environment = dict(os.environ, CHANGED_SINCE_DIR=self.directory)
        script = (
            f'if {sys.executable} {TOOL} dispatches --due --now 2026-12-03T07:00:00Z; '
            'then printf dispatch-read; fi'
        )
        result = subprocess.run(["sh", "-c", script], capture_output=True, env=environment, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(b"dispatch-read", result.stdout)
        self.assertIn(b'"due": false', result.stdout)
        script = (
            f'if {sys.executable} {TOOL} dispatches --due --now {T1}; '
            'then printf dispatch-read; fi'
        )
        result = subprocess.run(["sh", "-c", script], capture_output=True, env=environment, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"dispatch-read", result.stdout)

    def test_missing_and_corrupt_state_are_due(self):
        self.assertTrue(self.due(T0)["due"])
        self.read(T0)
        Path(self.directory, "queue.json").write_text("{cut off", encoding="utf-8")
        result = self.due("2026-12-03T06:01:00Z")
        self.assertTrue(result["due"])
        self.assertEqual(result["reason"], "missing_or_corrupt_state")
        # A corrupt state must not be treated as an unchanged answer either.
        self.assertTrue(self.read(T0)["changed"])

    def test_overflowing_gap_seconds_is_corrupt_state(self):
        self.read(T0)
        path = Path(self.directory, "queue.json")
        state = json.loads(path.read_text())
        for bad in (1e100, 1e309, 10**30):
            state["gap_seconds"] = bad
            path.write_text(json.dumps(state), encoding="utf-8")
            result = self.due("2026-12-03T06:01:00Z")
            self.assertTrue(result["due"])
            self.assertEqual(result["reason"], "missing_or_corrupt_state")
            self.assertTrue(self.read(T0)["changed"])

    def test_out_of_range_offset_time_is_unusable_not_a_crash(self):
        for bad in ("9999-12-31T23:59:59-14:00", "0001-01-01T00:00:00+14:00"):
            self.assertIsNone(changed_since.parse_time(bad))
            code, payload, error = self.call("queue", "--due", "--now", bad)
            self.assertEqual((code, payload), (2, None))
            self.assertIn("bad --now time", error)

    def test_calendar_edge_window_is_refused_not_a_crash(self):
        code, payload, error = self.call("queue", "--min-gap", "2h", "--now", "9999-12-31T23:59:59Z")
        self.assertEqual((code, payload), (2, None))
        self.assertIn("bad --now time", error)
        self.assertFalse(Path(self.directory, "queue.json").exists())
        self.assertFalse(Path(self.directory, "log.jsonl").exists())

        code, payload, error = self.call("stats", "--hours", "48", "--now", "0001-01-01T00:00:00Z")
        self.assertEqual((code, payload), (2, None))
        self.assertIn("bad --now time", error)
        self.assertFalse(Path(self.directory, "log.jsonl").exists())

    def test_stats_calls_are_logged(self):
        self.read(T0)
        self.call("stats", "--hours", "48", "--now", T1)
        lines = Path(self.directory, "log.jsonl").read_text().splitlines()
        kinds = [json.loads(line)["kind"] for line in lines]
        self.assertIn("stats", kinds)
        # Stats entries must not be counted as checks themselves.
        _, result, _ = self.call("stats", "--hours", "48", "--now", T2)
        self.assertEqual(result["checks_made"], 1)
        self.assertEqual(result["due_calls"], 0)

    def test_stats_counts_reads_skips_and_changes(self):
        self.read(T0)
        self.due("2026-12-03T07:00:00Z")
        self.read(T1)
        self.read("2026-12-03T12:30:00Z", text=b"new answer\n")
        self.due("2026-12-03T13:00:00Z")
        code, result, _ = self.call("stats", "--hours", "48", "--now", "2026-12-03T14:00:00Z")
        self.assertEqual(code, 0)
        self.assertEqual(result["checks_made"], 3)
        self.assertEqual(result["skipped"], 2)
        self.assertEqual(result["changed"], 2)
        self.assertEqual(result["unchanged"], 1)
        self.assertEqual(result["due_calls"], 2)

    def test_every_call_is_logged_and_bad_log_lines_do_not_hide_stats(self):
        self.read(T0)
        self.due(T1)
        with Path(self.directory, "log.jsonl").open("a", encoding="utf-8") as handle:
            handle.write("not json\n")
        _, result, _ = self.call("stats", "--hours", "48", "--now", T2)
        self.assertEqual(result["checks_made"], 1)
        self.assertEqual(result["due_calls"], 1)

    def test_a_state_file_nested_too_deeply_reads_as_missing_not_a_traceback(self):
        # A state file nested deeper than this interpreter can parse (json
        # recurses per level) is corrupt state, the same as any other bad
        # state file: due, with the reason named, instead of a RecursionError
        # traceback. The file is built as text: json.dumps itself recurses
        # and would fail before the tool ever saw it. At 40,000 bytes it is
        # inside the 65,536-byte state cap, so the parse is what fails.
        deep = "[" * 20000 + "]" * 20000
        os.makedirs(self.directory, exist_ok=True)
        Path(self.directory, "probe.json").write_text(deep, encoding="utf-8")
        code, result, error = self.call("probe", "--due", "--now", T0)
        self.assertEqual((code, error), (0, ""))
        self.assertTrue(result["due"])
        self.assertEqual(result["reason"], "missing_or_corrupt_state")

    def test_a_log_line_nested_too_deeply_is_skipped_not_a_traceback(self):
        # A log line nested deeper than this interpreter can parse is corrupt
        # data to ignore, the same as a line that is not JSON: stats still
        # counts the good lines instead of crashing with a traceback.
        self.read(T0)
        self.due(T1)
        deep = "[" * 20000 + "]" * 20000
        with Path(self.directory, "log.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(deep + "\n")
        code, result, error = self.call("stats", "--hours", "48", "--now", T2)
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(result["checks_made"], 1)
        self.assertEqual(result["due_calls"], 1)

    def test_duration_parser_uses_real_units_and_rejects_ambiguous_values(self):
        self.assertEqual(changed_since.duration("2h").total_seconds(), 7200)
        self.assertEqual(changed_since.duration("30m").total_seconds(), 1800)
        for value in ("2", "0h", "2d", "-1h"):
            with self.assertRaises(ValueError):
                changed_since.duration(value)

    def test_default_state_is_in_the_box_work_folder(self):
        with mock.patch.dict(os.environ, {"TEENY_CLI": "/h/bin/teeny"}, clear=False):
            self.assertEqual(changed_since.state_dir({}), Path("/h/work/changed-since"))

    def test_real_stdin_pipeline_and_concurrent_writers(self):
        environment = dict(os.environ, CHANGED_SINCE_DIR=self.directory)
        first = subprocess.run([sys.executable, str(TOOL), "queue", "--min-gap", "2h", "--now", T0],
                               input=b"same\n", capture_output=True, env=environment, timeout=10)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertTrue(json.loads(first.stdout)["changed"])
        processes = [subprocess.Popen([sys.executable, str(TOOL), "queue", "--now", T1],
                                      stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.PIPE, env=environment)
                     for _ in range(8)]
        for process in processes:
            _, error = process.communicate(b"same\n", timeout=10)
            self.assertEqual(process.returncode, 0, error)
        state = json.loads(Path(self.directory, "queue.json").read_text())
        self.assertEqual(state["gap_seconds"], 12 * 3600)
        lines = Path(self.directory, "log.jsonl").read_text().splitlines()
        self.assertEqual(len(lines), 9)
        for line in lines:
            self.assertIsInstance(json.loads(line), dict)

    def test_mind_prompt_gates_the_dispatch_read(self):
        text = (REPO / "brain" / "agents" / "mind.md").read_text(encoding="utf-8")
        self.assertIn("$C dispatches --due", text)
        self.assertIn("if python3 -I $C dispatches --due; then", text)
        self.assertIn("dispatches > work/d.json &&", text)
        self.assertNotIn("bin/teeny dispatches |", text)
        self.assertLess(len(text), 9_400)

    def test_mind_prompt_shows_a_failed_dispatch_response(self):
        text = (REPO / "brain" / "agents" / "mind.md").read_text(encoding="utf-8")
        pipeline = next(line for line in text.splitlines() if "dispatches > work/d.json" in line)
        self.assertIn("|| cat work/d.json", pipeline)
        self.assertIn('grep -q \'"ok"\' work/d.json && tee', pipeline)
        self.assertLess(len(text), 9_400)



    def test_stats_skips_invalid_utf8_log_lines_instead_of_failing(self):
        # A single invalid UTF-8 byte in log.jsonl used to abort stats with
        # exit 2 instead of skipping the corrupt line and counting valid rows.
        self.read(T0, b"a\n")
        with Path(self.directory, "log.jsonl").open("ab") as fh:
            fh.write(b"\xff\xfe not utf-8\n")
        code, out, err = self.call("stats", "--hours", "48", "--now", T1)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out["checks_made"], 1)
        self.assertEqual(out["changed"], 1)

    def test_boolean_gap_seconds_in_state_is_treated_as_corrupt(self):
        # In Python bool subclasses int, so gap_seconds: true used to load as a
        # 1-second gap instead of resetting corrupt state to due.
        Path(self.directory).mkdir(parents=True, exist_ok=True)
        Path(self.directory, "queue.json").write_text(json.dumps({
            "hash": "abc", "gap_seconds": True, "last_at": T0, "next_at": "2026-12-04T00:00:00Z",
        }))
        out = self.due(T0)
        self.assertTrue(out["due"])
        self.assertEqual(out["reason"], "missing_or_corrupt_state")


QUOTED_MIND_BLOCKED_RULE = (
    "When something is blocked until a file changes, I record it in notes/blocked.json with "
    '`"watch": {"path": \u2026, "sha256": \u2026}` from `changed-since hash <path>`, and an '
    "`until` 7 days out. At the start of a wake I run `changed-since blocked` and look again "
    "only at entries it reports changed or missing, or whose `until` has passed. "
    "I don't re-check or mention a watched entry it reports unchanged."
)


class ChangedSinceBlockedWatchTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.repo = self.root / "repo"
        self.home = self.root / "home"
        self.state = self.root / "state"
        self.outside = self.root / "outside"
        (self.repo / "home" / "tools" / "sample").mkdir(parents=True)
        (self.home / "notes").mkdir(parents=True)
        self.outside.mkdir(parents=True)
        self.fixture = self.repo / "home" / "tools" / "sample" / "run.py"
        self.fixture.write_bytes(b"print('hello')\n")
        self.home_fixture = self.home / "notes" / "watched.txt"
        self.home_fixture.write_bytes(b"home state\n")
        self.outside_file = self.outside / "secret.txt"
        self.outside_file.write_bytes(b"do not read\n")
        self.blocked_path = self.home / "notes" / "blocked.json"

    def tearDown(self):
        self.temp.cleanup()

    def call(self, *args, state_dir=None):
        output = io.StringIO()
        errors = io.StringIO()
        argv = [
            "--state-dir",
            str(self.state if state_dir is None else state_dir),
            "--repo-dir",
            str(self.repo),
            "--home-dir",
            str(self.home),
            *args,
        ]
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = changed_since.main(argv)
        payload = json.loads(output.getvalue()) if output.getvalue() else None
        return code, payload, errors.getvalue()

    def sha256(self, path):
        import hashlib

        return hashlib.sha256(path.read_bytes()).hexdigest()

    def write_blocked(self, rows):
        self.blocked_path.write_text(json.dumps(rows), encoding="utf-8")

    def test_hash_matches_hashlib_for_repo_and_home_files(self):
        expected_repo = self.sha256(self.fixture)
        code, payload, error = self.call("hash", "home/tools/sample/run.py")
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(payload, {"path": "home/tools/sample/run.py", "sha256": expected_repo})

        expected_home = self.sha256(self.home_fixture)
        code, payload, error = self.call("hash", "state/home/notes/watched.txt")
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(payload, {"path": "state/home/notes/watched.txt", "sha256": expected_home})

        code, payload, error = self.call("hash", "home/tools/sample/missing.py")
        self.assertEqual((code, error), (3, ""))
        self.assertEqual(payload, {"error": "missing", "path": "home/tools/sample/missing.py"})

    def test_untouched_watched_entry_reports_unchanged_and_exits_zero(self):
        repo_sha = self.sha256(self.fixture)
        home_sha = self.sha256(self.home_fixture)
        self.write_blocked([
            {
                "what": "sample live deploy",
                "why": "waiting for deploy",
                "until": "2026-12-10T06:00:00Z",
                "watch": {"path": "home/tools/sample/run.py", "sha256": repo_sha.upper()},
            },
            {
                "what": "home watched file",
                "why": "waiting for update",
                "until": "2026-12-10T06:00:00Z",
                "watch": {"path": "state/home/notes/watched.txt", "sha256": home_sha},
            },
        ])
        before = self.blocked_path.read_text(encoding="utf-8")
        code, payload, error = self.call("blocked", "--now", T0)
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(payload["checked_at"], T0)
        self.assertEqual(payload["unwatched"], 0)
        self.assertEqual(
            payload["entries"],
            [
                {
                    "what": "sample live deploy",
                    "path": "home/tools/sample/run.py",
                    "state": "unchanged",
                    "was": repo_sha,
                    "now": repo_sha,
                },
                {
                    "what": "home watched file",
                    "path": "state/home/notes/watched.txt",
                    "state": "unchanged",
                    "was": home_sha,
                    "now": home_sha,
                },
            ],
        )
        # Read-only on notes/blocked.json, mirrored atomically to blocked-check.json.
        self.assertEqual(self.blocked_path.read_text(encoding="utf-8"), before)
        mirror = json.loads((self.state / "blocked-check.json").read_text(encoding="utf-8"))
        self.assertEqual(mirror, payload)

    def test_editing_watched_file_reports_changed_and_exits_ten(self):
        old_sha = self.sha256(self.fixture)
        self.write_blocked([
            {
                "what": "sample live deploy",
                "why": "waiting for deploy",
                "until": "2026-12-10T06:00:00Z",
                "watch": {"path": "home/tools/sample/run.py", "sha256": old_sha},
            },
        ])
        self.fixture.write_bytes(b"print('updated')\n")
        new_sha = self.sha256(self.fixture)
        code, payload, error = self.call("blocked", "--now", T1)
        self.assertEqual((code, error), (10, ""))
        self.assertEqual(
            payload["entries"],
            [
                {
                    "what": "sample live deploy",
                    "path": "home/tools/sample/run.py",
                    "state": "changed",
                    "was": old_sha,
                    "now": new_sha,
                },
            ],
        )

    def test_deleting_watched_file_reports_missing_and_exits_ten(self):
        old_sha = self.sha256(self.fixture)
        self.write_blocked([
            {
                "what": "sample live deploy",
                "why": "waiting for deploy",
                "until": "2026-12-10T06:00:00Z",
                "watch": {"path": "home/tools/sample/run.py", "sha256": old_sha},
            },
        ])
        self.fixture.unlink()
        code, payload, error = self.call("blocked", "--now", T1)
        self.assertEqual((code, error), (10, ""))
        self.assertEqual(
            payload["entries"],
            [
                {
                    "what": "sample live deploy",
                    "path": "home/tools/sample/run.py",
                    "state": "missing",
                    "was": old_sha,
                    "now": None,
                },
            ],
        )

    def test_unprefixed_repo_watch_does_not_fall_back_to_home_file(self):
        repo_note = self.repo / "notes" / "watched.txt"
        repo_note.parent.mkdir(parents=True, exist_ok=True)
        # Same bytes as self.home_fixture (home/notes/watched.txt)
        repo_note.write_bytes(self.home_fixture.read_bytes())
        old_sha = self.sha256(repo_note)
        self.write_blocked([
            {
                "what": "repo note watch",
                "why": "waiting for checkout file",
                "until": "2026-12-10T06:00:00Z",
                "watch": {"path": "notes/watched.txt", "sha256": old_sha},
            },
        ])
        repo_note.unlink()
        code, payload, error = self.call("blocked", "--now", T1)
        self.assertEqual((code, error), (10, ""))
        self.assertEqual(payload["entries"][0]["state"], "missing")
        self.assertIsNone(payload["entries"][0]["now"])

        code_h, payload_h, error_h = self.call("hash", "notes/watched.txt")
        self.assertEqual((code_h, error_h), (3, ""))
        self.assertEqual(payload_h, {"error": "missing", "path": "notes/watched.txt"})

    def test_entries_without_watch_are_counted_in_unwatched(self):
        repo_sha = self.sha256(self.fixture)
        self.write_blocked([
            {"what": "clock block 1", "why": "cache ttl", "until": "2026-12-04T00:00:00Z"},
            {"what": "clock block 2", "why": "rate limit", "until": "2026-12-04T01:00:00Z"},
            {
                "what": "watched block",
                "why": "waiting on file",
                "until": "2026-12-10T00:00:00Z",
                "watch": {"path": "home/tools/sample/run.py", "sha256": repo_sha},
            },
        ])
        code, payload, error = self.call("blocked", "--now", T0)
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(payload["unwatched"], 2)
        self.assertEqual(len(payload["entries"]), 1)
        self.assertEqual(payload["entries"][0]["state"], "unchanged")

    def test_missing_blocked_json_prints_empty_result_and_exits_zero(self):
        self.assertFalse(self.blocked_path.exists())
        code, payload, error = self.call("blocked", "--now", T0)
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(payload, {"checked_at": T0, "entries": [], "unwatched": 0})
        self.assertEqual(json.loads((self.state / "blocked-check.json").read_text(encoding="utf-8")), payload)

    def test_corrupt_blocked_json_exits_one_and_writes_no_check_file(self):
        for raw in (b"{cut off", b"\xff\xfe", b"{}", b"[123]", b"[" * 20000 + b"]" * 20000):
            with self.subTest(raw=raw[:20]):
                check_file = self.state / "blocked-check.json"
                if check_file.exists():
                    check_file.unlink()
                self.blocked_path.write_bytes(raw)
                code, payload, error = self.call("blocked", "--now", T0)
                self.assertEqual((code, error), (1, ""))
                self.assertEqual(payload, {"error": "blocked_corrupt"})
                self.assertFalse(check_file.exists())

    def test_malformed_watch_fields_are_refused_while_others_are_still_checked(self):
        repo_sha = self.sha256(self.fixture)
        self.write_blocked([
            {"what": "no path", "why": "bad", "until": T2, "watch": {"sha256": repo_sha}},
            {"what": "no sha", "why": "bad", "until": T2, "watch": {"path": "home/tools/sample/run.py"}},
            {"what": "short sha", "why": "bad", "until": T2, "watch": {"path": "home/tools/sample/run.py", "sha256": "abc"}},
            {"what": "nonhex sha", "why": "bad", "until": T2, "watch": {"path": "home/tools/sample/run.py", "sha256": "z" * 64}},
            {"what": "newline sha", "why": "bad", "until": T2, "watch": {"path": "home/tools/sample/run.py", "sha256": repo_sha + "\n"}},
            {"what": "non dict watch", "why": "bad", "until": T2, "watch": "not-an-object"},
            {"what": "valid watched", "why": "ok", "until": T2, "watch": {"path": "home/tools/sample/run.py", "sha256": repo_sha}},
        ])
        code, payload, error = self.call("blocked", "--now", T0)
        self.assertEqual((code, error), (0, ""))
        states = {entry["what"]: entry["state"] for entry in payload["entries"]}
        for bad_name in ("no path", "no sha", "short sha", "nonhex sha", "newline sha", "non dict watch"):
            self.assertEqual(states[bad_name], "refused", bad_name)
        self.assertEqual(states["valid watched"], "unchanged")

    def test_escaping_and_disallowed_paths_are_refused_in_blocked_and_hash(self):
        repo_sha = self.sha256(self.fixture)
        bad_paths = [
            "../outside/secret.txt",
            "home/tools/../../../outside/secret.txt",
            "state/home/../../outside/secret.txt",
            "/etc/passwd",
            str(self.outside_file),
            "C:/Windows/win.ini",
            "home\\tools\\sample\\run.py",
            "home/tools/sample\x00/run.py",
            "home/tools/sample",
            "notes/bad\ud800.txt",
            "a" * 300,
        ]
        symlink_path = self.repo / "escape_link.txt"
        broken_escape = self.repo / "broken_escape_link.txt"
        try:
            os.symlink(self.outside_file, symlink_path)
            os.symlink(self.outside / "does_not_exist.txt", broken_escape)
            bad_paths.extend(["escape_link.txt", "broken_escape_link.txt"])
        except OSError:
            pass

        for bad in bad_paths:
            with self.subTest(hash_path=bad):
                code, payload, error = self.call("hash", bad)
                self.assertEqual((code, error), (2, ""))
                self.assertEqual(payload, {"error": "path_not_allowed"})

        rows = [
            {"what": f"escape-{idx}", "why": "bad", "until": T2, "watch": {"path": bad, "sha256": repo_sha}}
            for idx, bad in enumerate(bad_paths)
        ]
        rows.append({
            "what": "still-checked",
            "why": "ok",
            "until": T2,
            "watch": {"path": "home/tools/sample/run.py", "sha256": repo_sha},
        })
        self.write_blocked(rows)
        code, payload, error = self.call("blocked", "--now", T0)
        self.assertEqual((code, error), (0, ""))
        states = {entry["what"]: entry["state"] for entry in payload["entries"]}
        for idx in range(len(bad_paths)):
            self.assertEqual(states[f"escape-{idx}"], "refused")
        self.assertEqual(states["still-checked"], "unchanged")

    def test_symlink_resolving_outside_allowed_roots_is_refused(self):
        repo_sha = self.sha256(self.fixture)
        real_resolve = Path.resolve

        def fake_resolve(path_obj, *args, **kwargs):
            if path_obj.name == "escape_link.txt":
                return real_resolve(self.outside_file, *args, **kwargs)
            return real_resolve(path_obj, *args, **kwargs)

        self.write_blocked([
            {
                "what": "symlink escape",
                "why": "bad",
                "until": T2,
                "watch": {"path": "escape_link.txt", "sha256": repo_sha},
            },
            {
                "what": "valid watched",
                "why": "ok",
                "until": T2,
                "watch": {"path": "home/tools/sample/run.py", "sha256": repo_sha},
            },
        ])
        with mock.patch.object(Path, "resolve", fake_resolve):
            code, payload, error = self.call("hash", "escape_link.txt")
            self.assertEqual((code, error), (2, ""))
            self.assertEqual(payload, {"error": "path_not_allowed"})

            code, payload, error = self.call("blocked", "--now", T0)
            self.assertEqual((code, error), (0, ""))
            states = {entry["what"]: entry["state"] for entry in payload["entries"]}
            self.assertEqual(states["symlink escape"], "refused")
            self.assertEqual(states["valid watched"], "unchanged")

    def test_unwritable_mirror_still_prints_result_with_mirror_failed_and_entry_exit_code(self):
        repo_sha = self.sha256(self.fixture)
        # Occupy blocked-check.json with a directory so os.replace fails with OSError even as root.
        (self.state / "blocked-check.json").mkdir(parents=True)

        self.write_blocked([
            {
                "what": "unchanged entry",
                "why": "waiting",
                "until": T2,
                "watch": {"path": "home/tools/sample/run.py", "sha256": repo_sha},
            },
        ])
        code, payload, error = self.call("blocked", "--now", T0)
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(payload["mirror"], "failed")
        self.assertEqual(payload["entries"][0]["state"], "unchanged")

        self.fixture.write_bytes(b"changed content\n")
        code, payload, error = self.call("blocked", "--now", T1)
        self.assertEqual((code, error), (10, ""))
        self.assertEqual(payload["mirror"], "failed")
        self.assertEqual(payload["entries"][0]["state"], "changed")

    def test_concurrent_blocked_runs_leave_one_whole_valid_check_file(self):
        repo_sha = self.sha256(self.fixture)
        self.write_blocked([
            {
                "what": "concurrent watch",
                "why": "waiting",
                "until": T2,
                "watch": {"path": "home/tools/sample/run.py", "sha256": repo_sha},
            },
        ])
        env = dict(
            os.environ,
            CHANGED_SINCE_DIR=str(self.state),
            CHANGED_SINCE_REPO_DIR=str(self.repo),
            CHANGED_SINCE_HOME_DIR=str(self.home),
        )
        processes = [
            subprocess.Popen(
                [sys.executable, str(TOOL), "blocked", "--now", f"2026-12-03T06:00:0{i}Z"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
            )
            for i in range(8)
        ]
        seen_times = set()
        for process in processes:
            out, err = process.communicate(timeout=15)
            self.assertEqual(process.returncode, 0, err)
            data = json.loads(out.decode("utf-8"))
            self.assertEqual(data["entries"][0]["state"], "unchanged")
            seen_times.add(data["checked_at"])
        mirror = json.loads((self.state / "blocked-check.json").read_text(encoding="utf-8"))
        self.assertIn(mirror["checked_at"], seen_times)
        self.assertEqual(mirror["entries"][0]["state"], "unchanged")
        self.assertEqual(mirror["unwatched"], 0)
        leftovers = [p.name for p in self.state.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_working_copy_layout_resolves_actual_home_without_home_dir_override(self):
        wc_home = self.root / "wc" / "state" / "home"
        wc_repo = wc_home / "repo"
        (wc_home / "notes").mkdir(parents=True)
        (wc_repo / "home" / "tools" / "sample").mkdir(parents=True)
        watched = wc_home / "notes" / "a.txt"
        watched.write_bytes(b"v1\n")
        expected = self.sha256(watched)
        (wc_home / "notes" / "blocked.json").write_text(
            json.dumps([
                {
                    "what": "working copy watch",
                    "why": "waiting",
                    "until": "2026-12-10T06:00:00Z",
                    "watch": {"path": "state/home/notes/a.txt", "sha256": expected},
                }
            ]),
            encoding="utf-8",
        )
        clean_env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("TEENY_CLI", "CHANGED_SINCE_HOME_DIR", "CHANGED_SINCE_REPO_DIR", "CHANGED_SINCE_BLOCKED_FILE")
        }
        with mock.patch.dict(os.environ, clean_env, clear=True):
            # Live-checkout default still maps <checkout> -> <checkout>/state/home.
            self.assertEqual(
                changed_since.home_dir({"repo-dir": str(self.root / "checkout")}),
                (self.root / "checkout").resolve(strict=False) / "state" / "home",
            )
            self.assertEqual(changed_since.home_dir({"repo-dir": str(wc_repo)}), wc_home.resolve(strict=False))

            out = io.StringIO()
            err = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = changed_since.main([
                    "--state-dir", str(self.state),
                    "--repo-dir", str(wc_repo),
                    "hash", "state/home/notes/a.txt",
                ])
            self.assertEqual((code, err.getvalue()), (0, ""))
            self.assertEqual(json.loads(out.getvalue()), {"path": "state/home/notes/a.txt", "sha256": expected})

            out = io.StringIO()
            err = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = changed_since.main([
                    "--state-dir", str(self.state),
                    "--repo-dir", str(wc_repo),
                    "blocked", "--now", T0,
                ])
            self.assertEqual((code, err.getvalue()), (0, ""))
            self.assertEqual(json.loads(out.getvalue())["entries"][0]["state"], "unchanged")

            watched.write_bytes(b"v2\n")
            out = io.StringIO()
            err = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = changed_since.main([
                    "--state-dir", str(self.state),
                    "--repo-dir", str(wc_repo),
                    "blocked", "--now", T1,
                ])
            self.assertEqual((code, err.getvalue()), (10, ""))
            self.assertEqual(json.loads(out.getvalue())["entries"][0]["state"], "changed")

    def test_mind_prompt_carries_quoted_rule_and_blocked_skill_documents_watch(self):
        mind_text = (REPO / "brain" / "agents" / "mind.md").read_text(encoding="utf-8")
        self.assertIn(QUOTED_MIND_BLOCKED_RULE, mind_text)
        self.assertIn("python3 -I repo/home/tools/changed-since/run.py", mind_text)
        self.assertLess(len(mind_text), 9_400)

        skill_text = (REPO / "brain" / "skills" / "blocked" / "SKILL.md").read_text(encoding="utf-8")
        for needle in (
            '"path": "<path>", "sha256": "<hex>"',
            "python3 -I repo/home/tools/changed-since/run.py hash <path>",
            "python3 -I repo/home/tools/changed-since/run.py blocked",
            "changed-since hash",
            "changed-since blocked",
            "7 days",
            "state/home/",
        ):
            self.assertIn(needle, skill_text)


if __name__ == "__main__":
    unittest.main()
