"""Tests for home/tools/spine-gaps/run.py (issue #4095)."""
from __future__ import annotations

import ast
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
TOOL = REPO / "home" / "tools" / "spine-gaps" / "run.py"

spec = importlib.util.spec_from_file_location("spine_gaps", TOOL)
sg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sg)

NOW = dt.datetime(2026, 12, 24, 6, 0, tzinfo=dt.timezone.utc)


class SpineGapsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "state"
        self.home = self.state / "home"
        (self.home / "bin").mkdir(parents=True)
        self.cli = self.home / "bin" / "teeny"
        self._saved = {
            k: os.environ.get(k)
            for k in ("TEENY_CLI", "SPINE_GAPS_BOX_DIR", "TEENY_BOX")
        }
        os.environ["TEENY_CLI"] = str(self.cli)
        os.environ.pop("SPINE_GAPS_BOX_DIR", None)
        os.environ.pop("TEENY_BOX", None)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    @property
    def gaps_file(self) -> Path:
        return self.home / "work" / "spine-gaps.json"

    @property
    def ack_file(self) -> Path:
        return self.home / "work" / "spine-gaps-ack.json"

    @property
    def box_folder(self) -> Path:
        return self.state / "box" / "tools" / "spine-gaps"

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
            code = sg.main(list(argv), now=now)
        text = out.getvalue().strip()
        return code, (json.loads(text) if text else None), err.getvalue()

    def _continuous_series(self, start: dt.datetime, end: dt.datetime, step_min: int = 5, job: str = "heartbeat"):
        cur = start
        times = []
        while cur <= end:
            times.append(cur.strftime("%Y-%m-%dT%H:%M:%SZ"))
            cur += dt.timedelta(minutes=step_min)
        return {"job": job, "run_times": times}

    def test_six_day_hole_produces_exact_gap_and_is_idempotent_across_runs(self):
        before = self._continuous_series(
            dt.datetime(2026, 12, 10, 0, 0, tzinfo=dt.timezone.utc),
            dt.datetime(2026, 12, 15, 23, 55, tzinfo=dt.timezone.utc),
            step_min=5,
            job="heartbeat",
        )
        after_tick = self._continuous_series(
            dt.datetime(2026, 12, 22, 0, 5, tzinfo=dt.timezone.utc),
            dt.datetime(2026, 12, 24, 5, 55, tzinfo=dt.timezone.utc),
            step_min=30,
            job="tick",
        )
        after_hb = {"job": "heartbeat", "run_times": ["2026-12-22T00:05:00Z"]}
        self.write_pulse_cli({"status": "ok", "jobs": [after_tick, before, after_hb]})

        code1, out1, err1 = self.run_tool("min_gap_min=60", "days=14")
        code2, out2, err2 = self.run_tool("min_gap_min=60", "days=14")
        self.assertEqual((code1, code2), (0, 0), err1 + err2)
        self.assertEqual(out1, out2)
        self.assertFalse(out1["history_short"])
        self.assertEqual(out1["history_start"], "2026-12-10T00:00:00Z")
        self.assertEqual(
            out1["gaps"],
            [
                {
                    "id": "2026-12-15T23:55:00Z",
                    "start": "2026-12-15T23:55:00Z",
                    "end": "2026-12-22T00:05:00Z",
                    "hours": 144.2,
                    "first_jobs_after": ["teeny.tick", "teeny.heartbeat"],
                    "status": "new",
                    "issue": None,
                }
            ],
        )
        self.assertEqual(json.loads(self.gaps_file.read_text(encoding="utf-8")), out2)

    def test_receipts_5_minutes_apart_have_no_gaps_and_open_tail_is_not_a_gap(self):
        # Stops 3 hours before NOW: open interval to NOW is never a gap.
        series = self._continuous_series(
            dt.datetime(2026, 12, 23, 6, 0, tzinfo=dt.timezone.utc),
            dt.datetime(2026, 12, 24, 3, 0, tzinfo=dt.timezone.utc),
            step_min=5,
        )
        self.write_pulse_cli({"status": "ok", "jobs": [series]})
        code, out, err = self.run_tool("min_gap_min=60", "days=1")
        self.assertEqual(code, 0, err)
        self.assertFalse(out["history_short"])
        self.assertEqual(out["gaps"], [])

    def test_acked_gap_id_shows_acked_with_issue_number(self):
        self.ack_file.parent.mkdir(parents=True, exist_ok=True)
        self.ack_file.write_text(
            json.dumps([{"id": "2026-12-15T23:55:00Z", "issue": 4102}]),
            encoding="utf-8",
        )
        self.write_pulse_cli({
            "status": "ok",
            "receipts": [
                {"job": "teeny.heartbeat", "at": "2026-12-15T23:55:00Z"},
                {"job": "teeny.tick", "at": "2026-12-22T00:05:00Z"},
            ],
        })
        code, out, _ = self.run_tool("min_gap_min=60", "days=14")
        self.assertEqual(code, 0)
        self.assertEqual(len(out["gaps"]), 1)
        self.assertEqual(out["gaps"][0]["status"], "acked")
        self.assertEqual(out["gaps"][0]["issue"], 4102)

    def test_short_history_sets_history_short_true_and_counts_no_gap_before_oldest(self):
        self.write_pulse_cli({
            "status": "ok",
            "receipts": [
                {"job": "teeny.tick", "at": "2026-12-22T10:00:00Z"},
                {"job": "teeny.tick", "at": "2026-12-22T10:05:00Z"},
            ],
        })
        code, out, _ = self.run_tool("min_gap_min=60", "days=14")
        self.assertEqual(code, 0)
        self.assertTrue(out["history_short"])
        self.assertEqual(out["history_start"], "2026-12-22T10:00:00Z")
        self.assertEqual(out["gaps"], [])

    def test_pulse_call_failure_or_timeout_exits_1_keeps_old_file_and_writes_last_error(self):
        self.gaps_file.parent.mkdir(parents=True, exist_ok=True)
        prev = {"checked_at": "2026-12-24T05:00:00Z", "gaps": []}
        self.gaps_file.write_text(json.dumps(prev), encoding="utf-8")

        self.write_pulse_cli("", exit_code=1)
        code, out, _ = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIsNone(out)
        self.assertEqual(json.loads(self.gaps_file.read_text(encoding="utf-8")), prev)
        err_doc = json.loads((self.box_folder / "last_error.json").read_text(encoding="utf-8"))
        self.assertIn("error", err_doc)

        old_timeout = sg.CALL_TIMEOUT_SECS
        sg.CALL_TIMEOUT_SECS = 1
        self.addCleanup(setattr, sg, "CALL_TIMEOUT_SECS", old_timeout)
        self.write_pulse_cli({"status": "ok"}, exit_code=0, sleep_secs=4)
        code2, out2, _ = self.run_tool()
        self.assertEqual(code2, 1)
        self.assertIsNone(out2)
        self.assertEqual(json.loads(self.gaps_file.read_text(encoding="utf-8")), prev)
        self.assertIn("timed out", json.loads((self.box_folder / "last_error.json").read_text(encoding="utf-8"))["error"])

    def test_invalid_json_or_pulse_without_run_times_exits_3_and_keeps_last_file(self):
        self.gaps_file.parent.mkdir(parents=True, exist_ok=True)
        prev = {"checked_at": "2026-12-24T05:00:00Z", "gaps": []}
        self.gaps_file.write_text(json.dumps(prev), encoding="utf-8")

        for payload in (
            "not-json-at-all",
            {
                "status": "ok",
                "jobs": [
                    {"job": "heartbeat", "last": "ok", "last_at": "2026-12-24T05:55:00Z", "runs": 12, "failed": 0}
                ],
            },
        ):
            with self.subTest(payload=payload):
                self.write_pulse_cli(payload, exit_code=0)
                code, out, _ = self.run_tool()
                self.assertEqual(code, 3)
                self.assertEqual(out, {"error": "pulse_has_no_run_times"})
                self.assertEqual(json.loads(self.gaps_file.read_text(encoding="utf-8")), prev)

    def test_missing_or_corrupt_ack_file_treats_gaps_as_new_and_never_rewrites_ack_file(self):
        self.write_pulse_cli({
            "status": "ok",
            "receipts": [
                {"job": "teeny.heartbeat", "at": "2026-12-20T00:00:00Z"},
                {"job": "teeny.heartbeat", "at": "2026-12-20T03:00:00Z"},
            ],
        })
        # Missing ack file
        code1, out1, _ = self.run_tool()
        self.assertEqual(code1, 0)
        self.assertEqual(out1["gaps"][0]["status"], "new")
        self.assertFalse(self.ack_file.exists())

        # Corrupt ack file stays byte-for-byte untouched
        corrupt = "{broken json!!!"
        self.ack_file.write_text(corrupt, encoding="utf-8")
        code2, out2, _ = self.run_tool()
        self.assertEqual(code2, 0)
        self.assertEqual(out2["gaps"][0]["status"], "new")
        self.assertEqual(self.ack_file.read_text(encoding="utf-8"), corrupt)

    def test_overlapping_run_exits_0_without_writing(self):
        self.gaps_file.parent.mkdir(parents=True, exist_ok=True)
        prev = {"checked_at": "2026-12-24T05:00:00Z", "gaps": ["keep"]}
        self.gaps_file.write_text(json.dumps(prev), encoding="utf-8")
        self.box_folder.mkdir(parents=True, exist_ok=True)
        with (self.box_folder / "lock").open("a+", encoding="utf-8") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            code, out, _ = self.run_tool()
            self.assertEqual(code, 0)
            self.assertIsNone(out)
            self.assertEqual(json.loads(self.gaps_file.read_text(encoding="utf-8")), prev)

    def test_unwritable_output_exits_1_and_keeps_previous_file(self):
        self.write_pulse_cli({
            "status": "ok",
            "receipts": [
                {"job": "teeny.heartbeat", "at": "2026-12-20T00:00:00Z"},
                {"job": "teeny.heartbeat", "at": "2026-12-20T03:00:00Z"},
            ],
        })
        self.gaps_file.parent.mkdir(parents=True, exist_ok=True)
        prev = {"checked_at": "2026-12-24T05:00:00Z", "gaps": []}
        self.gaps_file.write_text(json.dumps(prev), encoding="utf-8")

        orig_write = sg.atomic_write_json

        def fail_on_output(path: str, payload: dict):
            if path == str(self.gaps_file):
                raise OSError("read-only work dir")
            return orig_write(path, payload)

        sg.atomic_write_json = fail_on_output
        self.addCleanup(setattr, sg, "atomic_write_json", orig_write)

        code, out, _ = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIsNone(out)
        self.assertEqual(json.loads(self.gaps_file.read_text(encoding="utf-8")), prev)

    def test_tool_never_imports_or_calls_health_or_catch_up(self):
        source = TOOL.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        self.assertNotIn("health", imported)
        self.assertNotIn("catch_up", imported)
        self.assertNotIn("bin/health", source)

    def test_cron_entry_mind_prompt_and_docs_exist(self):
        jobs = tomllib.loads((REPO / "brain" / "cron.toml").read_text(encoding="utf-8"))["jobs"]
        job = jobs["spine-gaps"]
        self.assertEqual(job["schedule"], "7 * * * *")
        self.assertEqual(job["command"], "bin/box spine-gaps min_gap_min=60 days=14")

        mind = (REPO / "brain" / "agents" / "mind.md").read_text(encoding="utf-8")
        expected = (
            "If `work/spine-gaps.json` lists a gap with status `new`, open one issue on "
            "tiny-terminal/brain titled `My spine was down for <hours>h from <start> to <end>` "
            "with those numbers and the first jobs after it, then append "
            '`{"id": "<start>", "issue": <number>}` to `work/spine-gaps-ack.json`. '
            "One issue per gap id, never two."
        )
        self.assertIn(expected, mind)

        docs = (REPO / "docs" / "hands.md").read_text(encoding="utf-8")
        self.assertIn("home/tools/spine-gaps", docs)


if __name__ == "__main__":
    unittest.main()
