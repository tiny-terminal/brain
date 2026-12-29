"""home/tools/keepers: daily collection of landed X originals for embryo training (issue #4649)."""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "keepers" / "run.py"

sys.path.insert(0, str(REPO / "bin" / "lib"))
import cron_policy  # noqa: E402

FAKE_CLI = """#!/bin/sh
[ "$1" = pulse ] || exit 9
if [ -f "$FAKE_DIR/sleep" ]; then sleep "$(cat "$FAKE_DIR/sleep")"; fi
if [ -f "$FAKE_DIR/exit_code" ]; then exit "$(cat "$FAKE_DIR/exit_code")"; fi
cat "$FAKE_DIR/pulse.json"
"""


class KeepersToolTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.state = self.dir / "state"
        cli = self.state / "home" / "bin" / "teeny"
        cli.parent.mkdir(parents=True)
        cli.write_text(FAKE_CLI)
        cli.chmod(0o755)
        self.cli = cli
        self.box_dir = self.state / "box" / "tools" / "keepers"
        self.seen_file = self.box_dir / "seen.json"
        self.lock_file = self.box_dir / "lock"
        self.work_file = self.state / "home" / "work" / "embryo-keepers.jsonl"

    def tearDown(self):
        for path in (self.work_file, self.work_file.parent, self.seen_file, self.box_dir):
            if path.exists() and not path.is_symlink():
                try:
                    path.chmod(0o755 if path.is_dir() else 0o644)
                except OSError:
                    pass
        self.tmp.cleanup()

    def env(self, **extra):
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "TEENY_CLI": str(self.cli),
            "FAKE_DIR": str(self.dir),
        }
        env.update(extra)
        return env

    def set_pulse(self, payload):
        text = payload if isinstance(payload, str) else json.dumps(payload)
        (self.dir / "pulse.json").write_text(text, encoding="utf-8")

    def run_tool(self, *argv, **extra_env):
        proc = subprocess.run(
            [sys.executable, "-I", str(TOOL), *argv],
            capture_output=True,
            text=True,
            env=self.env(**extra_env),
            timeout=30,
        )
        out = json.loads(proc.stdout) if proc.stdout.strip() else None
        return proc.returncode, out, proc.stderr

    def keepers(self):
        if not self.work_file.exists():
            return []
        return [json.loads(line) for line in self.work_file.read_text(encoding="utf-8").splitlines() if line.strip()]

    def seen(self):
        return json.loads(self.seen_file.read_text(encoding="utf-8"))

    def test_two_new_originals_append_two_lines_and_second_run_adds_nothing(self):
        self.set_pulse({
            "status": "ok",
            "posts": [
                {
                    "surface": "x",
                    "kind": "post",
                    "id": "1001",
                    "landed_at": "2026-12-26T13:00:00Z",
                    "text": "first landed original",
                    "likes": 12,
                    "reposts": 10,
                    "impressions": 176,
                },
                {
                    "surface": "x",
                    "kind": "post",
                    "id": "1002",
                    "landed_at": "2026-12-27T13:05:00Z",
                    "text": "second landed original",
                },
            ],
        })
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertEqual((out["seen_before"], out["added"], out["missing_text"]), (0, 2, 0))
        self.assertTrue(out["generated"].endswith("Z"))
        self.assertEqual(
            self.keepers(),
            [
                {
                    "id": "1001",
                    "landed_at": "2026-12-26T13:00:00Z",
                    "text": "first landed original",
                    "likes": 12,
                    "reposts": 10,
                    "impressions": 176,
                },
                {
                    "id": "1002",
                    "landed_at": "2026-12-27T13:05:00Z",
                    "text": "second landed original",
                    "likes": None,
                    "reposts": None,
                    "impressions": None,
                },
            ],
        )
        self.assertEqual(self.seen(), ["1001", "1002"])

        # Running again on the same pulse adds nothing.
        code2, out2, err2 = self.run_tool()
        self.assertEqual(code2, 0, err2)
        self.assertEqual((out2["seen_before"], out2["added"], out2["missing_text"]), (2, 0, 0))
        self.assertEqual(len(self.keepers()), 2)

    def test_replies_quotes_and_other_surfaces_are_never_written_and_reach_copied_or_null(self):
        self.set_pulse({
            "status": "ok",
            "posts": [
                {"surface": "moltbook", "kind": "post", "id": "m1", "landed_at": "2026-12-28T01:00:00Z", "text": "mb"},
                {"surface": "reddit", "kind": "post", "id": "r1", "landed_at": "2026-12-28T01:00:00Z", "text": "rd"},
                {"surface": "x", "kind": "reply", "id": "x-rep", "landed_at": "2026-12-28T02:00:00Z", "text": "reply"},
                {"surface": "x", "kind": "quote", "id": "x-qt", "landed_at": "2026-12-28T03:00:00Z", "text": "quote"},
                {"surface": "x", "kind": "post", "landed_at": "2026-12-28T03:30:00Z", "text": "no id yet"},
            ],
            "outcomes": {
                "x": {
                    "posts": {
                        "best": [
                            {
                                "id": "2001",
                                "kind": "post",
                                "at": "2026-12-28",
                                "text": "measured in outcomes",
                                "x_counted": {"likes": 5, "reposts": 2, "impressions": 90},
                            },
                            {
                                "id": "2002",
                                "kind": "quote",
                                "at": "2026-12-28",
                                "text": "quote in outcomes",
                            },
                        ],
                        "drew_nobody_examples": [
                            {
                                "id": "2003",
                                "kind": "post",
                                "at": "2026-12-29",
                                "text": "unmeasured original",
                            }
                        ],
                    },
                    "replies": {
                        "answered_back_examples": [{"id": "2004", "at": "2026-12-29", "text": "reply example"}]
                    },
                }
            },
        })
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(out["added"], 2)
        rows = self.keepers()
        self.assertEqual([r["id"] for r in rows], ["2001", "2003"])
        self.assertEqual((rows[0]["likes"], rows[0]["reposts"], rows[0]["impressions"]), (5, 2, 90))
        self.assertEqual((rows[1]["likes"], rows[1]["reposts"], rows[1]["impressions"]), (None, None, None))

    def test_pulse_failure_timeout_or_non_json_exits_one_and_changes_neither_file(self):
        self.box_dir.mkdir(parents=True)
        self.work_file.parent.mkdir(parents=True)
        self.seen_file.write_text('["keep-1"]\n', encoding="utf-8")
        self.work_file.write_text('{"id":"keep-1","landed_at":"2026-12-25","text":"ok","likes":null,"reposts":null,"impressions":null}\n')
        seen_before = self.seen_file.read_text(encoding="utf-8")
        work_before = self.work_file.read_text(encoding="utf-8")

        # Non-zero exit from pulse.
        (self.dir / "exit_code").write_text("2")
        self.set_pulse("{}")
        code, out, _ = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIsNone(out)
        (self.dir / "exit_code").unlink()

        # Non-JSON from pulse.
        self.set_pulse("not json at all")
        code, out, _ = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIsNone(out)

        # Timeout from pulse.
        (self.dir / "sleep").write_text("2")
        self.set_pulse({"status": "ok", "posts": []})
        code, out, _ = self.run_tool(KEEPERS_PULSE_TIMEOUT="0.1")
        self.assertEqual(code, 1)
        self.assertIsNone(out)
        (self.dir / "sleep").unlink()

        self.assertEqual(self.seen_file.read_text(encoding="utf-8"), seen_before)
        self.assertEqual(self.work_file.read_text(encoding="utf-8"), work_before)

    def test_missing_seen_json_reads_existing_keepers_so_nothing_is_added_twice(self):
        self.work_file.parent.mkdir(parents=True)
        self.work_file.write_text(
            '{"id":"3001","landed_at":"2026-12-25T13:00:00Z","text":"already collected","likes":1,"reposts":0,"impressions":10}\n',
            encoding="utf-8",
        )
        self.assertFalse(self.seen_file.exists())
        self.set_pulse({
            "status": "ok",
            "posts": [
                {"surface": "x", "kind": "post", "id": "3001", "landed_at": "2026-12-25T13:00:00Z", "text": "already collected"},
                {"surface": "x", "kind": "post", "id": "3002", "landed_at": "2026-12-26T13:00:00Z", "text": "fresh post"},
            ],
        })
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertEqual((out["seen_before"], out["added"]), (1, 1))
        self.assertEqual([r["id"] for r in self.keepers()], ["3001", "3002"])
        self.assertEqual(self.seen(), ["3001", "3002"])

    def test_corrupt_seen_json_rebuilds_from_keepers_logs_one_warning_and_continues(self):
        self.box_dir.mkdir(parents=True)
        self.seen_file.write_text("{corrupt json", encoding="utf-8")
        self.work_file.parent.mkdir(parents=True)
        self.work_file.write_text(
            '{"id":"4001","landed_at":"2026-12-25T13:00:00Z","text":"saved","likes":null,"reposts":null,"impressions":null}\n',
            encoding="utf-8",
        )
        self.set_pulse({
            "status": "ok",
            "posts": [
                {"surface": "x", "kind": "post", "id": "4001", "landed_at": "2026-12-25T13:00:00Z", "text": "saved"},
                {"surface": "x", "kind": "post", "id": "4002", "landed_at": "2026-12-26T13:00:00Z", "text": "added after rebuild"},
            ],
        })
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        warnings = [line for line in err.splitlines() if line.strip()]
        self.assertEqual(len(warnings), 1)
        self.assertIn("seen.json", warnings[0])
        self.assertEqual((out["seen_before"], out["added"]), (1, 1))
        self.assertEqual([r["id"] for r in self.keepers()], ["4001", "4002"])
        self.assertEqual(self.seen(), ["4001", "4002"])

    def test_entry_without_text_is_counted_in_missing_text_and_left_unseen(self):
        self.set_pulse({
            "status": "ok",
            "posts": [
                {"surface": "x", "kind": "post", "id": "5001", "landed_at": "2026-12-28T13:00:00Z"},
                {"surface": "x", "kind": "post", "id": "5002", "landed_at": "2026-12-28T14:00:00Z", "text": "   "},
                {"surface": "x", "kind": "post", "id": "5003", "landed_at": "2026-12-28T15:00:00Z", "text": "has text"},
            ],
        })
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertEqual((out["added"], out["missing_text"]), (1, 2))
        self.assertEqual(self.seen(), ["5003"])

        # Later run where 5001 now carries text picks it up.
        self.set_pulse({
            "status": "ok",
            "posts": [
                {"surface": "x", "kind": "post", "id": "5001", "landed_at": "2026-12-28T13:00:00Z", "text": "arrived later"},
                {"surface": "x", "kind": "post", "id": "5003", "landed_at": "2026-12-28T15:00:00Z", "text": "has text"},
            ],
        })
        code2, out2, err2 = self.run_tool()
        self.assertEqual(code2, 0, err2)
        self.assertEqual((out2["seen_before"], out2["added"], out2["missing_text"]), (1, 1, 0))
        self.assertEqual(self.seen(), ["5001", "5003"])
        self.assertEqual([r["id"] for r in self.keepers()], ["5003", "5001"])

    def test_overlapping_run_exits_zero_with_added_zero(self):
        self.box_dir.mkdir(parents=True)
        self.seen_file.write_text('["6001"]\n', encoding="utf-8")
        self.set_pulse({
            "status": "ok",
            "posts": [
                {"surface": "x", "kind": "post", "id": "6002", "landed_at": "2026-12-29T13:00:00Z", "text": "blocked by lock"}
            ],
        })
        with open(self.lock_file, "a+", encoding="utf-8") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                code, out, err = self.run_tool()
            finally:
                fcntl.flock(held.fileno(), fcntl.LOCK_UN)
        self.assertEqual(code, 0, err)
        self.assertEqual((out["seen_before"], out["added"], out["missing_text"]), (1, 0, 0))
        self.assertFalse(self.work_file.exists())
        self.assertEqual(self.seen(), ["6001"])

    def test_unwritable_output_exits_three_without_marking_seen(self):
        self.work_file.parent.mkdir(parents=True)
        # Put a directory at embryo-keepers.jsonl so opening it as a file fails with OSError.
        self.work_file.mkdir()
        self.set_pulse({
            "status": "ok",
            "posts": [
                {"surface": "x", "kind": "post", "id": "7001", "landed_at": "2026-12-29T13:00:00Z", "text": "cannot write"}
            ],
        })
        code, out, _ = self.run_tool()
        self.assertEqual(code, 3)
        self.assertIsNone(out)
        self.assertFalse(self.seen_file.exists())

    def test_cron_and_docs_describe_daily_keepers_job(self):
        jobs = tomllib.loads((REPO / "brain" / "cron.toml").read_text(encoding="utf-8"))["jobs"]
        self.assertIn("keepers", jobs)
        self.assertEqual(jobs["keepers"]["schedule"], "30 5 * * *")
        self.assertEqual(jobs["keepers"].get("tz"), "UTC")
        self.assertEqual(jobs["keepers"]["command"], "bin/box keepers")
        flat = cron_policy.load(REPO / "brain" / "cron.toml", REPO / "evals" / "cron.pinned.toml")
        self.assertIn("teeny.keepers", [j["name"] for j in flat])

        docs = (REPO / "docs" / "mind.md").read_text(encoding="utf-8")
        self.assertIn("embryo-keepers.jsonl", docs)
        for field in ("id", "landed_at", "text", "likes", "reposts", "impressions"):
            self.assertIn(field, docs)


if __name__ == "__main__":
    unittest.main()
