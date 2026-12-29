#!/usr/bin/env python3
"""job-failures: turn pulse's per-job failure counts into work/job-failures.json."""

from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any

CALL_TIMEOUT_SECS = 30
DEFAULT_MIN_FAILED = 2


class WriteFailedError(Exception):
    pass


def now_utc() -> dt.datetime:
    raw = os.environ.get("JOB_FAILURES_NOW")
    if raw:
        parsed = parse_iso(raw)
        if parsed is not None:
            return parsed
    return dt.datetime.now(dt.timezone.utc)


def fmt_iso(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: Any) -> dt.datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def resolve_paths() -> tuple[Path, Path, Path, Path, Path]:
    """Return (box_dir, work_dir, cli_path, brain_cron, pinned_cron)."""
    repo_root = Path(os.environ.get("JOB_FAILURES_REPO") or Path(__file__).resolve().parents[3])
    cli = (os.environ.get("TEENY_CLI") or "").strip()
    if cli:
        home_dir = Path(cli).resolve().parent.parent
        state_root = home_dir.parent
    else:
        root = Path(os.environ.get("TEENY_ROOT") or repo_root)
        state_root = root / "state"
        home_dir = state_root / "home"
        cli = str(home_dir / "bin" / "teeny")

    box_override = (os.environ.get("JOB_FAILURES_BOX_DIR") or "").strip()
    if box_override:
        box_dir = Path(box_override)
    elif os.environ.get("TEENY_BOX") == "job-failures" and os.environ.get("HOME"):
        box_dir = Path(os.environ["HOME"])
    else:
        box_dir = state_root / "box" / "tools" / "job-failures"

    work_override = (os.environ.get("JOB_FAILURES_WORK_DIR") or "").strip()
    work_dir = Path(work_override) if work_override else (home_dir / "work")

    brain_cron = Path(os.environ.get("JOB_FAILURES_BRAIN_CRON") or (repo_root / "brain" / "cron.toml"))
    pinned_cron = Path(os.environ.get("JOB_FAILURES_PINNED_CRON") or (repo_root / "evals" / "cron.pinned.toml"))
    return box_dir, work_dir, Path(cli), brain_cron, pinned_cron


def load_cron_sets(brain_cron: Path, pinned_cron: Path) -> tuple[set[str], set[str], bool]:
    """Load job names from brain/cron.toml and evals/cron.pinned.toml; ok=False if either fails."""
    try:
        with open(brain_cron, "rb") as fh:
            mine = set(tomllib.load(fh).get("jobs") or {})
        with open(pinned_cron, "rb") as fh:
            pinned = set(tomllib.load(fh).get("jobs") or {})
        return mine, pinned, True
    except (OSError, tomllib.TOMLDecodeError, AttributeError):
        return set(), set(), False


def classify_job(job_name: str, mine: set[str], pinned: set[str], cron_ok: bool) -> str | None:
    """Match bin/lib/evolve_evidence.py failing() precedence: pinned -> mine -> ghost (or None if unparseable)."""
    if not cron_ok:
        return None
    short = job_name.removeprefix("teeny.")
    if short in pinned:
        return "pinned"
    if short in mine:
        return "mine"
    return "ghost"


def load_state(path: Path) -> dict[str, str]:
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        print(f"job-failures: unreadable state.json ({exc}), rebuilding", file=sys.stderr)
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        print("job-failures: corrupt state.json, rebuilding from scratch", file=sys.stderr)
        return {}
    if not isinstance(data, dict):
        print("job-failures: corrupt state.json root, rebuilding from scratch", file=sys.stderr)
        return {}
    jobs_map = data.get("jobs", data)
    if not isinstance(jobs_map, dict):
        print("job-failures: corrupt state.json jobs map, rebuilding from scratch", file=sys.stderr)
        return {}
    out: dict[str, str] = {}
    for k, v in jobs_map.items():
        if isinstance(k, str) and isinstance(v, str) and v.strip():
            out[k] = v.strip()
        elif isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("first_seen_at"), str):
            out[k] = v["first_seen_at"].strip()
        else:
            print("job-failures: corrupt entry in state.json, rebuilding from scratch", file=sys.stderr)
            return {}
    return out


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(payload, sort_keys=True) + "\n")
            os.replace(tmp_name, path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise WriteFailedError(f"cannot write {path}: {exc}") from None


def parse_args(argv: list[str]) -> int | None:
    min_failed = DEFAULT_MIN_FAILED
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--min-failed":
            if i + 1 >= len(argv):
                return None
            raw = argv[i + 1]
            i += 2
        elif tok.startswith("--min-failed="):
            raw = tok.split("=", 1)[1]
            i += 1
        elif tok.startswith("min-failed="):
            raw = tok.split("=", 1)[1]
            i += 1
        else:
            return None
        if not raw.isascii() or not raw.isdigit() or int(raw) < 1:
            return None
        min_failed = int(raw)
    return min_failed


def newest_failure_time(row: dict[str, Any]) -> str | None:
    failures = row.get("last_failures")
    if isinstance(failures, list):
        for item in failures:
            if isinstance(item, dict) and isinstance(item.get("at"), str) and item["at"].strip():
                return item["at"].strip()
            if isinstance(item, str) and item.strip():
                return item.strip()
    if isinstance(row.get("newest_failure_at"), str) and row["newest_failure_at"].strip():
        return row["newest_failure_at"].strip()
    if row.get("last") == "error" and isinstance(row.get("last_at"), str) and row["last_at"].strip():
        return row["last_at"].strip()
    return None


def compute_window_hours(pulse_data: dict[str, Any]) -> int:
    if not isinstance(pulse_data.get("window_hours"), bool) and isinstance(pulse_data.get("window_hours"), int):
        return pulse_data["window_hours"]
    at_dt = parse_iso(pulse_data.get("at"))
    since_dt = parse_iso(pulse_data.get("since"))
    if at_dt is not None and since_dt is not None and at_dt > since_dt:
        return max(1, round((at_dt - since_dt).total_seconds() / 3600))
    days = pulse_data.get("days")
    if not isinstance(days, bool) and isinstance(days, int) and days > 0:
        return days * 24
    return 24


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    min_failed = parse_args(args)
    if min_failed is None:
        print("usage: run.py [--min-failed N]", file=sys.stderr)
        return 2

    now = now_utc()
    ts = fmt_iso(now)
    box_dir, work_dir, cli, brain_cron, pinned_cron = resolve_paths()
    lock_path = box_dir / "lock"
    state_path = box_dir / "state.json"
    report_path = work_dir / "job-failures.json"
    timeout = float(os.environ.get("JOB_FAILURES_TIMEOUT") or CALL_TIMEOUT_SECS)

    try:
        box_dir.mkdir(parents=True, exist_ok=True)
        lock_fh = open(lock_path, "a+", encoding="utf-8")
    except OSError as exc:
        print(f"job-failures: cannot open lock {lock_path}: {exc}", file=sys.stderr)
        return 1

    try:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0

        try:
            proc = subprocess.run([str(cli), "pulse"], capture_output=True, timeout=timeout)
        except (subprocess.TimeoutExpired, OSError) as exc:
            print(f"job-failures: pulse failed: {exc}", file=sys.stderr)
            return 1
        if proc.returncode != 0:
            print(f"job-failures: pulse exited {proc.returncode}", file=sys.stderr)
            return 1

        try:
            pulse_data = json.loads(proc.stdout.decode("utf-8"))
        except ValueError:
            print("job-failures: pulse output is not JSON", file=sys.stderr)
            return 2
        if not isinstance(pulse_data, dict) or pulse_data.get("status") not in (None, "ok"):
            print("job-failures: pulse payload invalid", file=sys.stderr)
            return 2
        raw_jobs = pulse_data.get("jobs")
        if not isinstance(raw_jobs, list):
            if pulse_data.get("jobs_unreadable"):
                return 1
            print("job-failures: pulse missing jobs list", file=sys.stderr)
            return 2

        mine, pinned, cron_ok = load_cron_sets(brain_cron, pinned_cron)
        prev_state = load_state(state_path)
        new_state: dict[str, str] = {}
        listed_jobs: list[dict[str, Any]] = []
        ghosts: list[dict[str, Any]] = []
        skipped: list[str] = []

        for row in raw_jobs:
            if not isinstance(row, dict):
                continue
            raw_id = row.get("job")
            if not isinstance(raw_id, str) or not raw_id.strip():
                continue
            job_id = raw_id.strip()
            runs = row.get("runs")
            failed = row.get("failed")
            if (
                isinstance(runs, bool)
                or not isinstance(runs, int)
                or runs < 0
                or isinstance(failed, bool)
                or not isinstance(failed, int)
                or failed < 0
            ):
                skipped.append(job_id)
                continue
            if failed < min_failed or runs == 0 or failed * 2 < runs:
                continue
            kind = classify_job(job_id, mine, pinned, cron_ok)
            if kind == "ghost":
                ghosts.append({"job": job_id, "failed": failed})
                continue
            if job_id in prev_state:
                status = "ongoing"
                first_seen = prev_state[job_id]
            else:
                status = "new"
                first_seen = ts
            new_state[job_id] = first_seen
            listed_jobs.append(
                {
                    "job": job_id,
                    "runs": runs,
                    "failed": failed,
                    "newest_failure_at": newest_failure_time(row),
                    "kind": kind,
                    "status": status,
                    "first_seen_at": first_seen,
                }
            )

        recovered = [
            {"job": old_job, "first_seen_at": first_seen}
            for old_job, first_seen in sorted(prev_state.items())
            if old_job not in new_state
        ]

        report: dict[str, Any] = {
            "generated_at": ts,
            "window_hours": compute_window_hours(pulse_data),
            "jobs": listed_jobs,
            "recovered": recovered,
            "ghosts": ghosts,
        }
        if skipped:
            report["skipped"] = skipped

        try:
            atomic_write_json(report_path, report)
            atomic_write_json(state_path, {"jobs": new_state})
        except WriteFailedError as exc:
            print(f"job-failures: {exc}", file=sys.stderr)
            return 1

        print(json.dumps(report, sort_keys=True))
        return 0
    finally:
        lock_fh.close()


if __name__ == "__main__":
    sys.exit(main())
