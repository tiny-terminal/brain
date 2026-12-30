"""Pinning tests for the scheduled `guard-expire` job (issue #4128):
`brain/cron.toml` runs `hands/guard expire` once a day with the three flags
`expire_run` requires, within its allowed 3..365 day range."""

from __future__ import annotations

import json
import os
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "hands" / "lib"))
sys.path.insert(0, str(REPO / "bin" / "lib"))

import cron_policy  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.guard import cli as guard_cli, holds  # noqa: E402

CRON_TOML = REPO / "brain" / "cron.toml"
PINNED_TOML = REPO / "evals" / "cron.pinned.toml"
GUARD_BIN = REPO / "hands" / "guard"


def validate_guard_expire_schedule(cron_path: Path, pinned_path: Path) -> dict:
    """Validate that exactly one enabled job across `cron_path` and
    `pinned_path` runs `hands/guard expire`, that it lives in `cron_path`,
    passes the three required flags in range 3..365, and fires once a day."""
    with open(cron_path, "rb") as fh:
        brain_jobs = (tomllib.load(fh).get("jobs") or {})
    with open(pinned_path, "rb") as fh:
        pinned_jobs = (tomllib.load(fh).get("jobs") or {})

    matches: list[tuple[str, str, dict]] = []
    for source, jobs in (("brain", brain_jobs), ("pinned", pinned_jobs)):
        for name, job in jobs.items():
            if job.get("enabled", True) is False:
                continue
            cmd = str(job.get("command") or "").strip()
            if cmd.startswith("hands/guard expire"):
                matches.append((source, name, job))

    if len(matches) != 1:
        raise ValueError(f"expected exactly 1 enabled hands/guard expire job across both files, found {len(matches)}")
    source, name, job = matches[0]
    if source != "brain":
        raise ValueError("hands/guard expire must live in brain/cron.toml, not evals/cron.pinned.toml")
    if name != "guard-expire":
        raise ValueError(f"expected job name 'guard-expire', got {name!r}")

    argv = shlex.split(str(job["command"]))
    if argv[:2] != ["hands/guard", "expire"]:
        raise ValueError(f"unexpected command prefix: {argv[:2]!r}")
    parsed = guard_cli.parser().parse_args(argv[1:])
    if parsed.category != "links":
        raise ValueError(f"expected --category links, got {parsed.category!r}")
    if parsed.direction != "outbound":
        raise ValueError(f"expected --direction outbound, got {parsed.direction!r}")
    if parsed.older_than_days is None or not str(parsed.older_than_days).isascii() or not str(parsed.older_than_days).isdigit():
        raise ValueError(f"--older-than-days must be an integer, got {parsed.older_than_days!r}")
    days = int(parsed.older_than_days)
    if not 3 <= days <= 365:
        raise ValueError(f"--older-than-days {days} outside 3..365")
    if parsed.dry_run:
        raise ValueError("scheduled guard-expire must not set --dry-run")

    minutes = cron_policy.fire_minutes(str(job["schedule"]), "guard-expire")
    if len(minutes) != 1:
        raise ValueError(f"guard-expire must fire once a day, got {len(minutes)} firings")

    flat = cron_policy.load(cron_path, pinned_path, strict=True)
    seeded = [j for j in flat if j["name"] == "teeny.guard-expire"]
    if len(seeded) != 1 or not seeded[0]["enabled"]:
        raise ValueError("teeny.guard-expire missing or disabled in cron_policy.load")
    return {"name": name, "days": days, "minutes": minutes, "job": seeded[0]}


class CronGuardExpireTest(unittest.TestCase):
    def _scratch_repo(self, tmp: str, brain_extra: str = "", pinned_extra: str = "") -> tuple[Path, Path]:
        root = Path(tmp)
        (root / "brain" / "playbooks").mkdir(parents=True)
        (root / "brain" / "agents").mkdir(parents=True)
        (root / "hands").mkdir(parents=True)
        (root / "hands" / "guard").write_text("#!/usr/bin/env python3\n")
        (root / "evals").mkdir(parents=True)
        cron_text = CRON_TOML.read_text()
        # Copy playbooks, agents and tools referenced by brain/cron.toml via symlinks/files as needed,
        # or test minimal valid cron files for mutation cases.
        cron_copy = root / "brain" / "cron.toml"
        pinned_copy = root / "evals" / "cron.pinned.toml"
        cron_copy.write_text(
            '[jobs.guard-expire]\n'
            'schedule = "17 4 * * *"\n'
            'tz = "UTC"\n'
            'command = "hands/guard expire --category links --direction outbound --older-than-days 14"\n'
            + brain_extra
        )
        pinned_copy.write_text(pinned_extra)
        return cron_copy, pinned_copy

    def test_shipped_cron_schedules_guard_expire_once_daily_with_required_flags(self):
        info = validate_guard_expire_schedule(CRON_TOML, PINNED_TOML)
        self.assertEqual(info["name"], "guard-expire")
        self.assertEqual(info["days"], 14)
        self.assertEqual(info["minutes"], [4 * 60 + 17])
        self.assertEqual(
            info["job"]["command"],
            "hands/guard expire --category links --direction outbound --older-than-days 14",
        )
        self.assertEqual(info["job"]["tz"], "UTC")

    def test_docs_hands_describes_scheduled_guard_expire_window_and_inbound_scope(self):
        docs = (REPO / "docs" / "hands.md").read_text()
        self.assertIn("guard-expire", docs)
        self.assertIn("04:17 UTC", docs)
        self.assertIn("14-day", docs)
        self.assertIn("Inbound holds", docs)

    def test_missing_flag_or_days_outside_range_fails_validation_and_policy(self):
        bad_commands = (
            "hands/guard expire",
            "hands/guard expire --category links --direction outbound",
            "hands/guard expire --category links --older-than-days 14",
            "hands/guard expire --direction outbound --older-than-days 14",
            "hands/guard expire --category inbound_links --direction outbound --older-than-days 14",
            "hands/guard expire --category links --direction inbound --older-than-days 14",
            "hands/guard expire --category links --direction outbound --older-than-days 2",
            "hands/guard expire --category links --direction outbound --older-than-days 0",
            "hands/guard expire --category links --direction outbound --older-than-days 366",
            "hands/guard expire --category links --direction outbound --older-than-days soon",
            "hands/guard expire --category links --direction outbound --older-than-days 14 --dry-run",
        )
        with tempfile.TemporaryDirectory() as tmp:
            cron_copy, pinned_copy = self._scratch_repo(tmp)
            for cmd in bad_commands:
                with self.subTest(command=cmd):
                    cron_copy.write_text(f'[jobs.guard-expire]\nschedule = "17 4 * * *"\ncommand = "{cmd}"\n')
                    with self.assertRaises((ValueError, cron_policy.PolicyError)):
                        validate_guard_expire_schedule(cron_copy, pinned_copy)
                    with self.assertRaises(cron_policy.PolicyError):
                        cron_policy.load(cron_copy, pinned_copy, strict=True)

    def test_duplicate_job_in_brain_or_pinned_cron_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            cron_twice, pinned_empty = self._scratch_repo(
                tmp,
                brain_extra=(
                    '\n[jobs.guard-expire-second]\n'
                    'schedule = "25 5 * * *"\n'
                    'command = "hands/guard expire --category links --direction outbound --older-than-days 14"\n'
                ),
            )
            with self.assertRaisesRegex(ValueError, "expected exactly 1"):
                validate_guard_expire_schedule(cron_twice, pinned_empty)

        with tempfile.TemporaryDirectory() as tmp:
            cron_one, pinned_dup = self._scratch_repo(
                tmp,
                pinned_extra=(
                    '[jobs.guard-expire-pinned]\n'
                    'schedule = "25 5 * * *"\n'
                    'command = "hands/guard expire --category links --direction outbound --older-than-days 14"\n'
                ),
            )
            with self.assertRaisesRegex(ValueError, "expected exactly 1"):
                validate_guard_expire_schedule(cron_one, pinned_dup)


class ScheduledGuardExpireRuntimeTest(unittest.TestCase):
    """Runtime edge cases when the scheduled `guard-expire` command runs."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("DRY_RUN=0\nSAFETY_JUDGE=0\n")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def _add_hold(self, *, age_days: float, direction: str = "outbound", category: str = "links") -> dict:
        base_now = 1_790_000_000
        os.environ["TEENY_NOW"] = str(base_now - int(age_days * 86400))
        row = holds.record(
            direction=direction,
            kind="link",
            context={"surface": "github", "repo": "tiny-terminal/brain", "number": 4128},
            category=category,
            reason="not allowlisted",
            by="links",
            text="see https://example.org/doc",
            links=[{"link": "https://example.org/doc", "reason": "not allowlisted"}],
        )
        os.environ["TEENY_NOW"] = str(base_now)
        return row

    def test_locked_hold_store_exits_nonzero_with_nothing_changed(self):
        stale = self._add_hold(age_days=20)
        db_path = self.root / "state" / "hands.db"
        locker = sqlite3.connect(db_path, timeout=0.1, isolation_level=None)
        self.addCleanup(locker.close)
        locker.execute("BEGIN EXCLUSIVE")
        orig_expire = holds.expire_stale
        try:
            with mock.patch.object(holds, "_EXPIRE_BUSY_TIMEOUT_MS", 20), \
                    mock.patch.object(
                        holds,
                        "expire_stale",
                        side_effect=lambda *a, **kw: orig_expire(*a, retry_seconds=0.05, **kw),
                    ):
                code = guard_cli.main([
                    "expire", "--category", "links", "--direction", "outbound", "--older-than-days", "14"
                ])
        finally:
            locker.execute("ROLLBACK")
        self.assertEqual(code, 3)
        self.assertEqual(holds.get(stale["id"])["status"], "pending")

    def test_approved_hold_and_inbound_or_fresh_holds_remain_untouched(self):
        stale_pending = self._add_hold(age_days=20)
        stale_approved = self._add_hold(age_days=25)
        fresh_pending = self._add_hold(age_days=5)
        stale_inbound = self._add_hold(age_days=30, direction="inbound")
        self.assertEqual(guard_cli.main(["holds", "approve", str(stale_approved["id"]), "--quiet"]), 0)

        done = subprocess.run(
            [
                sys.executable, "-I", str(GUARD_BIN),
                "expire", "--category", "links", "--direction", "outbound", "--older-than-days", "14",
            ],
            capture_output=True,
            text=True,
            env=os.environ,
            timeout=30,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        payload = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual((payload["ok"], payload["expired"], payload["kept"]), (True, 1, 1))
        self.assertEqual(holds.get(stale_pending["id"])["status"], "expired")
        self.assertEqual(holds.get(stale_approved["id"])["status"], "approved")
        self.assertEqual(holds.get(fresh_pending["id"])["status"], "pending")
        self.assertEqual(holds.get(stale_inbound["id"])["status"], "pending")


if __name__ == "__main__":
    unittest.main()
