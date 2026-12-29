"""Tests for home/tools/promise-post/run.py (issue #4307)."""

from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import stat
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL_PATH = REPO / "home" / "tools" / "promise-post" / "run.py"

spec = importlib.util.spec_from_file_location("promise_post_run", TOOL_PATH)
assert spec is not None and spec.loader is not None
promise_post = importlib.util.module_from_spec(spec)
spec.loader.exec_module(promise_post)


class PromisePostTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "state" / "home"
        self.work = self.home / "work"
        self.box = self.root / "state" / "box" / "tools" / "promise-post"
        self.bin_dir = self.home / "bin"
        self.bin_dir.mkdir(parents=True)
        self.work.mkdir(parents=True)
        self.box.mkdir(parents=True)
        self.calls_log = self.root / "cli_calls.jsonl"
        self.cli = self.bin_dir / "teeny"
        self._env = dict(os.environ)
        os.environ["TEENY_CLI"] = str(self.cli)
        os.environ["PROMISE_POST_BOX_DIR"] = str(self.box)
        os.environ["PROMISE_POST_WORK_DIR"] = str(self.work)
        os.environ["PROMISE_POST_NOW"] = "2026-12-29T15:40:00Z"

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        self.tmp.cleanup()

    def make_evidence(self) -> None:
        audit = self.work / "eia-audit"
        audit.mkdir(parents=True, exist_ok=True)
        (audit / "erco_summary.json").write_text('{"withdrawn": 10, "total": 516}\n', encoding="utf-8")

    def install_cli(self, script_body: str) -> None:
        text = "#!/usr/bin/env python3\nimport json, os, sys, time\n" + script_body
        self.cli.write_text(text, encoding="utf-8")
        self.cli.chmod(self.cli.stat().st_mode | stat.S_IEXEC)

    def calls(self) -> list[list[str]]:
        if not self.calls_log.exists():
            return []
        return [json.loads(line) for line in self.calls_log.read_text(encoding="utf-8").splitlines() if line.strip()]

    def do_calls(self) -> list[list[str]]:
        return [c for c in self.calls() if c and c[0] == "do"]

    def test_fixed_text_length_no_link_cron_and_mind_prompt(self) -> None:
        self.assertLess(len(promise_post.FIXED_TEXT), 280)
        self.assertNotIn("http://", promise_post.FIXED_TEXT)
        self.assertNotIn("https://", promise_post.FIXED_TEXT)

        cron = tomllib.loads((REPO / "brain" / "cron.toml").read_text(encoding="utf-8"))
        job = cron["jobs"]["promise-post"]
        self.assertEqual(job["schedule"], "40 15 * * *")
        self.assertEqual(job["command"], "bin/box promise-post")

        mind_md = (REPO / "brain" / "agents" / "mind.md").read_text(encoding="utf-8")
        expected_line = (
            "If work/promise-post.json says state posted, mark promise m67 kept in "
            "brain/MEMORY.md with its post_id in one pull request; if it says given_up, "
            "write that in the same m67 line instead."
        )
        self.assertIn(expected_line, mind_md)

    def test_posts_once_and_second_run_makes_no_do_call(self) -> None:
        self.make_evidence()
        self.install_cli(
            f"open({str(self.calls_log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "if sys.argv[1] == 'pulse':\n"
            "    print(json.dumps({'status': 'ok', 'posts': []}))\n"
            "elif sys.argv[1] == 'do':\n"
            "    print(json.dumps({'status': 'ok', 'id': '1873456789012345678'}))\n"
        )
        self.assertEqual(promise_post.main([]), 0)
        report = json.loads((self.work / "promise-post.json").read_text(encoding="utf-8"))
        self.assertEqual(report["state"], "posted")
        self.assertEqual(report["post_id"], "1873456789012345678")
        self.assertEqual(report["attempts"], 1)
        self.assertEqual(len(self.do_calls()), 1)

        self.assertEqual(promise_post.main([]), 0)
        self.assertEqual(len(self.do_calls()), 1)

    def test_pulse_already_has_exact_text_marks_posted_with_zero_do_calls(self) -> None:
        self.make_evidence()
        self.install_cli(
            f"open({str(self.calls_log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "if sys.argv[1] == 'pulse':\n"
            f"    print(json.dumps({{'status': 'ok', 'posts': [{{'surface': 'x', 'kind': 'post', 'id': '998877', 'text': {promise_post.FIXED_TEXT!r}}}]}}))\n"
        )
        self.assertEqual(promise_post.main([]), 0)
        report = json.loads((self.work / "promise-post.json").read_text(encoding="utf-8"))
        self.assertEqual(report["state"], "posted")
        self.assertEqual(report["post_id"], "998877")
        self.assertEqual(len(self.do_calls()), 0)

    def test_three_refusals_end_in_given_up_after_three_do_calls(self) -> None:
        self.make_evidence()
        self.install_cli(
            f"open({str(self.calls_log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "if sys.argv[1] == 'pulse':\n"
            "    print(json.dumps({'status': 'ok', 'posts': []}))\n"
            "else:\n"
            "    print(json.dumps({'status': 'refused', 'rule': '402_credit_pause', 'reason': '402 wall'}))\n"
            "    sys.exit(2)\n"
        )
        self.assertEqual(promise_post.main([]), 4)
        self.assertEqual(json.loads((self.work / "promise-post.json").read_text())["state"], "retry")
        self.assertEqual(promise_post.main([]), 4)
        self.assertEqual(json.loads((self.work / "promise-post.json").read_text())["state"], "retry")
        self.assertEqual(promise_post.main([]), 4)
        rep = json.loads((self.work / "promise-post.json").read_text())
        self.assertEqual(rep["state"], "given_up")
        self.assertEqual(rep["attempts"], 3)
        self.assertEqual(promise_post.main([]), 0)
        self.assertEqual(len(self.do_calls()), 3)

    def test_dry_run_prints_fixed_text_without_do_or_writes(self) -> None:
        self.make_evidence()
        self.install_cli(
            f"open({str(self.calls_log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "print(json.dumps({'status': 'ok', 'posts': []}))\n"
        )
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            code = promise_post.main(["--dry-run"])
        self.assertEqual(code, 0)
        out = json.loads(buf.getvalue())
        self.assertEqual(out["text"], promise_post.FIXED_TEXT)
        self.assertEqual(len(self.do_calls()), 0)
        self.assertFalse((self.work / "promise-post.json").exists())
        self.assertFalse((self.box / "state.json").exists())

    def test_missing_or_empty_evidence_folder_exits_3_and_stays_pending(self) -> None:
        self.assertEqual(promise_post.main([]), 3)
        self.assertEqual(json.loads((self.work / "promise-post.json").read_text())["state"], "pending")
        (self.work / "eia-audit").mkdir()
        self.assertEqual(promise_post.main([]), 3)
        self.assertEqual(json.loads((self.work / "promise-post.json").read_text())["state"], "pending")

    def test_timeout_or_ok_without_post_id_sets_in_doubt_and_waits_for_pulse(self) -> None:
        self.make_evidence()
        os.environ["PROMISE_POST_TIMEOUT"] = "0.15"
        self.install_cli(
            f"open({str(self.calls_log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "if sys.argv[1] == 'pulse':\n"
            "    print(json.dumps({'status': 'ok', 'posts': []}))\n"
            "else:\n"
            "    time.sleep(1.0)\n"
        )
        self.assertEqual(promise_post.main([]), 5)
        self.assertEqual(json.loads((self.work / "promise-post.json").read_text())["state"], "in_doubt")

        # Within 24h and absent from pulse: does not call `do` again
        self.assertEqual(promise_post.main([]), 5)
        self.assertEqual(len(self.do_calls()), 1)

        # Also test ok answer without post_id on fresh state
        os.environ["PROMISE_POST_TIMEOUT"] = "5"
        (self.box / "state.json").unlink()
        self.install_cli(
            "if sys.argv[1] == 'pulse':\n"
            "    print(json.dumps({'status': 'ok', 'posts': []}))\n"
            "else:\n"
            "    print(json.dumps({'status': 'ok'}))\n"
        )
        self.assertEqual(promise_post.main([]), 5)
        self.assertEqual(json.loads((self.work / "promise-post.json").read_text())["state"], "in_doubt")

    def test_unreadable_pulse_blocks_send_and_returns_4_or_5_when_in_doubt(self) -> None:
        self.make_evidence()
        self.install_cli("sys.exit(1)\n")
        self.assertEqual(promise_post.main([]), 4)
        self.assertEqual(json.loads((self.work / "promise-post.json").read_text())["state"], "pending")

        (self.box / "state.json").write_text(
            json.dumps(
                {
                    "promise": "m67",
                    "state": "in_doubt",
                    "attempts": 1,
                    "post_id": None,
                    "last_answer": "unknown",
                    "updated_at": "2026-12-29T15:00:00Z",
                }
            ),
            encoding="utf-8",
        )
        self.assertEqual(promise_post.main([]), 5)
        self.assertEqual(len(self.do_calls()), 0)

    def test_corrupt_state_file_exits_1_and_overlapping_lock_exits_0(self) -> None:
        self.make_evidence()
        (self.box / "state.json").write_text("{not-json", encoding="utf-8")
        self.assertEqual(promise_post.main([]), 1)

        (self.box / "state.json").unlink()
        lock_fh = open(self.box / "lock", "a+", encoding="utf-8")
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(promise_post.main([]), 0)
            self.assertFalse((self.work / "promise-post.json").exists())
        finally:
            lock_fh.close()


if __name__ == "__main__":
    unittest.main()
