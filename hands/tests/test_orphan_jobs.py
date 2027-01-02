"""home/tools/orphan-jobs: flag cron jobs running on my box that neither cron
file declares (issue #4700)."""
from __future__ import annotations

import concurrent.futures
import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "orphan-jobs" / "run.py"

sys.path.insert(0, str(REPO / "bin" / "lib"))
import cron_policy  # noqa: E402

_SPEC = importlib.util.spec_from_file_location("orphan_jobs_tool", TOOL)
oj = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(oj)

NOW_ISO = "2026-12-31T06:20:00Z"
NOW_DT = dt.datetime(2026, 12, 31, 6, 20, 0, tzinfo=dt.timezone.utc)

FAKE_CLI_PY = r"""import os, sys, time
from pathlib import Path

state_dir = Path(os.environ["FAKE_PULSE_DIR"])
if len(sys.argv) < 2 or sys.argv[1] != "pulse":
    sys.stderr.write("unexpected command\n")
    sys.exit(9)
args_log = state_dir / "args.txt"
args_log.write_text("\n".join(sys.argv[1:]), encoding="utf-8")
sleep_file = state_dir / "sleep.txt"
if sleep_file.exists():
    time.sleep(float(sleep_file.read_text(encoding="utf-8").strip()))
out_file = state_dir / "pulse.bin"
if out_file.exists():
    sys.stdout.buffer.write(out_file.read_bytes())
    sys.stdout.buffer.flush()
code_file = state_dir / "exit.txt"
sys.exit(int(code_file.read_text(encoding="utf-8").strip()) if code_file.exists() else 0)
"""


def make_fake_cli(root: Path) -> Path:
    bin_dir = root / "home" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / "fake_teeny.py"
    script.write_text(FAKE_CLI_PY, encoding="utf-8")
    if sys.platform == "win32":
        shim = bin_dir / "teeny.cmd"
        shim.write_text(f'@echo off\r\n"{sys.executable}" -I "{script}" %*\r\n', encoding="utf-8")
        return shim
    shim = bin_dir / "teeny"
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{script}" "$@"\n', encoding="utf-8")
    shim.chmod(0o755)
    return shim


class OrphanJobsBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.pulse_dir = self.root / "pulse_fixture"
        self.pulse_dir.mkdir()
        self.cli = make_fake_cli(self.root)
        self.cron_file = self.root / "cron.toml"
        self.pinned_file = self.root / "cron.pinned.toml"
        self.work_file = self.root / "home" / "work" / "orphan-jobs.json"
        self.last_file = self.root / "box" / "tools" / "orphan-jobs" / "last.json"

        self.cron_file.write_text(
            '[jobs.heartbeat]\nschedule = "*/5 * * * *"\ncommand = "bin/heartbeat"\n\n'
            '[jobs.gm]\nschedule = "30 18 * * *"\ncommand = "bin/act gm"\n',
            encoding="utf-8",
        )
        self.pinned_file.write_text(
            '[jobs.health]\nschedule = "*/15 * * * *"\ncommand = "bin/health"\n\n'
            '[jobs.x402-fund]\nschedule = "13-59/30 * * * *"\ncommand = "bin/x402-fund"\n',
            encoding="utf-8",
        )

    def set_pulse(self, payload: dict | str | bytes, exit_code: int = 0, sleep_secs: float | None = None) -> None:
        if isinstance(payload, bytes):
            raw = payload
        elif isinstance(payload, str):
            raw = payload.encode("utf-8")
        else:
            raw = json.dumps(payload).encode("utf-8")
        (self.pulse_dir / "pulse.bin").write_bytes(raw)
        (self.pulse_dir / "exit.txt").write_text(str(exit_code), encoding="utf-8")
        sleep_file = self.pulse_dir / "sleep.txt"
        if sleep_secs is None:
            sleep_file.unlink(missing_ok=True)
        else:
            sleep_file.write_text(str(sleep_secs), encoding="utf-8")

    def base_env(self, **extra: str | None) -> dict[str, str]:
        env = {
            "PATH": os.environ.get("PATH", ""),
            "TEENY_CLI": str(self.cli),
            "FAKE_PULSE_DIR": str(self.pulse_dir),
        }
        if sys.platform == "win32":
            for key in ("SYSTEMROOT", "COMSPEC", "TEMP", "TMP"):
                if key in os.environ:
                    env[key] = os.environ[key]
        for k, v in extra.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
        return env

    def default_args(self, *extra: str) -> list[str]:
        return [
            "--cron", str(self.cron_file),
            "--pinned", str(self.pinned_file),
            "--work-file", str(self.work_file),
            "--last-file", str(self.last_file),
            "--now", NOW_ISO,
            *extra,
        ]

    def run_cli(self, *extra: str, env_overrides: dict[str, str | None] | None = None) -> tuple[int, dict | None, str]:
        proc = subprocess.run(
            [sys.executable, "-I", str(TOOL), *self.default_args(*extra)],
            capture_output=True,
            text=True,
            env=self.base_env(**(env_overrides or {})),
            timeout=30,
        )
        out = json.loads(proc.stdout) if proc.stdout.strip() else None
        return proc.returncode, out, proc.stderr

    def run_inproc(self, *extra: str, timeout: float = oj.PULSE_TIMEOUT_SECS) -> tuple[int, dict | None, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.base_env(), clear=False):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = oj.main(self.default_args(*extra), timeout=timeout)
        text = stdout.getvalue().strip()
        return code, (json.loads(text) if text else None), stderr.getvalue()


class DetectionTest(OrphanJobsBase):
    def test_one_undeclared_job_is_listed_and_exits_10(self) -> None:
        self.set_pulse({
            "status": "ok",
            "at": NOW_ISO,
            "days": 2,
            "jobs": [
                {"id": "j-hb", "name": "heartbeat", "runs": 100, "failures": 0},
                {"id": "j-gm", "name": "teeny.gm", "runs": 2, "failures": 0},
                {"id": "24a89a05", "name": "rogue-sync", "runs": 5, "failures": 2},
                {"id": "j-idle", "name": "idle-undeclared", "runs": 0, "failures": 0},
            ],
        })
        code, out, err = self.run_cli()
        self.assertEqual(code, 10, err)
        self.assertEqual(out, {
            "checked_at": NOW_ISO,
            "hours": 48,
            "declared": 4,
            "ran": 3,
            "orphans": [
                {"id": "24a89a05", "name": "rogue-sync", "runs": 5, "failures": 2, "new": True},
            ],
        })
        self.assertEqual(json.loads(self.work_file.read_text(encoding="utf-8")), out)
        self.assertEqual(
            json.loads(self.last_file.read_text(encoding="utf-8")),
            {"checked_at": NOW_ISO, "orphan_ids": ["24a89a05"]},
        )
        # Verify 48 hours requests 2 days from pulse.
        recorded = (self.pulse_dir / "args.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(recorded[0], "pulse")
        self.assertEqual(json.loads(recorded[1]), {"days": 2})

    def test_job_declared_only_in_pinned_cron_is_not_an_orphan(self) -> None:
        self.set_pulse({
            "status": "ok",
            "at": NOW_ISO,
            "days": 2,
            "jobs": [
                {"id": "j-health", "name": "health", "runs": 40, "failures": 0},
                {"id": "j-x402", "name": "teeny.x402-fund", "runs": 12, "failures": 1},
            ],
        })
        code, out, err = self.run_cli()
        self.assertEqual(code, 0, err)
        self.assertEqual(out["declared"], 4)
        self.assertEqual(out["ran"], 2)
        self.assertEqual(out["orphans"], [])
        self.assertEqual(json.loads(self.last_file.read_text(encoding="utf-8"))["orphan_ids"], [])

    def test_pulse_job_with_no_name_is_orphan_with_name_null(self) -> None:
        self.set_pulse({
            "status": "ok",
            "jobs": [
                {"id": "24a89a05", "runs": 3, "failures": 1},
                {"id": "eaa2b49b", "name": None, "runs": 2, "failures": 0},
                {"id": "ccc33333", "name": "   ", "runs": 1, "failures": 0},
            ],
        })
        code, out, err = self.run_cli()
        self.assertEqual(code, 10, err)
        self.assertEqual(out["orphans"], [
            {"id": "24a89a05", "name": None, "runs": 3, "failures": 1, "new": True},
            {"id": "ccc33333", "name": None, "runs": 1, "failures": 0, "new": True},
            {"id": "eaa2b49b", "name": None, "runs": 2, "failures": 0, "new": True},
        ])

    def test_orphan_seen_in_previous_run_has_new_false(self) -> None:
        self.set_pulse({
            "status": "ok",
            "jobs": [
                {"id": "24a89a05", "name": None, "runs": 2, "failures": 0},
            ],
        })
        code1, out1, _ = self.run_cli()
        self.assertEqual(code1, 10)
        self.assertTrue(out1["orphans"][0]["new"])

        self.set_pulse({
            "status": "ok",
            "jobs": [
                {"id": "24a89a05", "name": None, "runs": 4, "failures": 1},
                {"id": "eaa2b49b", "name": "surprise", "runs": 1, "failures": 0},
            ],
        })
        code2, out2, _ = self.run_cli()
        self.assertEqual(code2, 10)
        by_id = {o["id"]: o for o in out2["orphans"]}
        self.assertFalse(by_id["24a89a05"]["new"])
        self.assertTrue(by_id["eaa2b49b"]["new"])

    def test_pulse_py_schema_and_hours_window_filtering(self) -> None:
        # Matches bin/lib/pulse.py keys ("job", "failed", "last_at", "at")
        self.set_pulse({
            "status": "ok",
            "at": NOW_ISO,
            "days": 1,
            "jobs": [
                {"job": "gm", "runs": 1, "failed": 0, "last_at": "2026-12-31T05:00:00Z"},
                {"job": "recent-orphan", "runs": 2, "failed": 1, "last_at": "2026-12-31T00:30:00Z"},
                {"job": "old-orphan", "runs": 1, "failed": 0, "last_at": "2026-12-30T10:00:00Z"},
            ],
        })
        code, out, err = self.run_cli("hours=12")
        self.assertEqual(code, 10, err)
        self.assertEqual(out["hours"], 12)
        self.assertEqual(out["ran"], 2)
        self.assertEqual(out["orphans"], [
            {"id": "recent-orphan", "name": "recent-orphan", "runs": 2, "failures": 1, "new": True},
        ])


class ErrorHandlingTest(OrphanJobsBase):
    def _seed_existing_outputs(self) -> tuple[str, str]:
        self.work_file.parent.mkdir(parents=True, exist_ok=True)
        self.last_file.parent.mkdir(parents=True, exist_ok=True)
        work_sentinel = '{"sentinel": "work"}\n'
        last_sentinel = '{"checked_at": "2026-12-30T06:20:00Z", "orphan_ids": ["keep-me"]}\n'
        self.work_file.write_text(work_sentinel, encoding="utf-8")
        self.last_file.write_text(last_sentinel, encoding="utf-8")
        return work_sentinel, last_sentinel

    def test_pulse_failure_malformed_json_and_timeout_exit_1_and_preserve_files(self) -> None:
        work_sentinel, last_sentinel = self._seed_existing_outputs()

        # Non-zero exit code (even with valid JSON on stdout)
        self.set_pulse({"status": "ok", "jobs": []}, exit_code=1)
        code, out, _ = self.run_cli()
        self.assertEqual(code, 1)
        self.assertEqual(out, {"error": "pulse_failed"})
        self.assertEqual(self.work_file.read_text(encoding="utf-8"), work_sentinel)
        self.assertEqual(self.last_file.read_text(encoding="utf-8"), last_sentinel)

        # Malformed JSON, non-UTF-8, wrong status, jobs_unreadable, missing jobs
        bad_payloads: list[dict | str | bytes] = [
            "{not valid json",
            b"\xff\xfe\xfd",
            "[" * 20000 + "]" * 20000,
            {"status": "error", "error": "broker down"},
            {"status": "ok", "jobs_unreadable": "cron store unavailable"},
            {"status": "ok", "jobs": "not-a-list"},
        ]
        for payload in bad_payloads:
            with self.subTest(payload=repr(payload)[:40]):
                self.set_pulse(payload, exit_code=0)
                code, out, _ = self.run_cli()
                self.assertEqual(code, 1)
                self.assertEqual(out, {"error": "pulse_failed"})
                self.assertEqual(self.work_file.read_text(encoding="utf-8"), work_sentinel)
                self.assertEqual(self.last_file.read_text(encoding="utf-8"), last_sentinel)

        # Missing TEENY_CLI
        code, out, _ = self.run_cli(env_overrides={"TEENY_CLI": None})
        self.assertEqual(code, 1)
        self.assertEqual(out, {"error": "pulse_failed"})

        # Timeout (default PULSE_TIMEOUT_SECS is 60; verify TimeoutExpired path with short timeout)
        self.assertEqual(oj.PULSE_TIMEOUT_SECS, 60)
        self.set_pulse({"status": "ok", "jobs": []}, exit_code=0, sleep_secs=2.0)
        code, out, _ = self.run_inproc(timeout=0.15)
        self.assertEqual(code, 1)
        self.assertEqual(out, {"error": "pulse_failed"})
        self.assertEqual(self.work_file.read_text(encoding="utf-8"), work_sentinel)
        self.assertEqual(self.last_file.read_text(encoding="utf-8"), last_sentinel)

    def test_missing_or_invalid_cron_file_exits_1_with_cron_unreadable(self) -> None:
        work_sentinel, last_sentinel = self._seed_existing_outputs()
        self.set_pulse({"status": "ok", "jobs": [{"id": "x", "name": "x", "runs": 1, "failures": 0}]})

        # Missing brain/cron.toml
        missing = self.root / "missing.toml"
        code, out, _ = self.run_cli("--cron", str(missing))
        self.assertEqual(code, 1)
        self.assertEqual(out, {"error": "cron_unreadable", "file": str(missing)})
        self.assertEqual(self.work_file.read_text(encoding="utf-8"), work_sentinel)
        self.assertEqual(self.last_file.read_text(encoding="utf-8"), last_sentinel)

        # Missing evals/cron.pinned.toml
        missing_pinned = self.root / "missing.pinned.toml"
        code, out, _ = self.run_cli("--pinned", str(missing_pinned))
        self.assertEqual(code, 1)
        self.assertEqual(out, {"error": "cron_unreadable", "file": str(missing_pinned)})

        # Invalid TOML syntax
        bad_toml = self.root / "bad.toml"
        bad_toml.write_text("[jobs.broken\nschedule = ???\n", encoding="utf-8")
        code, out, _ = self.run_cli("--cron", str(bad_toml))
        self.assertEqual(code, 1)
        self.assertEqual(out, {"error": "cron_unreadable", "file": str(bad_toml)})

        # Non-table jobs key
        bad_jobs = self.root / "bad_jobs.toml"
        bad_jobs.write_text('jobs = "oops"\n', encoding="utf-8")
        code, out, _ = self.run_cli("--pinned", str(bad_jobs))
        self.assertEqual(code, 1)
        self.assertEqual(out, {"error": "cron_unreadable", "file": str(bad_jobs)})

    def test_missing_or_corrupt_last_json_marks_all_orphans_new_and_rewrites(self) -> None:
        self.set_pulse({
            "status": "ok",
            "jobs": [
                {"id": "24a89a05", "name": "ghost-1", "runs": 2, "failures": 0},
                {"id": "eaa2b49b", "name": None, "runs": 1, "failures": 1},
            ],
        })

        # Missing last.json
        self.assertFalse(self.last_file.exists())
        code, out, _ = self.run_cli()
        self.assertEqual(code, 10)
        self.assertTrue(all(o["new"] for o in out["orphans"]))
        self.assertEqual(
            json.loads(self.last_file.read_text(encoding="utf-8"))["orphan_ids"],
            ["24a89a05", "eaa2b49b"],
        )

        # Corrupt last.json variants (malformed JSON, non-UTF-8, bad schema)
        for corrupt in (b"{broken json", b"\xff\xfe", b'{"orphan_ids": "not-a-list"}', b'{"orphan_ids": [123]}'):
            with self.subTest(corrupt=corrupt):
                self.last_file.write_bytes(corrupt)
                code, out, _ = self.run_cli()
                self.assertEqual(code, 10)
                self.assertTrue(all(o["new"] for o in out["orphans"]))
                rewritten = json.loads(self.last_file.read_text(encoding="utf-8"))
                self.assertEqual(rewritten["orphan_ids"], ["24a89a05", "eaa2b49b"])

    def test_unwritable_work_or_last_file_prints_write_failed_and_exits_by_orphan_count(self) -> None:
        # Use an existing regular file as the parent path so writes fail cleanly on
        # Linux (even as root) and Windows alike.
        blocker = self.root / "not_a_dir"
        blocker.write_text("blocker", encoding="utf-8")
        _, last_sentinel = self._seed_existing_outputs()

        # Unwritable work file with 1 orphan -> exit 10 + "write": "failed"
        # and last.json must NOT be updated when the report write fails.
        self.set_pulse({
            "status": "ok",
            "jobs": [{"id": "24a89a05", "name": "ghost", "runs": 1, "failures": 0}],
        })
        code, out, _ = self.run_cli("--work-file", str(blocker / "orphan-jobs.json"))
        self.assertEqual(code, 10)
        self.assertEqual(out["write"], "failed")
        self.assertEqual(len(out["orphans"]), 1)
        self.assertEqual(self.last_file.read_text(encoding="utf-8"), last_sentinel)

        # Scheduled mode returns non-zero (1) on unwritable work file (with orphans)
        # and leaves last.json untouched.
        code_sched_work, out_sched_work, _ = self.run_cli(
            "scheduled", "--work-file", str(blocker / "orphan-jobs.json")
        )
        self.assertEqual(code_sched_work, 1)
        self.assertEqual(out_sched_work["write"], "failed")
        self.assertEqual(self.last_file.read_text(encoding="utf-8"), last_sentinel)

        # Unwritable last.json with 0 orphans -> direct CLI exits 0 + "write": "failed",
        # while scheduled mode exits 1 so cron surfaces stale state.
        self.set_pulse({
            "status": "ok",
            "jobs": [{"id": "j-hb", "name": "heartbeat", "runs": 5, "failures": 0}],
        })
        code, out, _ = self.run_cli("--last-file", str(blocker / "last.json"))
        self.assertEqual(code, 0)
        self.assertEqual(out["write"], "failed")
        self.assertEqual(out["orphans"], [])

        code_sched_last, out_sched_last, _ = self.run_cli(
            "scheduled", "--last-file", str(blocker / "last.json")
        )
        self.assertEqual(code_sched_last, 1)
        self.assertEqual(out_sched_last["write"], "failed")
        self.assertEqual(out_sched_last["orphans"], [])

    def test_two_concurrent_runs_produce_valid_whole_json_files(self) -> None:
        self.set_pulse({
            "status": "ok",
            "jobs": [
                {"id": "j-hb", "name": "heartbeat", "runs": 10, "failures": 0},
                {"id": "24a89a05", "name": "ghost-a", "runs": 3, "failures": 1},
                {"id": "eaa2b49b", "name": None, "runs": 1, "failures": 0},
            ],
        })

        def invoke(_: int) -> tuple[int, dict | None, str]:
            return self.run_cli()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(invoke, i) for i in range(2)]
            results = [f.result() for f in futures]

        for code, out, err in results:
            self.assertEqual(code, 10, err)
            self.assertIsNotNone(out)
            self.assertNotIn("write", out)
            self.assertEqual([o["id"] for o in out["orphans"]], ["24a89a05", "eaa2b49b"])

        work_data = json.loads(self.work_file.read_text(encoding="utf-8"))
        last_data = json.loads(self.last_file.read_text(encoding="utf-8"))
        self.assertEqual([o["id"] for o in work_data["orphans"]], ["24a89a05", "eaa2b49b"])
        self.assertEqual(last_data["orphan_ids"], ["24a89a05", "eaa2b49b"])
        self.assertEqual(list(self.work_file.parent.glob("*.tmp")), [])
        self.assertEqual(list(self.last_file.parent.glob("*.tmp")), [])

    def test_bad_cli_arguments_exit_2(self) -> None:
        bad_argvs = [
            ["--unknown"],
            ["-h"],
            ["---hours=48"],
            ["--hours"],
            ["--hours", "--cron", str(self.cron_file)],
            ["--hours", "0"],
            ["--hours", "-1"],
            ["--hours", "169"],
            ["--hours", "abc"],
            ["--hours", "+48"],
            ["--hours", "4_8"],
            ["--hours", "\u0664\u0668"],
            ["--hours", "9" * 5000],
            ["hours="],
            ["scheduled=1"],
            ["--scheduled=true"],
            ["--now", "2026-12-31T06:20:00"],  # naive timestamp
            ["--now", "not-a-date"],
            ["--now", "0001-01-01T00:00:00+01:00"],  # UTC conversion underflow
            ["--now", "9999-12-31T23:59:59-01:00"],  # UTC conversion overflow
            ["--now", "0001-01-01T00:00:00Z", "--hours", "48"],  # cutoff underflow
            ["--cron", "bad\x00path"],
        ]
        for bad in bad_argvs:
            with self.subTest(argv=bad):
                stdout, stderr = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    code = oj.main(bad)
                self.assertEqual(code, 2)
                self.assertEqual(stdout.getvalue(), "")
                self.assertIn("usage:", stderr.getvalue())

    def test_overflowing_pulse_at_or_cutoff_returns_pulse_failed(self) -> None:
        for bad_at in ("0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00", "0001-01-01T00:00:00Z"):
            with self.subTest(at=bad_at):
                self.set_pulse({
                    "status": "ok",
                    "at": bad_at,
                    "jobs": [{"id": "x", "name": "ghost", "runs": 1, "failures": 0}],
                })
                code, out, _ = self.run_cli()
                self.assertEqual(code, 1)
                self.assertEqual(out, {"error": "pulse_failed"})

    def test_double_prefixed_pulse_job_is_not_hidden_as_declared(self) -> None:
        # bin/lib/pulse.py strips one `teeny.` prefix, so core job `teeny.teeny.gm`
        # appears as `{"job": "teeny.gm"}` and must still be flagged as an orphan.
        self.set_pulse({
            "status": "ok",
            "at": NOW_ISO,
            "days": 2,
            "jobs": [
                {"job": "gm", "runs": 1, "failed": 0},
                {"job": "teeny.gm", "runs": 2, "failed": 1},
                {"id": "raw-ok", "name": "teeny.gm", "runs": 1, "failures": 0},
                {"id": "raw-dup", "name": "teeny.teeny.gm", "runs": 3, "failures": 0},
            ],
        })
        code, out, err = self.run_cli()
        self.assertEqual(code, 10, err)
        self.assertEqual(out["ran"], 4)
        self.assertEqual(out["orphans"], [
            {"id": "raw-dup", "name": "teeny.teeny.gm", "runs": 3, "failures": 0, "new": True},
            {"id": "teeny.gm", "name": "teeny.gm", "runs": 2, "failures": 1, "new": True},
        ])

    def test_scheduled_mode_exits_0_with_orphans_while_preserving_error_exits(self) -> None:
        self.set_pulse({
            "status": "ok",
            "jobs": [{"id": "24a89a05", "name": "rogue", "runs": 2, "failures": 1}],
        })
        code, out, err = self.run_cli("scheduled")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(out["orphans"]), 1)
        self.assertEqual(out["orphans"][0]["id"], "24a89a05")
        self.assertEqual(json.loads(self.work_file.read_text(encoding="utf-8")), out)

        # Direct CLI (without `scheduled`) still exits 10 on orphans.
        code_direct, out_direct, _ = self.run_cli()
        self.assertEqual(code_direct, 10)
        self.assertFalse(out_direct["orphans"][0]["new"])

        # Scheduled mode still exits 1 when pulse fails or cron is unreadable.
        self.set_pulse({"status": "error", "error": "down"}, exit_code=1)
        code_err, out_err, _ = self.run_cli("scheduled")
        self.assertEqual(code_err, 1)
        self.assertEqual(out_err, {"error": "pulse_failed"})

    def test_default_cron_paths_resolve_to_repo_root_without_overrides(self) -> None:
        self.assertEqual(oj.REPO_ROOT, REPO)
        self.assertEqual(oj.DEFAULT_CRON, REPO / "brain" / "cron.toml")
        self.assertEqual(oj.DEFAULT_PINNED, REPO / "evals" / "cron.pinned.toml")
        self.set_pulse({
            "status": "ok",
            "at": NOW_ISO,
            "days": 2,
            "jobs": [
                {"job": "heartbeat", "runs": 10, "failed": 0},
                {"job": "health", "runs": 4, "failed": 0},
                {"job": "orphan-jobs", "runs": 1, "failed": 0},
                {"id": "24a89a05", "name": "undeclared-live", "runs": 2, "failures": 0},
            ],
        })
        # Run WITHOUT --cron or --pinned overrides (just like `bin/box orphan-jobs`).
        proc = subprocess.run(
            [
                sys.executable, "-I", str(TOOL),
                "--work-file", str(self.work_file),
                "--last-file", str(self.last_file),
                "--now", NOW_ISO,
            ],
            capture_output=True,
            text=True,
            env=self.base_env(),
            timeout=30,
        )
        self.assertEqual(proc.returncode, 10, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertGreater(out["declared"], 50)
        self.assertEqual(out["ran"], 4)
        self.assertEqual(out["orphans"], [
            {"id": "24a89a05", "name": "undeclared-live", "runs": 2, "failures": 0, "new": True},
        ])


class RepoIntegrationTest(unittest.TestCase):
    def test_cron_toml_schedules_orphan_jobs_and_passes_strict_policy(self) -> None:
        cron_path = REPO / "brain" / "cron.toml"
        pinned_path = REPO / "evals" / "cron.pinned.toml"
        jobs = tomllib.loads(cron_path.read_text(encoding="utf-8"))["jobs"]
        self.assertIn("orphan-jobs", jobs)
        job = jobs["orphan-jobs"]
        self.assertEqual(job["schedule"], "20 6 * * *")
        self.assertEqual(job.get("tz"), "UTC")
        self.assertEqual(job["command"], "bin/box orphan-jobs scheduled")
        # Validate the box tool entry and schedule directly (cross-platform).
        self.assertEqual(
            cron_policy._command(job, cron_path, pinned=False, where="jobs.orphan-jobs"),
            "bin/box orphan-jobs scheduled",
        )
        self.assertEqual(cron_policy.fire_minutes(job["schedule"], "jobs.orphan-jobs"), [6 * 60 + 20])
        if sys.platform != "win32":
            flat = cron_policy.load(cron_path, pinned_path, strict=True)
            names = {entry["name"] for entry in flat}
            self.assertIn("teeny.orphan-jobs", names)

    def test_docs_mind_and_hands_md_name_orphan_jobs_and_work_file(self) -> None:
        mind_doc = (REPO / "docs" / "mind.md").read_text(encoding="utf-8")
        self.assertIn("state/home/work/orphan-jobs.json", mind_doc)
        self.assertIn("orphan-jobs", mind_doc)
        hands_doc = (REPO / "docs" / "hands.md").read_text(encoding="utf-8")
        self.assertIn("state/home/work/orphan-jobs.json", hands_doc)
        self.assertIn("orphan-jobs", hands_doc)


if __name__ == "__main__":
    unittest.main()
