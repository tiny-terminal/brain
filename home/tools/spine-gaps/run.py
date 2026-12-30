#!/usr/bin/env python3
"""spine-gaps: rebuild cron-lane outages from pulse receipts and report each once.

Reads per-run receipt timestamps through "$TEENY_CLI" pulse, finds consecutive
timestamps more than min_gap_min minutes apart (default 60) over the last days
days (default 14), checks state/home/work/spine-gaps-ack.json, and atomically
writes state/home/work/spine-gaps.json. Never imports or calls health.py or
catch_up.py.

Exit codes:
  0: ok (or skipped when another spine-gaps run holds the lock)
  1: pulse call failed or timed out, or output could not be written
  2: bad arguments
  3: pulse output is not valid JSON or carries no per-run timestamps
"""
from __future__ import annotations

import datetime as dt
import fcntl
import json
import math
import os
import subprocess
import sys
import tempfile

DEFAULT_MIN_GAP_MIN = 60
DEFAULT_DAYS = 14
MAX_DAYS = 365
PULSE_MAX_DAYS = 7
CALL_TIMEOUT_SECS = 60
OUTPUT_NAME = "spine-gaps.json"
ACK_NAME = "spine-gaps-ack.json"
USAGE = "usage: run.py [min_gap_min=60] [days=14] (or --min-gap-min N --days N)"


class UsageError(Exception):
    pass


class PulseCallError(Exception):
    pass


class NoRunTimesError(Exception):
    pass


def work_dir() -> str:
    cli = (os.environ.get("TEENY_CLI") or "").strip()
    cli_dir = os.path.dirname(cli)
    return os.path.normpath(os.path.join(cli_dir, "..", "work")) if cli_dir else "work"


def output_path() -> str:
    return os.path.join(work_dir(), OUTPUT_NAME)


def ack_path() -> str:
    return os.path.join(work_dir(), ACK_NAME)


def box_dir() -> str:
    override = (os.environ.get("SPINE_GAPS_BOX_DIR") or "").strip()
    if override:
        return override
    if os.environ.get("TEENY_BOX") == "spine-gaps" and os.environ.get("HOME"):
        return os.environ["HOME"]
    cli = (os.environ.get("TEENY_CLI") or "").strip()
    if cli:
        return os.path.normpath(os.path.join(os.path.dirname(cli), "..", "..", "box", "tools", "spine-gaps"))
    return os.path.join("state", "box", "tools", "spine-gaps")


def fmt_iso(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value: object) -> dt.datetime | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(float(value)):
            return None
        ts = float(value)
        # Heuristic: epoch milliseconds vs seconds
        if ts > 1e11:
            ts /= 1000.0
        try:
            return dt.datetime.fromtimestamp(ts, dt.timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except (ValueError, OverflowError):
        return None


def parse_args(argv: list[str]) -> tuple[int | float, int]:
    min_gap: int | float = DEFAULT_MIN_GAP_MIN
    days: int = DEFAULT_DAYS
    args = list(argv)
    while args:
        arg = args.pop(0)
        is_flag = arg.startswith("--")
        if arg.startswith("-") and not is_flag:
            raise UsageError(f"unknown argument {arg!r}")
        raw = arg[2:] if is_flag else arg
        if raw.startswith("-"):
            raise UsageError(f"unknown argument {arg!r}")
        name, eq, value = raw.partition("=")
        norm = name.replace("-", "_")
        if norm not in ("min_gap_min", "days"):
            raise UsageError(f"unknown argument {arg!r}")
        if not eq:
            if not is_flag or not args or args[0].startswith("-"):
                raise UsageError(f"{arg} needs a value")
            value = args.pop(0)
        if not value:
            raise UsageError(f"{arg} needs a value")
        if norm == "days":
            if not value.isascii() or not value.lstrip("+").isdigit():
                raise UsageError(f"days must be a whole number, not {value!r}")
            days = int(value)
            if not 1 <= days <= MAX_DAYS:
                raise UsageError(f"days must be 1 to {MAX_DAYS}, not {days}")
        else:
            try:
                parsed_gap = float(value)
            except ValueError:
                raise UsageError(f"min_gap_min must be a positive number, not {value!r}") from None
            if not math.isfinite(parsed_gap) or parsed_gap <= 0:
                raise UsageError(f"min_gap_min must be a positive number, not {value!r}")
            min_gap = int(parsed_gap) if (value.isascii() and value.lstrip("+").isdigit()) or parsed_gap.is_integer() else parsed_gap
    return min_gap, days


def atomic_write_json(path: str, payload: dict) -> None:
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".spine-gaps-", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def record_last_error(message: str, now: dt.datetime) -> None:
    err_path = os.path.join(box_dir(), "last_error.json")
    try:
        atomic_write_json(err_path, {"checked_at": fmt_iso(now), "error": message})
    except OSError:
        pass


def _invoke_pulse(cli: str, days: int) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            [cli, "pulse", json.dumps({"days": days})],
            capture_output=True,
            timeout=CALL_TIMEOUT_SECS,
        )
    except subprocess.TimeoutExpired:
        raise PulseCallError(f"pulse timed out after {CALL_TIMEOUT_SECS}s") from None
    except (OSError, ValueError) as exc:
        raise PulseCallError(f"could not run {cli}: {exc}") from None
    try:
        stdout = proc.stdout.decode("utf-8")
    except UnicodeDecodeError:
        raise NoRunTimesError("pulse output is not UTF-8 JSON") from None
    stderr = proc.stderr.decode("utf-8", errors="replace")
    return proc.returncode, stdout, stderr


def read_pulse(days: int) -> dict:
    cli = (os.environ.get("TEENY_CLI") or "").strip() or "bin/teeny"
    code, stdout, stderr = _invoke_pulse(cli, days)
    if code != 0 and not stdout.strip():
        raise PulseCallError(f"pulse exited {code}: {stderr.strip()[:200]}")
    try:
        data = json.loads(stdout)
    except (ValueError, RecursionError):
        if code != 0:
            raise PulseCallError(f"pulse exited {code}: {(stdout + stderr).strip()[:200]}") from None
        raise NoRunTimesError("pulse output is not valid JSON") from None
    if not isinstance(data, dict):
        raise NoRunTimesError("pulse output is not a JSON object")
    if (
        data.get("status") == "refused"
        and days > PULSE_MAX_DAYS
        and "days" in str(data.get("error") or data.get("reason") or "")
    ):
        code, stdout, stderr = _invoke_pulse(cli, PULSE_MAX_DAYS)
        if code != 0 and not stdout.strip():
            raise PulseCallError(f"pulse exited {code}: {stderr.strip()[:200]}")
        try:
            data = json.loads(stdout)
        except (ValueError, RecursionError):
            raise NoRunTimesError("pulse output is not valid JSON") from None
        if not isinstance(data, dict):
            raise NoRunTimesError("pulse output is not a JSON object")
    if code != 0:
        raise PulseCallError(f"pulse exited {code}")
    status = data.get("status")
    if status is not None and status != "ok":
        raise PulseCallError(f"pulse failed: {data.get('error') or status}")
    return data


def _normalize_job_name(raw: object) -> str:
    name = str(raw or "").strip() or "unknown"
    if "." not in name:
        return f"teeny.{name}"
    return name


def extract_run_events(pulse_data: dict) -> list[tuple[dt.datetime, str]]:
    """Extract (timestamp, job_name) pairs from pulse JSON, or raise NoRunTimesError.

    Note: bin/lib/pulse.py currently returns per-job summaries (`runs: <int>`,
    `last_at: <iso>`) without per-run timestamps; against that shape this
    function raises NoRunTimesError so the tool exits 3 with
    `{"error": "pulse_has_no_run_times"}`.
    """
    events: list[tuple[dt.datetime, str]] = []
    found_run_series = False

    for top_key in ("receipts", "runs", "job_runs"):
        top_list = pulse_data.get(top_key)
        if isinstance(top_list, list):
            found_run_series = True
            for item in top_list:
                if not isinstance(item, dict):
                    raise NoRunTimesError("malformed run receipt")
                ts = None
                for k in ("at", "finished_at", "started_at", "finished_ms", "started_ms", "ts"):
                    if k in item and item[k] is not None:
                        ts = parse_time(item[k])
                        break
                if ts is None:
                    raise NoRunTimesError("receipt missing timestamp")
                job = _normalize_job_name(item.get("job") or item.get("name"))
                events.append((ts, job))

    jobs_list = pulse_data.get("jobs")
    if isinstance(jobs_list, list):
        for job_entry in jobs_list:
            if not isinstance(job_entry, dict):
                continue
            job_name = _normalize_job_name(job_entry.get("job") or job_entry.get("name"))
            series = None
            for k in ("run_times", "receipts", "timestamps"):
                if isinstance(job_entry.get(k), list):
                    series = job_entry[k]
                    break
            if series is None and isinstance(job_entry.get("runs"), list):
                series = job_entry["runs"]
            if series is not None:
                found_run_series = True
                for entry in series:
                    if isinstance(entry, dict):
                        ts = None
                        for k in ("at", "finished_at", "started_at", "finished_ms", "started_ms", "ts"):
                            if k in entry and entry[k] is not None:
                                ts = parse_time(entry[k])
                                break
                    else:
                        ts = parse_time(entry)
                    if ts is None:
                        raise NoRunTimesError("job run entry missing timestamp")
                    events.append((ts, job_name))

    if not found_run_series:
        raise NoRunTimesError("pulse carries no per-run timestamps")
    return events


def load_acks(path: str) -> dict[str, int | None]:
    """Read spine-gaps-ack.json without ever modifying or deleting it."""
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
    except OSError:
        return {}
    stripped = raw.strip()
    if not stripped:
        return {}
    entries: list[object] = []
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, list):
            entries = parsed
        elif isinstance(parsed, dict):
            if isinstance(parsed.get("acks"), list):
                entries = parsed["acks"]
            elif "id" in parsed:
                entries = [parsed]
            else:
                return {}
        else:
            return {}
    except (ValueError, RecursionError):
        # Also allow newline-delimited JSON objects appended line by line,
        # provided every non-empty line is valid JSON.
        for line in stripped.splitlines():
            line_s = line.strip()
            if not line_s:
                continue
            try:
                item = json.loads(line_s)
            except (ValueError, RecursionError):
                return {}
            if not isinstance(item, dict):
                return {}
            entries.append(item)

    acks: dict[str, int | None] = {}
    for item in entries:
        if not isinstance(item, dict):
            continue
        gap_id = item.get("id")
        if not isinstance(gap_id, str) or not gap_id:
            continue
        issue = item.get("issue")
        if isinstance(issue, bool) or (issue is not None and not isinstance(issue, int)):
            issue = None
        acks[gap_id] = issue
    return acks


def compute_gaps(
    events: list[tuple[dt.datetime, str]],
    *,
    now: dt.datetime,
    window_days: int,
    min_gap_min: int | float,
    acks: dict[str, int | None],
) -> dict:
    window_start = now - dt.timedelta(days=window_days)
    relevant = [(ts, job) for ts, job in events if ts <= now]
    relevant.sort(key=lambda pair: pair[0])

    if not relevant:
        return {
            "checked_at": fmt_iso(now),
            "window_days": window_days,
            "min_gap_min": min_gap_min,
            "history_start": None,
            "history_short": True,
            "gaps": [],
        }

    oldest_ts = relevant[0][0]
    history_short = oldest_ts > window_start + dt.timedelta(minutes=float(min_gap_min))
    history_start = fmt_iso(oldest_ts)

    # Group distinct jobs by timestamp, keeping only timestamps relevant for in-window gaps
    by_time: list[tuple[dt.datetime, list[str]]] = []
    for ts, job in relevant:
        if by_time and by_time[-1][0] == ts:
            if job not in by_time[-1][1]:
                by_time[-1][1].append(job)
        else:
            by_time.append((ts, [job]))

    min_gap_secs = float(min_gap_min) * 60.0
    gaps: list[dict] = []
    for idx in range(len(by_time) - 1):
        start_ts, _ = by_time[idx]
        end_ts, jobs_after = by_time[idx + 1]
        if start_ts < window_start:
            continue
        delta_secs = (end_ts - start_ts).total_seconds()
        if delta_secs > min_gap_secs:
            gap_id = fmt_iso(start_ts)
            acked = gap_id in acks
            gaps.append({
                "id": gap_id,
                "start": gap_id,
                "end": fmt_iso(end_ts),
                "hours": round(delta_secs / 3600.0, 1),
                "first_jobs_after": list(jobs_after),
                "status": "acked" if acked else "new",
                "issue": acks[gap_id] if acked else None,
            })

    return {
        "checked_at": fmt_iso(now),
        "window_days": window_days,
        "min_gap_min": min_gap_min,
        "history_start": history_start,
        "history_short": history_short,
        "gaps": gaps,
    }


def main(argv: list[str] | None = None, *, now: dt.datetime | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    try:
        min_gap_min, window_days = parse_args(argv)
    except UsageError as exc:
        print(f"spine-gaps: {exc}\n{USAGE}", file=sys.stderr)
        return 2

    lock_dir = box_dir()
    try:
        os.makedirs(lock_dir, exist_ok=True)
        lock_file = open(os.path.join(lock_dir, "lock"), "a+", encoding="utf-8")
    except OSError as exc:
        print(f"spine-gaps: lock open failed: {exc}", file=sys.stderr)
        return 1

    with lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0

        try:
            pulse_data = read_pulse(window_days)
            events = extract_run_events(pulse_data)
        except PulseCallError as exc:
            record_last_error(str(exc), now)
            print(f"spine-gaps: {exc}", file=sys.stderr)
            return 1
        except NoRunTimesError:
            print(json.dumps({"error": "pulse_has_no_run_times"}))
            return 3

        acks = load_acks(ack_path())
        report = compute_gaps(
            events,
            now=now,
            window_days=window_days,
            min_gap_min=min_gap_min,
            acks=acks,
        )
        try:
            atomic_write_json(output_path(), report)
        except OSError as exc:
            record_last_error(f"write failed: {exc}", now)
            print(f"spine-gaps: could not write {output_path()}: {exc}", file=sys.stderr)
            return 1

        print(json.dumps(report))
        return 0


if __name__ == "__main__":
    sys.exit(main())
