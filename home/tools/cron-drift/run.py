#!/usr/bin/env python3
"""cron-drift: compare each cron job's daily runs in pulse to its schedule.

Reads `$TEENY_CLI pulse`, subtracts the previous snapshot stored in
`state/box/tools/cron-drift/last.json`, accumulates per-UTC-day actual run
counts in `state/box/tools/cron-drift/days.json` (retaining 14 days), and
writes the last 7 finished UTC days to `state/home/work/cron-drift.json`.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tomllib
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

TOOL_NAME = "cron-drift"
LOCK_STALE_SECONDS = 30 * 60
KEEP_DAYS = 14
REPORT_DAYS = 7
PULSE_TIMEOUT_SECONDS = 30
USAGE = "usage: run.py [--now ISO8601]"


class PolicyFallbackError(Exception):
    pass


def _load_fire_minutes() -> tuple[Callable[[str, str], list[int]], type[Exception]]:
    """Import fire_minutes from bin/lib/cron_policy.py, with an inline fallback
    copy from bin/lib/cron_policy.py:170 if bin/lib is outside reach."""
    candidates = []
    if os.environ.get("TEENY_ROOT"):
        candidates.append(Path(os.environ["TEENY_ROOT"]) / "bin" / "lib")
    if os.environ.get("TEENY_TOOL_DIR"):
        candidates.append(Path(os.environ["TEENY_TOOL_DIR"]).resolve().parents[2] / "bin" / "lib")
    candidates.append(Path(__file__).resolve().parents[3] / "bin" / "lib")
    for lib_dir in candidates:
        if (lib_dir / "cron_policy.py").is_file():
            if str(lib_dir) not in sys.path:
                sys.path.insert(0, str(lib_dir))
            import cron_policy  # type: ignore[import-not-found]

            return cron_policy.fire_minutes, cron_policy.PolicyError

    # Fallback copy of bin/lib/cron_policy.py:140-175.
    import re

    def _field(spec: str, low: int, high: int, where: str) -> list[int]:
        values: set[int] = set()
        for item in spec.split(","):
            part, slash, step_s = item.partition("/")
            if slash and (not step_s.isdigit() or int(step_s) <= 0):
                raise PolicyFallbackError(f"{where}: invalid step in {spec!r}")
            step = int(step_s) if slash else 1
            if part == "*":
                start, end = low, high
            elif "-" in part:
                a, _, b = part.partition("-")
                if not (a.isdigit() and b.isdigit()):
                    raise PolicyFallbackError(f"{where}: unsupported field {spec!r}")
                start, end = int(a), int(b)
            elif re.fullmatch(r"\d+", part):
                start = int(part)
                end = high if step > 1 else start
            else:
                raise PolicyFallbackError(f"{where}: unsupported field {spec!r}")
            if not (low <= start <= end <= high):
                raise PolicyFallbackError(f"{where}: {spec!r} is outside {low}-{high}")
            values.update(range(start, end + 1, step))
        return sorted(values)

    def _fire_minutes(expr: str, where: str) -> list[int]:
        minute, hour = expr.split()[:2]
        return sorted(h * 60 + m for h in _field(hour, 0, 23, where) for m in _field(minute, 0, 59, where))

    return _fire_minutes, PolicyFallbackError


def parse_iso_utc(raw: str) -> dt.datetime:
    text = raw.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def parse_args(argv: list[str]) -> dt.datetime | None:
    now_raw: str | None = None
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg == "--now":
            if not args:
                raise ValueError("--now requires an ISO8601 timestamp")
            now_raw = args.pop(0)
        elif arg.startswith("--now="):
            now_raw = arg.split("=", 1)[1]
        elif arg.startswith("now="):
            now_raw = arg.split("=", 1)[1]
        else:
            raise ValueError(f"unknown argument {arg!r}")
    if now_raw is None:
        return None
    if not now_raw.strip():
        raise ValueError("--now requires an ISO8601 timestamp")
    return parse_iso_utc(now_raw)


def resolve_paths() -> tuple[Path, Path, Path, str]:
    """Return (repo_root, box_dir, work_file, teeny_cli)."""
    if os.environ.get("TEENY_ROOT"):
        repo = Path(os.environ["TEENY_ROOT"])
    elif os.environ.get("TEENY_TOOL_DIR"):
        repo = Path(os.environ["TEENY_TOOL_DIR"]).resolve().parents[2]
    else:
        repo = Path(__file__).resolve().parents[3]

    cli = os.environ.get("TEENY_CLI") or str(repo / "bin" / "teeny")

    if os.environ.get("CRON_DRIFT_BOX_DIR"):
        box_dir = Path(os.environ["CRON_DRIFT_BOX_DIR"])
    elif os.environ.get("TEENY_STATE"):
        box_dir = Path(os.environ["TEENY_STATE"]) / "box" / "tools" / TOOL_NAME
    elif os.environ.get("TEENY_BOX") == TOOL_NAME and os.environ.get("HOME"):
        box_dir = Path(os.environ["HOME"])
    else:
        box_dir = repo / "state" / "box" / "tools" / TOOL_NAME

    if os.environ.get("CRON_DRIFT_WORK_FILE"):
        work_file = Path(os.environ["CRON_DRIFT_WORK_FILE"])
    elif os.environ.get("TEENY_STATE"):
        work_file = Path(os.environ["TEENY_STATE"]) / "home" / "work" / "cron-drift.json"
    elif os.environ.get("TEENY_BOX") == TOOL_NAME and os.environ.get("TEENY_CLI"):
        work_file = Path(os.environ["TEENY_CLI"]).parent.parent / "work" / "cron-drift.json"
    else:
        work_file = repo / "state" / "home" / "work" / "cron-drift.json"

    return repo, box_dir, work_file, cli


def load_cron_jobs(cron_toml: Path, pinned_toml: Path | None = None) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    raw = cron_toml.read_text(encoding="utf-8")
    parsed = tomllib.loads(raw)
    jobs = parsed.get("jobs")
    if not isinstance(jobs, dict):
        raise ValueError("brain/cron.toml missing [jobs] table")
    brain_jobs: dict[str, dict[str, Any]] = {}
    for name, cfg in jobs.items():
        if isinstance(cfg, dict):
            brain_jobs[str(name)] = cfg

    pinned_jobs: dict[str, dict[str, Any]] = {}
    if pinned_toml is not None and pinned_toml.is_file():
        try:
            p_raw = pinned_toml.read_text(encoding="utf-8")
            p_parsed = tomllib.loads(p_raw)
            if isinstance(p_parsed.get("jobs"), dict):
                for name, cfg in p_parsed["jobs"].items():
                    if isinstance(cfg, dict):
                        pinned_jobs[str(name)] = cfg
        except (OSError, tomllib.TOMLDecodeError):
            pass
    return brain_jobs, pinned_jobs


def expected_fires_utc(
    expr: str,
    tz_name: str,
    day: dt.date,
    job_name: str,
    fire_minutes_fn: Callable[[str, str], list[int]] | None = None,
    policy_err: type[Exception] | None = None,
) -> int | None:
    """Count expected fires of EXPR in TZ_NAME that fall on UTC date DAY.
    Returns None when day/month/weekday fields are not `*` or syntax/tz cannot
    be expanded by fire_minutes."""
    if fire_minutes_fn is None or policy_err is None:
        fire_minutes_fn, policy_err = _load_fire_minutes()
    parts = expr.strip().split()
    if len(parts) != 5 or parts[2:] != ["*", "*", "*"]:
        return None
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return None
    try:
        local_minutes = fire_minutes_fn(expr, job_name)
    except (policy_err, ValueError, IndexError):
        return None
    if tz_name in ("", "UTC", "Etc/UTC"):
        return len(local_minutes)

    utc_instants: set[dt.datetime] = set()
    for offset in (-1, 0, 1):
        local_day = day + dt.timedelta(days=offset)
        for minute_of_day in local_minutes:
            local_dt = dt.datetime(
                local_day.year,
                local_day.month,
                local_day.day,
                minute_of_day // 60,
                minute_of_day % 60,
                tzinfo=tz,
            )
            utc_dt = local_dt.astimezone(dt.timezone.utc)
            if utc_dt.date() == day:
                utc_instants.add(utc_dt)
    return len(utc_instants)


def acquire_lock(lock_path: Path, now: dt.datetime) -> bool:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    now_ts = now.timestamp()
    for _ in range(2):
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            stale = False
            try:
                raw = lock_path.read_text(encoding="utf-8")
                info = json.loads(raw)
                if isinstance(info, dict) and isinstance(info.get("at"), (int, float)):
                    stale = (now_ts - float(info["at"])) > LOCK_STALE_SECONDS
                else:
                    raise ValueError("missing lock timestamp")
            except (OSError, ValueError):
                try:
                    mtime = lock_path.stat().st_mtime
                    ref_ts = now_ts if mtime <= now_ts + 1 else time.time()
                    stale = (ref_ts - mtime) > LOCK_STALE_SECONDS
                except OSError:
                    stale = True
            if not stale:
                return False
            try:
                lock_path.unlink()
            except OSError:
                return False
            continue
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"pid": os.getpid(), "at": now_ts}, fh)
            return True
    return False


def read_pulse_subprocess(cli: str) -> dict[str, Any]:
    proc = subprocess.run(
        [cli, "pulse"],
        capture_output=True,
        text=True,
        timeout=PULSE_TIMEOUT_SECONDS,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError("pulse command failed")
    data = json.loads(proc.stdout)
    if not isinstance(data, dict):
        raise RuntimeError("pulse output is not an object")
    return data


def parse_pulse_rows(data: Any) -> list[dict[str, Any]] | None:
    if not isinstance(data, dict) or data.get("jobs_unreadable"):
        return None
    rows = data.get("jobs")
    if not isinstance(rows, list) or not rows:
        return None
    parsed: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        job = row.get("job")
        runs = row.get("runs")
        if not isinstance(job, str) or not job or isinstance(runs, bool) or not isinstance(runs, int) or runs < 0:
            continue
        parsed.append({
            "job": job,
            "schedule": str(row.get("schedule") or ""),
            "off": bool(row.get("off", False)),
            "runs": runs,
        })
    return parsed or None


def _quarantine(path: Path) -> None:
    bad = Path(f"{path}.bad")
    try:
        os.replace(path, bad)
    except OSError:
        try:
            path.unlink()
        except OSError:
            pass


def load_last_snapshot(path: Path) -> tuple[dict[str, int] | None, bool]:
    """Return (snapshot_runs_or_None, was_corrupt)."""
    if not path.exists():
        return None, False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("last.json not dict")
        runs_obj = data.get("runs", data) if "runs" in data else data
        if not isinstance(runs_obj, dict):
            raise ValueError("last.json runs not dict")
        out: dict[str, int] = {}
        for k, v in runs_obj.items():
            if not isinstance(k, str) or isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise ValueError("invalid run count")
            out[k] = v
        return out, False
    except (OSError, ValueError):
        _quarantine(path)
        return None, True


def load_days_store(path: Path) -> tuple[dict[str, dict[str, Any]], set[str], dict[str, dict[str, Any]], bool]:
    """Return (days_map, seen_drift, observed_meta, was_corrupt)."""
    if not path.exists():
        return {}, set(), {}, False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("days.json not dict")
        raw_days = data.get("days", {})
        if not isinstance(raw_days, dict):
            raise ValueError("days field not dict")
        days_map: dict[str, dict[str, Any]] = {}
        for day_s, entry in raw_days.items():
            dt.date.fromisoformat(day_s)
            if not isinstance(entry, dict):
                raise ValueError("day entry not dict")
            runs = entry.get("runs", {})
            if not isinstance(runs, dict):
                raise ValueError("day runs not dict")
            clean_runs: dict[str, int] = {}
            for j, c in runs.items():
                if not isinstance(j, str) or isinstance(c, bool) or not isinstance(c, int) or c < 0:
                    raise ValueError("bad day run count")
                clean_runs[j] = c
            days_map[day_s] = {
                "runs": clean_runs,
                "partial": bool(entry.get("partial", False)),
                "reset": bool(entry.get("reset", False)),
                "off": dict(entry.get("off", {})) if isinstance(entry.get("off"), dict) else {},
            }
        raw_seen = data.get("seen_drift", [])
        if not isinstance(raw_seen, list) or not all(isinstance(x, str) for x in raw_seen):
            raise ValueError("seen_drift not list[str]")
        raw_meta = data.get("jobs_meta", {})
        meta = dict(raw_meta) if isinstance(raw_meta, dict) else {}
        return days_map, set(raw_seen), meta, False
    except (OSError, ValueError):
        _quarantine(path)
        return {}, set(), {}, True


def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=False) + "\n"
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def main(
    argv: list[str] | None = None,
    *,
    now: dt.datetime | None = None,
    pulse_reader: Callable[[], Any] | None = None,
    repo_root: Path | None = None,
    box_dir: Path | None = None,
    work_file: Path | None = None,
) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        parsed_now = parse_args(argv)
    except ValueError as exc:
        print(f"cron-drift: {exc}\n{USAGE}", file=sys.stderr)
        return 2

    current_now = (parsed_now or now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    def_repo, def_box, def_work, cli = resolve_paths()
    repo = repo_root or def_repo
    state_box = box_dir or def_box
    out_file = work_file or def_work

    cron_toml = repo / "brain" / "cron.toml"
    pinned_toml = repo / "evals" / "cron.pinned.toml"
    try:
        brain_jobs, pinned_jobs = load_cron_jobs(cron_toml, pinned_toml)
    except (OSError, tomllib.TOMLDecodeError, ValueError) as exc:
        print(f"cron-drift: brain/cron.toml unreadable or invalid: {exc}", file=sys.stderr)
        return 2

    lock_path = state_box / "run.lock"
    if not acquire_lock(lock_path, current_now):
        return 0

    try:
        try:
            raw_pulse = pulse_reader() if pulse_reader is not None else read_pulse_subprocess(cli)
        except (OSError, subprocess.SubprocessError, ValueError, RuntimeError):
            raw_pulse = None
        pulse_rows = parse_pulse_rows(raw_pulse)
        if pulse_rows is None:
            print("cron-drift: pulse has no per-job runs", file=sys.stderr)
            return 1

        last_path = state_box / "last.json"
        days_path = state_box / "days.json"
        prev_runs, last_corrupt = load_last_snapshot(last_path)
        days_map, seen_drift, jobs_meta, days_corrupt = load_days_store(days_path)

        today = current_now.date()
        today_s = today.isoformat()
        bucket = days_map.setdefault(today_s, {"runs": {}, "partial": False, "reset": False, "off": {}})
        if last_corrupt or days_corrupt:
            bucket["partial"] = True

        new_last_runs: dict[str, int] = {}
        for row in pulse_rows:
            jname = row["job"]
            cur_count = row["runs"]
            new_last_runs[jname] = cur_count
            jobs_meta[jname] = {"schedule": row["schedule"], "off": row["off"]}
            if row["off"]:
                bucket["off"][jname] = True

            if last_corrupt:
                delta = 0
            elif prev_runs is None:
                delta = cur_count
            else:
                prev_count = prev_runs.get(jname)
                if prev_count is None:
                    delta = cur_count
                elif cur_count < prev_count:
                    delta = cur_count
                    bucket["reset"] = True
                else:
                    delta = cur_count - prev_count
            bucket["runs"][jname] = bucket["runs"].get(jname, 0) + delta

        # Prune days older than KEEP_DAYS (14 days).
        cutoff = today - dt.timedelta(days=KEEP_DAYS)
        days_map = {
            d_s: val
            for d_s, val in days_map.items()
            if dt.date.fromisoformat(d_s) >= cutoff
        }
        seen_drift = {
            key for key in seen_drift
            if dt.date.fromisoformat(key.split(":", 1)[0]) >= cutoff
        }

        fire_minutes_fn, policy_err = _load_fire_minutes()

        # Union of configured brain jobs and jobs observed in pulse/days.
        all_job_names = sorted(
            set(brain_jobs)
            | set(jobs_meta)
            | {j for entry in days_map.values() for j in entry["runs"]}
        )

        def job_spec(jname: str) -> tuple[str, str, bool]:
            """Return (schedule, tz, disabled)."""
            if jname in brain_jobs:
                cfg = brain_jobs[jname]
                sched = str(cfg.get("schedule") or "")
                tz_s = str(cfg.get("tz") or "UTC")
                disabled = (cfg.get("enabled", True) is False) or bool(jobs_meta.get(jname, {}).get("off", False))
                return sched, tz_s, disabled
            if jname in pinned_jobs:
                cfg = pinned_jobs[jname]
                sched = str(cfg.get("schedule") or jobs_meta.get(jname, {}).get("schedule") or "")
                tz_s = str(cfg.get("tz") or "UTC")
                disabled = (cfg.get("enabled", True) is False) or bool(jobs_meta.get(jname, {}).get("off", False))
                return sched, tz_s, disabled
            meta = jobs_meta.get(jname, {})
            return str(meta.get("schedule") or ""), "UTC", bool(meta.get("off", False))

        unsupported_set: set[str] = set()
        for jname in all_job_names:
            sched, tz_s, _ = job_spec(jname)
            if expected_fires_utc(sched, tz_s, today, jname, fire_minutes_fn, policy_err) is None:
                unsupported_set.add(jname)

        report_days_out: list[dict[str, Any]] = []
        drift_out: list[dict[str, Any]] = []
        new_seen_drift = set(seen_drift)

        window_dates = [today - dt.timedelta(days=offset) for offset in range(REPORT_DAYS, 0, -1)]
        for d_obj in window_dates:
            d_s = d_obj.isoformat()
            stored = days_map.get(d_s)
            if stored is None:
                partial = True
                reset = False
                day_runs: dict[str, int] = {}
                day_off: dict[str, bool] = {}
            else:
                partial = bool(stored.get("partial", False))
                reset = bool(stored.get("reset", False))
                day_runs = stored.get("runs", {})
                day_off = stored.get("off", {})

            day_jobs_rows: list[dict[str, Any]] = []
            for jname in all_job_names:
                sched, tz_s, cfg_disabled = job_spec(jname)
                disabled = cfg_disabled or bool(day_off.get(jname, False))
                actual = int(day_runs.get(jname, 0))
                if jname in unsupported_set:
                    exp: int | None = None
                else:
                    exp = expected_fires_utc(sched, tz_s, d_obj, jname, fire_minutes_fn, policy_err)
                    if exp is None:
                        unsupported_set.add(jname)

                # Skip disabled, zero-run jobs from cluttering per-day rows while keeping every enabled job
                # and any disabled job that actually ran.
                if disabled and actual == 0 and jname not in day_runs:
                    continue

                kind: str | None = None
                if not partial and exp is not None or (not partial and disabled and actual > 0):
                    if disabled and actual > 0:
                        if jname not in unsupported_set:
                            kind = "disabled-ran"
                    elif exp is not None and exp >= 1:
                        if actual > 2 * exp:
                            kind = "over"
                        elif actual < 0.5 * exp and not reset:
                            kind = "under"

                is_drift = kind is not None
                day_jobs_rows.append({
                    "job": jname,
                    "expected": None if disabled and exp is not None and jname not in brain_jobs and not sched else exp,
                    "actual": actual,
                    "drift": is_drift,
                })
                if kind is not None:
                    drift_key = f"{d_s}:{jname}:{kind}"
                    is_new = drift_key not in new_seen_drift
                    new_seen_drift.add(drift_key)
                    drift_out.append({
                        "day": d_s,
                        "job": jname,
                        "expected": exp,
                        "actual": actual,
                        "kind": kind,
                        "new": is_new,
                    })

            report_days_out.append({
                "day": d_s,
                "partial": partial,
                "reset": reset,
                "jobs": day_jobs_rows,
            })

        report = {
            "generated": current_now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "days": report_days_out,
            "drift": drift_out,
            "unsupported": sorted(unsupported_set),
        }

        try:
            atomic_write_json(out_file, report)
        except OSError as exc:
            print(f"cron-drift: cannot write {out_file}: {exc}", file=sys.stderr)
            return 1

        atomic_write_json(
            days_path,
            {
                "days": days_map,
                "seen_drift": sorted(new_seen_drift),
                "jobs_meta": jobs_meta,
            },
        )
        atomic_write_json(
            last_path,
            {
                "at": current_now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "runs": new_last_runs,
            },
        )
        print(json.dumps(report))
        return 0
    finally:
        try:
            lock_path.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
