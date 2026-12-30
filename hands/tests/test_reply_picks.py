"""Tests for home/tools/reply-picks/run.py (issue #3913)."""
from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
import stat
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "reply-picks" / "run.py"

spec = importlib.util.spec_from_file_location("reply_picks", TOOL)
rp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rp)

NOW = dt.datetime(2026, 12, 23, 12, 0, tzinfo=dt.timezone.utc)


class ReplyPicksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        (self.home / "bin").mkdir(parents=True)
        self.cli = self.home / "bin" / "teeny"
        self._saved = {
            k: os.environ.get(k)
            for k in ("TEENY_CLI", "X_REPLY_COLD_AFTER", "X_REPLY_COLD_DAYS")
        }
        os.environ["TEENY_CLI"] = str(self.cli)
        os.environ.pop("X_REPLY_COLD_AFTER", None)
        os.environ.pop("X_REPLY_COLD_DAYS", None)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    @property
    def picks_file(self) -> Path:
        return self.home / "work" / "reply-picks.json"

    def write_pulse_cli(self, payload: object, exit_code: int = 0, sleep_secs: int = 0):
        body = payload if isinstance(payload, str) else json.dumps(payload)
        script = "#!/bin/sh\n"
        if sleep_secs:
            script += f"sleep {sleep_secs}\n"
        script += f"cat <<'EOF'\n{body}\nEOF\nexit {exit_code}\n"
        self.cli.write_text(script, encoding="utf-8")
        self.cli.chmod(self.cli.stat().st_mode | stat.S_IXUSR)

    def run_tool(self, *argv, now: dt.datetime = NOW):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = rp.main(list(argv), now=now)
        text = out.getvalue().strip()
        return code, (json.loads(text) if text else None), err.getvalue()

    def test_warm_author_answered_2_of_3_gets_rate_0_667_and_tie_break(self):
        self.write_pulse_cli({
            "status": "ok",
            "outcomes": {
                "x": {
                    "replies": [
                        {"author": "alice", "answered": True, "at": "2026-12-22T10:00:00Z"},
                        {"author": "alice", "answered": True, "at": "2026-12-21T10:00:00Z"},
                        {"author": "alice", "answered": False, "at": "2026-12-20T10:00:00Z"},
                        {"author": "bob", "answered": True, "at": "2026-12-22T11:00:00Z"},
                        {"author": "carol", "answered": True, "at": "2026-12-22T09:00:00Z"},
                        {"author": "carol", "answered": True, "at": "2026-12-21T09:00:00Z"},
                    ]
                }
            },
        })
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(out["window_days"], 14)
        self.assertEqual(out["cold_after"], 2)
        self.assertEqual(out["replies_seen"], 6)
        self.assertEqual(
            out["warm"],
            [
                {"author": "carol", "replied": 2, "answered": 2, "rate": 1.0},
                {"author": "bob", "replied": 1, "answered": 1, "rate": 1.0},
                {"author": "alice", "replied": 3, "answered": 2, "rate": 0.667},
            ],
        )
        self.assertEqual(out["cold"], [])
        self.assertEqual(json.loads(self.picks_file.read_text(encoding="utf-8")), out)

    def test_cold_author_with_2_replies_0_answers_and_env_override(self):
        self.write_pulse_cli({
            "status": "ok",
            "replies": [
                {"author": "silent-two", "answered": False, "at": "2026-12-22T10:00:00Z"},
                {"author": "silent-two", "answered": False, "at": "2026-12-21T10:00:00Z"},
            ],
        })
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0)
        self.assertEqual(out["cold"], ["silent-two"])
        self.assertEqual(out["warm"], [])

        os.environ["X_REPLY_COLD_AFTER"] = "3"
        code2, out2, _ = self.run_tool()
        self.assertEqual(code2, 0)
        self.assertEqual(out2["cold_after"], 3)
        self.assertEqual(out2["cold"], [])

    def test_author_with_fewer_replies_than_cold_after_and_0_answers_in_neither_list(self):
        self.write_pulse_cli({
            "status": "ok",
            "replies": [
                {"author": "once-only", "answered": False, "at": "2026-12-22T10:00:00Z"},
            ],
        })
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0)
        self.assertEqual(out["replies_seen"], 1)
        self.assertEqual(out["warm"], [])
        self.assertEqual(out["cold"], [])

    def test_replies_older_than_window_are_ignored(self):
        self.write_pulse_cli({
            "status": "ok",
            "replies": [
                {"author": "old-cold", "answered": False, "at": "2026-12-01T00:00:00Z"},
                {"author": "old-cold", "answered": False, "at": "2026-12-02T00:00:00Z"},
                {"author": "recent-warm", "answered": True, "at": "2026-12-22T00:00:00Z"},
            ],
        })
        code, out, _ = self.run_tool("--days", "7")
        self.assertEqual(code, 0)
        self.assertEqual(out["window_days"], 7)
        self.assertEqual(out["replies_seen"], 1)
        self.assertEqual(out["cold"], [])
        self.assertEqual([w["author"] for w in out["warm"]], ["recent-warm"])

    def test_pulse_failure_or_timeout_exits_3_and_keeps_previous_file(self):
        self.picks_file.parent.mkdir(parents=True, exist_ok=True)
        previous = {"generated_at": "2026-12-23T00:00:00Z", "warm": [], "cold": ["keep-me"]}
        self.picks_file.write_text(json.dumps(previous), encoding="utf-8")

        self.write_pulse_cli("broken", exit_code=1)
        code, out, _ = self.run_tool()
        self.assertEqual(code, 3)
        self.assertIsNone(out)
        self.assertEqual(json.loads(self.picks_file.read_text(encoding="utf-8")), previous)

        old_timeout = rp.CALL_TIMEOUT_SECS
        rp.CALL_TIMEOUT_SECS = 1
        self.addCleanup(setattr, rp, "CALL_TIMEOUT_SECS", old_timeout)
        self.write_pulse_cli({"status": "ok"}, exit_code=0, sleep_secs=4)
        code2, out2, _ = self.run_tool()
        self.assertEqual(code2, 3)
        self.assertIsNone(out2)
        self.assertEqual(json.loads(self.picks_file.read_text(encoding="utf-8")), previous)

    def test_pulse_replies_without_answered_signal_exits_4_and_keeps_old_file(self):
        self.picks_file.parent.mkdir(parents=True, exist_ok=True)
        previous = {"generated_at": "2026-12-23T00:00:00Z", "warm": [], "cold": ["keep-me"]}
        self.picks_file.write_text(json.dumps(previous), encoding="utf-8")

        for payload in (
            {"status": "ok", "replies": [{"author": "a1", "at": "2026-12-22T10:00:00Z"}]},
            {"status": "ok", "outcomes": {"x": {"replies": {"made": 3, "answered_back": 1, "no_answer": 2}}}},
        ):
            with self.subTest(payload=payload):
                self.write_pulse_cli(payload)
                code, out, err = self.run_tool()
                self.assertEqual(code, 4)
                self.assertIsNone(out)
                self.assertEqual(json.loads(err.strip()), {"error": "no answered field"})
                self.assertEqual(json.loads(self.picks_file.read_text(encoding="utf-8")), previous)

    def test_malformed_env_thresholds_fall_back_to_defaults_with_one_stderr_line_each(self):
        self.write_pulse_cli({"status": "ok", "replies": []})
        os.environ["X_REPLY_COLD_AFTER"] = "not-a-number"
        os.environ["X_REPLY_COLD_DAYS"] = "0"
        code, out, err = self.run_tool()
        self.assertEqual(code, 0)
        self.assertEqual(out["cold_after"], 2)
        self.assertEqual(out["window_days"], 14)
        self.assertEqual(len(err.strip().splitlines()), 2)

    def test_overlapping_runs_write_atomically_so_later_write_wins(self):
        self.write_pulse_cli({
            "status": "ok",
            "replies": [{"author": "a1", "answered": True, "at": "2026-12-22T10:00:00Z"}],
        })
        t1 = dt.datetime(2026, 12, 23, 6, 0, tzinfo=dt.timezone.utc)
        t2 = dt.datetime(2026, 12, 23, 12, 0, tzinfo=dt.timezone.utc)
        self.run_tool(now=t1)
        self.run_tool(now=t2)
        saved = json.loads(self.picks_file.read_text(encoding="utf-8"))
        self.assertEqual(saved["generated_at"], "2026-12-23T12:00:00Z")
        self.assertEqual(list(self.picks_file.parent.glob(".reply-picks-*")), [])

    def test_window_with_no_replies_writes_empty_lists_and_exits_0(self):
        for payload in (
            {"status": "ok", "outcomes": {}},
            {"status": "ok", "outcomes": {"x": {"replies": {"made": 0, "answered_back": 0, "no_answer": 0}}}},
            {"status": "ok", "replies": []},
        ):
            with self.subTest(payload=payload):
                self.write_pulse_cli(payload)
                code, out, _ = self.run_tool()
                self.assertEqual(code, 0)
                self.assertEqual(out["replies_seen"], 0)
                self.assertEqual(out["warm"], [])
                self.assertEqual(out["cold"], [])

    def test_bad_cli_arguments_exit_2(self):
        for argv in (["--days"], ["--days", "0"], ["--days", "-2"], ["--days", "abc"], ["--bogus"], ["days=0"]):
            with self.subTest(argv=argv):
                code, out, err = self.run_tool(*argv)
                self.assertEqual(code, 2)
                self.assertIsNone(out)
                self.assertIn("usage:", err)

    def test_cron_job_and_mind_prompt_line_exist_exactly(self):
        jobs = tomllib.loads((REPO / "brain" / "cron.toml").read_text(encoding="utf-8"))["jobs"]
        job = jobs["reply-picks"]
        self.assertEqual(job["schedule"], "40 */6 * * *")
        self.assertEqual(job["command"], "bin/box reply-picks")
        self.assertEqual(job.get("enabled", True), True)

        mind = (REPO / "brain" / "agents" / "mind.md").read_text(encoding="utf-8")
        expected = (
            "Before I claim a reply in someone else's thread, I read `work/reply-picks.json`: "
            "I never claim one from an author in `cold`, and between two close targets I take "
            "the one higher in `warm`; a missing or day-old file counts as empty lists."
        )
        self.assertIn(expected, mind)


if __name__ == "__main__":
    unittest.main()
