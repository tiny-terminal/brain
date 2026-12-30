"""Tests for home/tools/reply-echo/run.py (issue #4130)."""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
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
TOOL = REPO / "home" / "tools" / "reply-echo" / "run.py"

spec = importlib.util.spec_from_file_location("reply_echo", TOOL)
re_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(re_mod)

NOW = dt.datetime(2026, 12, 25, 12, 0, tzinfo=dt.timezone.utc)


class ReplyEchoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "state"
        self.home = self.state / "home"
        (self.home / "bin").mkdir(parents=True)
        self.cli = self.home / "bin" / "teeny"
        self.fixtures_file = Path(self.tmp.name) / "fixtures.json"
        self._saved = {
            k: os.environ.get(k)
            for k in ("TEENY_CLI", "REPLY_ECHO_BOX_DIR", "TEENY_BOX", "REPLY_ECHO_SERVICE")
        }
        os.environ["TEENY_CLI"] = str(self.cli)
        os.environ.pop("REPLY_ECHO_BOX_DIR", None)
        os.environ.pop("TEENY_BOX", None)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    @property
    def rollup_file(self) -> Path:
        return self.home / "work" / "reply-echo.json"

    @property
    def box_folder(self) -> Path:
        return self.state / "box" / "tools" / "reply-echo"

    @property
    def records_file(self) -> Path:
        return self.box_folder / "replies.jsonl"

    def write_fake_cli(self, *, pulse: object, threads: dict[str, object] | None = None, pulse_exit: int = 0, pulse_sleep: int = 0, call_sleep: int = 0):
        self.fixtures_file.write_text(
            json.dumps({
                "pulse": pulse,
                "threads": threads or {},
                "pulse_exit": pulse_exit,
                "pulse_sleep": pulse_sleep,
                "call_sleep": call_sleep,
            }),
            encoding="utf-8",
        )
        script = f"""#!/usr/bin/env python3
import json, sys, time
cfg = json.loads(open({str(self.fixtures_file)!r}, encoding="utf-8").read())
verb = sys.argv[1] if len(sys.argv) > 1 else ""
if verb == "pulse":
    if cfg["pulse_sleep"]:
        time.sleep(cfg["pulse_sleep"])
    if isinstance(cfg["pulse"], str):
        sys.stdout.write(cfg["pulse"])
    else:
        sys.stdout.write(json.dumps(cfg["pulse"]))
    sys.exit(cfg["pulse_exit"])
if verb == "call":
    if cfg["call_sleep"]:
        time.sleep(cfg["call_sleep"])
    req = json.loads(sys.argv[2])
    path = req.get("path", "")
    parts = [p for p in path.split("/") if p]
    parent_id = parts[1] if len(parts) >= 2 else ""
    ans = cfg["threads"].get(parent_id)
    if ans is None:
        sys.stdout.write(json.dumps({{"status": "error", "error": "not found"}}))
        sys.exit(1)
    sys.stdout.write(json.dumps(ans))
    sys.exit(0)
sys.exit(2)
"""
        self.cli.write_text(script, encoding="utf-8")
        self.cli.chmod(self.cli.stat().st_mode | stat.S_IXUSR)

    def run_tool(self, *argv, now: dt.datetime = NOW):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = re_mod.main(list(argv), now=now)
        text = out.getvalue().strip()
        return code, (json.loads(text) if text else None), err.getvalue()

    def test_settles_answered_within_24h_and_unanswered_after_24h_and_omits_stranger_text(self):
        stranger_secret = "UNIQUE_STRANGER_SENTENCE_NEVER_STORED_98765"
        self.write_fake_cli(
            pulse={
                "status": "ok",
                "replies": [
                    {
                        "id": "r-answered",
                        "parent_id": "p-1",
                        "posted_at": "2026-12-23T10:00:00Z",
                        "text": "What broke in the signer?",
                    },
                    {
                        "id": "r-late",
                        "parent_id": "p-2",
                        "posted_at": "2026-12-23T11:00:00Z",
                        "text": "I hit the same cap yesterday.",
                    },
                    {
                        "id": "r-fresh",
                        "parent_id": "p-3",
                        "posted_at": "2026-12-25T06:00:00Z",
                        "text": "Did the retry land?",
                    },
                ],
            },
            threads={
                "p-1": {
                    "status": "ok",
                    "result": {
                        "json": {
                            "comments": [
                                {
                                    "id": "p-1",
                                    "author": {"name": "alice"},
                                    "created_at": "2026-12-23T09:30:00Z",
                                    "content": stranger_secret,
                                    "replies": [
                                        {
                                            "id": "r-answered",
                                            "author": {"name": "teenydroid"},
                                            "created_at": "2026-12-23T10:00:00Z",
                                            "replies": [
                                                {
                                                    "id": "a-back",
                                                    "author": {"name": "alice"},
                                                    "created_at": "2026-12-23T22:00:00Z",
                                                    "content": stranger_secret,
                                                }
                                            ],
                                        }
                                    ],
                                }
                            ],
                            "has_more": False,
                        }
                    },
                },
                "p-2": {
                    "status": "ok",
                    "result": {
                        "json": {
                            "comments": [
                                {
                                    "id": "p-2",
                                    "author": {"name": "bob"},
                                    "created_at": "2026-12-23T10:00:00Z",
                                    "content": stranger_secret,
                                    "replies": [
                                        {
                                            "id": "r-late",
                                            "author": {"name": "teenydroid"},
                                            "created_at": "2026-12-23T11:00:00Z",
                                            "replies": [
                                                {
                                                    "id": "b-too-late",
                                                    "author": {"name": "bob"},
                                                    "created_at": "2026-12-24T15:00:00Z",
                                                    "content": stranger_secret,
                                                }
                                            ],
                                        }
                                    ],
                                }
                            ],
                            "has_more": False,
                        }
                    },
                },
                "p-3": {
                    "status": "ok",
                    "result": {
                        "json": {
                            "comments": [
                                {"id": "p-3", "author": {"name": "carol"}, "created_at": "2026-12-25T05:00:00Z", "content": stranger_secret}
                            ],
                            "has_more": False,
                        }
                    },
                },
            },
        )
        code, out, err = self.run_tool("--days", "7")
        self.assertEqual(code, 0, err)
        self.assertEqual(out["replies"], 3)
        self.assertEqual(out["settled"], 2)
        self.assertEqual(out["answered"], 1)
        self.assertEqual(out["pending"], 1)
        self.assertEqual(out["unknown"], 0)
        self.assertEqual(
            out["by_feature"]["question"],
            {
                "true": {"settled": 1, "answered": 1},
                "false": {"settled": 1, "answered": 0},
            },
        )

        rollup_raw = self.rollup_file.read_text(encoding="utf-8")
        records_raw = self.records_file.read_text(encoding="utf-8")
        self.assertNotIn(stranger_secret, rollup_raw)
        self.assertNotIn(stranger_secret, records_raw)

        by_id = {json.loads(line)["id"]: json.loads(line) for line in records_raw.splitlines()}
        self.assertEqual(by_id["r-answered"]["state"], "answered")
        self.assertEqual(by_id["r-late"]["state"], "unanswered")
        self.assertEqual(by_id["r-fresh"]["state"], "pending")

    def test_pulse_failure_or_timeout_exits_2_and_writes_nothing(self):
        self.write_fake_cli(pulse="broken", pulse_exit=1)
        code, out, _ = self.run_tool()
        self.assertEqual(code, 2)
        self.assertIsNone(out)
        self.assertFalse(self.rollup_file.exists())
        self.assertFalse(self.records_file.exists())

        old_timeout = re_mod.CALL_TIMEOUT_SECS
        re_mod.CALL_TIMEOUT_SECS = 1
        self.addCleanup(setattr, re_mod, "CALL_TIMEOUT_SECS", old_timeout)
        self.write_fake_cli(pulse={"status": "ok", "replies": []}, pulse_sleep=4)
        code2, out2, _ = self.run_tool()
        self.assertEqual(code2, 2)
        self.assertIsNone(out2)
        self.assertFalse(self.rollup_file.exists())

    def test_reply_without_parent_id_records_unknown_and_stays_out_of_settled_and_answered(self):
        self.write_fake_cli(
            pulse={
                "status": "ok",
                "replies": [
                    {
                        "id": "r-orphan",
                        "parent_id": None,
                        "posted_at": "2026-12-23T10:00:00Z",
                        "text": "Where did the parent go?",
                    }
                ],
            }
        )
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(out["replies"], 1)
        self.assertEqual(out["unknown"], 1)
        self.assertEqual(out["settled"], 0)
        self.assertEqual(out["answered"], 0)
        self.assertEqual(out["pending"], 0)
        rec = json.loads(self.records_file.read_text(encoding="utf-8").strip())
        self.assertIsNone(rec["parent"])
        self.assertEqual(rec["state"], "unknown")

    def test_thread_read_failure_increments_reads_failed_and_moves_to_unknown_after_3_over_48h(self):
        self.write_fake_cli(
            pulse={
                "status": "ok",
                "replies": [
                    {
                        "id": "r-flaky",
                        "parent_id": "p-missing",
                        "posted_at": "2026-12-22T10:00:00Z",  # 74h old (> 48h)
                        "text": "Testing retry.",
                    }
                ],
            },
            threads={},  # p-missing fails
        )
        _, out1, _ = self.run_tool()
        self.assertEqual(out1["pending"], 1)
        rec1 = json.loads(self.records_file.read_text(encoding="utf-8").strip())
        self.assertEqual((rec1["state"], rec1["reads_failed"]), ("pending", 1))

        _, out2, _ = self.run_tool()
        self.assertEqual(out2["pending"], 1)
        rec2 = json.loads(self.records_file.read_text(encoding="utf-8").strip())
        self.assertEqual((rec2["state"], rec2["reads_failed"]), ("pending", 2))

        _, out3, _ = self.run_tool()
        self.assertEqual(out3["pending"], 0)
        self.assertEqual(out3["unknown"], 1)
        rec3 = json.loads(self.records_file.read_text(encoding="utf-8").strip())
        self.assertEqual((rec3["state"], rec3["reads_failed"]), ("unknown", 3))

    def test_corrupt_replies_jsonl_skips_bad_line_rebuilds_from_pulse_and_drops_older_than_14d(self):
        self.box_folder.mkdir(parents=True, exist_ok=True)
        too_old = {
            "id": "r-ancient",
            "parent": "p-old",
            "posted_at": "2026-12-01T00:00:00Z",
            "state": "answered",
            "reads_failed": 0,
            "features": {"len": 5, "question": False, "hour_utc": 0, "own_chant": None},
        }
        self.records_file.write_text(
            "{corrupt-not-json-line\n" + json.dumps(too_old) + "\n",
            encoding="utf-8",
        )
        self.write_fake_cli(
            pulse={
                "status": "ok",
                "replies": [
                    {
                        "id": "r-rebuilt",
                        "parent_id": "p-ok",
                        "posted_at": "2026-12-23T10:00:00Z",
                        "text": "Rebuilt cleanly?",
                    }
                ],
            },
            threads={
                "p-ok": {
                    "status": "ok",
                    "result": {
                        "json": {
                            "comments": [
                                {"id": "p-ok", "author": {"name": "dana"}, "created_at": "2026-12-23T09:00:00Z"}
                            ],
                            "has_more": False,
                        }
                    },
                }
            },
        )
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(out["settled"], 1)
        lines = [json.loads(l) for l in self.records_file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["id"] for r in lines], ["r-rebuilt"])
        self.assertEqual(lines[0]["state"], "unanswered")

    def test_two_runs_at_once_second_exits_0_without_writing(self):
        self.box_folder.mkdir(parents=True, exist_ok=True)
        self.write_fake_cli(pulse={"status": "ok", "replies": []})
        with (self.box_folder / "lock").open("a+", encoding="utf-8") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            code, out, _ = self.run_tool()
            self.assertEqual(code, 0)
            self.assertIsNone(out)
            self.assertFalse(self.rollup_file.exists())

    def test_cron_job_and_docs_exist(self):
        raw_cron = (REPO / "brain" / "cron.toml").read_text(encoding="utf-8")
        self.assertEqual(raw_cron.count("[jobs.reply-echo]"), 1)
        jobs = tomllib.loads(raw_cron)["jobs"]
        job = jobs["reply-echo"]
        self.assertEqual(job["schedule"], "41 */6 * * *")
        self.assertEqual(job["command"], "bin/box reply-echo days=7")

        docs = (REPO / "docs" / "hands.md").read_text(encoding="utf-8")
        self.assertIn("home/tools/reply-echo", docs)
        self.assertIn("replies.jsonl", docs)
        self.assertIn("reply-echo.json", docs)
        self.assertIn("24 hours", docs)


if __name__ == "__main__":
    unittest.main()
