#!/usr/bin/env python3
"""orphan-jobs: flag cron jobs running on my box that neither cron file declares.

Reads declared job names from brain/cron.toml and evals/cron.pinned.toml
(via tomllib), reads the `teeny.*` cron jobs listed by `$TEENY_CLI pulse` for
the last N hours (pulse currently omits unnamed/unprefixed jobs and mind wakes),
and reports any listed job without a matching declared name (handling any
unnamed row pulse returns with `"name": null`).

    run.py [--hours 48]

Plain word form (`hours=48`) is also accepted for `bin/box`. Optional overrides
(`--cron`, `--pinned`, `--work-file`, `--last-file`, `--now`) support manual
runs and deterministic tests.

Outputs:
- `state/home/work/orphan-jobs.json` (read by the mind)
- `state/box/tools/orphan-jobs/last.json` (previous run's orphan ids)

Exit codes:
- 0: no orphans
- 10: at least one orphan
- 1: pulse failed, timed out (60 s), or returned malformed JSON, or a cron file
     could not be read/parsed (existing output files left untouched)
- 2: bad arguments
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CRON = REPO_ROOT / "brain" / "cron.toml"
DEFAULT_PINNED = REPO_ROOT / "evals" / "cron.pinned.toml"
DEFAULT_HOURS = 48
MIN_HOURS = 1
MAX_HOURS = 168  # pulse covers up to 7 days
PULSE_TIMEOUT_SECS = 60
WORK_FILENAME = "orphan-jobs.json"
LAST_FILENAME = "last.json"

USAGE = (
    "usage: run.py [--hours N] [--scheduled] [--cron PATH] [--pinned PATH] "
    "[--work-file PATH] [--last-file PATH] [--now ISO]\n"
    f"       (or plain word forms hours=N scheduled ...); N is {MIN_HOURS} to {MAX_HOURS}"
)

_KNOWN_OPTIONS = ("hours", "cron", "pinned", "work-file", "last-file", "now")
_KNOWN_BOOL_FLAGS = ("scheduled",)
_KNOWN_FLAGS = frozenset(f"--{opt}" for opt in (*_KNOWN_OPTIONS, *_KNOWN_BOOL_FLAGS))


class UsageError(Exception):
    pass


class CronUnreadableError(Exception):
    def __init__(self, path: Path, detail: str) -> None:
        super().__init__(detail)
        self.path = path


class PulseFailedError(Exception):
    pass


def parse_iso(value: Any) -> dt.datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        when = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if when.tzinfo is None:
            return None
        return when.astimezone(dt.timezone.utc)
    except (ValueError, OverflowError):
        return None


def format_iso(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_args(argv: list[str]) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "hours": str(DEFAULT_HOURS),
        "scheduled": False,
        "cron": None,
        "pinned": None,
        "work-file": None,
        "last-file": None,
        "now": None,
    }
    args = list(argv)
    while args:
        arg = args.pop(0)
        if "\x00" in arg:
            raise UsageError("arguments cannot contain NUL bytes")
        is_flag = arg.startswith("--")
        if arg.startswith("-") and not is_flag:
            raise UsageError(f"unknown argument {arg!r}")
        raw = arg[2:] if is_flag else arg
        if raw.startswith("-"):
            raise UsageError(f"unknown argument {arg!r}")
        name, eq, value = raw.partition("=")
        if name in _KNOWN_BOOL_FLAGS:
            if eq:
                raise UsageError(f"{arg} does not take a value")
            opts[name] = True
            continue
        if name not in _KNOWN_OPTIONS:
            raise UsageError(f"unknown argument {arg!r}")
        if not eq:
            if not is_flag or not args or args[0] in _KNOWN_FLAGS:
                raise UsageError(f"{arg} needs a value")
            value = args.pop(0)
            if "\x00" in value:
                raise UsageError(f"{name} cannot contain NUL bytes")
        if not value:
            raise UsageError(f"{arg} needs a value")
        opts[name] = value

    raw_hours = opts["hours"]
    if not raw_hours.isascii() or not raw_hours.isdigit() or len(raw_hours) > 10:
        raise UsageError(f"hours must be a whole number, not {raw_hours!r}")
    hours = int(raw_hours)
    if not MIN_HOURS <= hours <= MAX_HOURS:
        raise UsageError(f"hours must be {MIN_HOURS} to {MAX_HOURS}, not {hours}")

    parsed_now: dt.datetime | None = None
    if opts["now"] is not None:
        parsed_now = parse_iso(opts["now"])
        if parsed_now is None:
            raise UsageError(f"now must be a timezone-aware ISO-8601 timestamp, not {opts['now']!r}")
        try:
            parsed_now - dt.timedelta(hours=hours)
        except OverflowError:
            raise UsageError(f"now must leave room for {hours} hours, not {opts['now']!r}") from None

    return {
        "hours": hours,
        "scheduled": opts["scheduled"],
        "cron": Path(opts["cron"]) if opts["cron"] else DEFAULT_CRON,
        "pinned": Path(opts["pinned"]) if opts["pinned"] else DEFAULT_PINNED,
        "work_file": Path(opts["work-file"]) if opts["work-file"] else default_work_path(),
        "last_file": Path(opts["last-file"]) if opts["last-file"] else default_last_path(),
        "now": parsed_now,
    }


def default_work_path() -> Path:
    cli = (os.environ.get("TEENY_CLI") or "").strip()
    cli_dir = os.path.dirname(cli)
    base = Path(cli_dir).parent / "work" if cli_dir else Path("work")
    return base / WORK_FILENAME


def default_last_path() -> Path:
    if os.environ.get("TEENY_BOX"):
        base = Path((os.environ.get("HOME") or "").strip() or os.getcwd())
        return base / LAST_FILENAME
    cli = (os.environ.get("TEENY_CLI") or "").strip()
    if cli:
        cli_path = Path(cli)
        if cli_path.parent.name == "bin" and cli_path.parent.parent.name == "home":
            return cli_path.parent.parent.parent / "box" / "tools" / "orphan-jobs" / LAST_FILENAME
    return Path.cwd() / LAST_FILENAME


def read_declared_jobs(cron_path: Path, pinned_path: Path) -> set[str]:
    declared: set[str] = set()
    for path in (cron_path, pinned_path):
        try:
            with open(path, "rb") as fh:
                doc = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError, ValueError) as exc:
            raise CronUnreadableError(path, str(exc)) from None
        if not isinstance(doc, dict):
            raise CronUnreadableError(path, "root is not a table")
        jobs = doc.get("jobs", {})
        if not isinstance(jobs, dict):
            raise CronUnreadableError(path, "[jobs] is not a table")
        for name, entry in jobs.items():
            if not isinstance(name, str) or not name.strip() or not isinstance(entry, dict):
                raise CronUnreadableError(path, f"invalid job entry {name!r}")
            declared.add(name.strip())
    return declared


def fetch_pulse(hours: int, timeout: float = PULSE_TIMEOUT_SECS) -> dict[str, Any]:
    cli = (os.environ.get("TEENY_CLI") or "").strip()
    if not cli or "\x00" in cli:
        raise PulseFailedError("TEENY_CLI is not set")
    # shortcut: frozen bin/lib/broker.py /pulse only takes whole days (1..7) and
    # bin/lib/pulse.py omits non-teeny.* rows and scheduler ids; upgrade once
    # the operator extends /pulse with exact hours, scheduler ids, and unnamed rows.
    days = max(1, min(7, math.ceil(hours / 24)))
    try:
        proc = subprocess.run(
            [cli, "pulse", json.dumps({"days": days})],
            capture_output=True,
            timeout=timeout,
        )
    except (subprocess.TimeoutExpired, OSError, ValueError, OverflowError) as exc:
        raise PulseFailedError(str(exc)) from None
    if proc.returncode != 0:
        raise PulseFailedError(f"pulse exited {proc.returncode}")
    try:
        text = proc.stdout.decode("utf-8")
        if text.startswith("\ufeff"):
            text = text[1:]
        data = json.loads(text)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise PulseFailedError(str(exc)) from None
    if not isinstance(data, dict):
        raise PulseFailedError("pulse response is not a JSON object")
    if "status" in data and data["status"] != "ok":
        raise PulseFailedError(f"pulse status {data['status']!r}")
    if "error" in data or "jobs_unreadable" in data:
        raise PulseFailedError("pulse reported unreadable jobs or error")
    jobs = data.get("jobs")
    if not isinstance(jobs, list) or not all(isinstance(item, dict) for item in jobs):
        raise PulseFailedError("pulse missing valid jobs list")
    return data


def _nonneg_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise PulseFailedError(f"invalid {field}: {value!r}")
    return value


def extract_ran_jobs(
    pulse_data: dict[str, Any],
    hours: int,
    explicit_now: dt.datetime | None,
) -> list[dict[str, Any]]:
    raw_at = pulse_data.get("at")
    if raw_at is not None:
        pulse_at = parse_iso(raw_at)
        if pulse_at is None:
            raise PulseFailedError(f"invalid pulse at timestamp: {raw_at!r}")
    else:
        pulse_at = None
    window_ref = pulse_at if pulse_at is not None else explicit_now
    if window_ref is not None:
        try:
            cutoff: dt.datetime | None = window_ref - dt.timedelta(hours=hours)
        except OverflowError:
            raise PulseFailedError("pulse window cutoff overflows datetime range") from None
    else:
        cutoff = None

    ran_jobs: list[dict[str, Any]] = []
    for item in pulse_data["jobs"]:
        if "runs" not in item:
            raise PulseFailedError("pulse job missing runs")
        runs = _nonneg_int(item["runs"], "runs")
        if "failures" in item:
            failures = _nonneg_int(item["failures"], "failures")
        elif "failed" in item:
            failures = _nonneg_int(item["failed"], "failed")
        else:
            failures = 0

        # `job` is already stripped of one `teeny.` prefix by bin/lib/pulse.py;
        # `name` carries the raw scheduler name and may still have one `teeny.` prefix.
        if "name" in item:
            raw_name = item["name"]
            name_already_stripped = False
        else:
            raw_name = item.get("job")
            name_already_stripped = True
        if raw_name is None:
            name: str | None = None
        elif isinstance(raw_name, str):
            name = raw_name.strip() or None
        else:
            raise PulseFailedError(f"invalid job name: {raw_name!r}")

        raw_id = item["id"] if "id" in item else item.get("job_id")
        if raw_id is None:
            job_id = name
        elif isinstance(raw_id, bool) or not isinstance(raw_id, (str, int)):
            raise PulseFailedError(f"invalid job id: {raw_id!r}")
        else:
            job_id = str(raw_id).strip() or name
        if not job_id:
            raise PulseFailedError("pulse job missing both id and name")

        if runs == 0:
            continue

        if cutoff is not None and item.get("last_at") is not None:
            last_at = parse_iso(item["last_at"])
            if last_at is None:
                raise PulseFailedError(f"invalid last_at: {item['last_at']!r}")
            if last_at < cutoff:
                continue

        ran_jobs.append({
            "id": job_id,
            "name": name,
            "name_already_stripped": name_already_stripped,
            "runs": runs,
            "failures": failures,
        })
    return ran_jobs


def load_last_orphan_ids(path: Path) -> set[str]:
    try:
        raw = path.read_bytes()
    except OSError:
        return set()
    try:
        text = raw.decode("utf-8")
        if text.startswith("\ufeff"):
            text = text[1:]
        data = json.loads(text)
    except (UnicodeDecodeError, ValueError, RecursionError):
        return set()
    if isinstance(data, dict):
        ids = data.get("orphan_ids")
        if isinstance(ids, list) and all(isinstance(x, str) and x for x in ids):
            return set(ids)
    return set()


def _replace_file(src: Path, dst: Path) -> None:
    if sys.platform != "win32":
        os.replace(src, dst)
        return
    # Windows can transiently raise PermissionError when concurrent runs replace the same file.
    for attempt in range(8):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 7 or dst.is_dir():
                raise
            time.sleep(0.01 * (attempt + 1))


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(payload, sort_keys=True) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(parent))
    tmp_path = Path(tmp_name)
    try:
        fh = os.fdopen(fd, "wb")
    except BaseException:
        os.close(fd)
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    try:
        with fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        _replace_file(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def is_declared(name: str | None, declared: set[str], *, already_stripped: bool = False) -> bool:
    if name is None:
        return False
    if already_stripped:
        return name in declared
    return name in declared or name.removeprefix("teeny.") in declared


def main(
    argv: list[str],
    now: dt.datetime | None = None,
    timeout: float = PULSE_TIMEOUT_SECS,
) -> int:
    try:
        opts = parse_args(argv)
    except UsageError as exc:
        print(f"orphan-jobs: {exc}\n{USAGE}", file=sys.stderr)
        return 2

    explicit_now = opts["now"] or now
    checked_dt = explicit_now if explicit_now is not None else dt.datetime.now(dt.timezone.utc)
    checked_at = format_iso(checked_dt)

    try:
        declared = read_declared_jobs(opts["cron"], opts["pinned"])
    except CronUnreadableError as exc:
        print(json.dumps({"error": "cron_unreadable", "file": str(exc.path)}, sort_keys=True))
        return 1

    try:
        pulse_data = fetch_pulse(opts["hours"], timeout=timeout)
        ran_jobs = extract_ran_jobs(pulse_data, opts["hours"], explicit_now)
    except PulseFailedError:
        print(json.dumps({"error": "pulse_failed"}, sort_keys=True))
        return 1

    prev_ids = load_last_orphan_ids(opts["last_file"])
    orphans = [
        {
            "id": job["id"],
            "name": job["name"],
            "runs": job["runs"],
            "failures": job["failures"],
            "new": job["id"] not in prev_ids,
        }
        for job in ran_jobs
        if not is_declared(job["name"], declared, already_stripped=job["name_already_stripped"])
    ]
    orphans.sort(key=lambda o: (o["id"], o["name"] or ""))

    result: dict[str, Any] = {
        "checked_at": checked_at,
        "hours": opts["hours"],
        "declared": len(declared),
        "ran": len(ran_jobs),
        "orphans": orphans,
    }
    last_payload: dict[str, Any] = {
        "checked_at": checked_at,
        "orphan_ids": sorted({o["id"] for o in orphans}),
    }

    write_failed = False
    try:
        atomic_write_json(opts["work_file"], result)
    except OSError:
        write_failed = True
    else:
        try:
            atomic_write_json(opts["last_file"], last_payload)
        except OSError:
            write_failed = True

    printed = {**result, "write": "failed"} if write_failed else result
    print(json.dumps(printed, sort_keys=True))
    if opts["scheduled"]:
        return 1 if write_failed else 0
    return 10 if orphans else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
