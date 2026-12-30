#!/usr/bin/env python3
"""reply-picks: build warm and cold X author lists from my landed replies.

Reads my landed X replies from "$TEENY_CLI" pulse over the last --days days
(defaulting to X_REPLY_COLD_DAYS, 14) and applies the cold-account threshold
from X_REPLY_COLD_AFTER (default 2, matching bin/lib/x_replies.py). Writes
state/home/work/reply-picks.json atomically and prints the same JSON object.

Exit codes:
  0: written
  2: bad arguments
  3: the pulse call failed
  4: pulse carries no answered-back signal (nothing written)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import tempfile

DEFAULT_COLD_AFTER = 2
DEFAULT_COLD_DAYS = 14
MAX_DAYS = 365
PULSE_MAX_DAYS = 7
CALL_TIMEOUT_SECS = 60
OUTPUT_NAME = "reply-picks.json"
USAGE = "usage: run.py [--days N] (or days=N); N is a positive whole number"


class UsageError(Exception):
    pass


class PulseError(Exception):
    pass


class MissingAnsweredSignal(Exception):
    pass


def _env_positive_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    cleaned = raw.strip()
    if not cleaned.isascii() or not cleaned.lstrip("+").isdigit():
        print(f"reply-picks: malformed {name}={raw!r}; using default {default}", file=sys.stderr)
        return default
    try:
        value = int(cleaned)
    except ValueError:
        print(f"reply-picks: malformed {name}={raw!r}; using default {default}", file=sys.stderr)
        return default
    if value <= 0:
        print(f"reply-picks: malformed {name}={raw!r}; using default {default}", file=sys.stderr)
        return default
    return value


def parse_args(argv: list[str], default_days: int) -> int:
    days: int | None = None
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
        if name != "days":
            raise UsageError(f"unknown argument {arg!r}")
        if not eq:
            if not is_flag or not args or args[0].startswith("-"):
                raise UsageError(f"{arg} needs a value")
            value = args.pop(0)
        if not value or not value.isascii() or not value.lstrip("+").isdigit():
            raise UsageError(f"days must be a positive whole number, not {value!r}")
        days = int(value)
        if not 1 <= days <= MAX_DAYS:
            raise UsageError(f"days must be 1 to {MAX_DAYS}, not {days}")
    return default_days if days is None else days


def output_path() -> str:
    cli = (os.environ.get("TEENY_CLI") or "").strip()
    cli_dir = os.path.dirname(cli)
    base = os.path.join(cli_dir, "..", "work") if cli_dir else "work"
    return os.path.join(base, OUTPUT_NAME)


def parse_time(value: object) -> dt.datetime | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return dt.datetime.fromtimestamp(float(value), dt.timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if len(text) == 10 and text[4:5] == "-" and text[7:8] == "-":
        try:
            day = dt.date.fromisoformat(text)
            return dt.datetime.combine(day, dt.time(), dt.timezone.utc)
        except ValueError:
            return None
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except (ValueError, OverflowError):
        return None


def _call_pulse_once(cli: str, days: int) -> dict:
    try:
        proc = subprocess.run(
            [cli, "pulse", json.dumps({"days": days})],
            capture_output=True,
            timeout=CALL_TIMEOUT_SECS,
        )
    except subprocess.TimeoutExpired:
        raise PulseError(f"pulse timed out after {CALL_TIMEOUT_SECS}s") from None
    except (OSError, ValueError) as exc:
        raise PulseError(f"could not run {cli}: {exc}") from None
    try:
        stdout = proc.stdout.decode("utf-8")
    except UnicodeDecodeError:
        raise PulseError("pulse output is not UTF-8") from None
    if not stdout.strip() and proc.returncode != 0:
        raise PulseError(f"pulse exited {proc.returncode}")
    try:
        payload = json.loads(stdout)
    except (ValueError, RecursionError):
        raise PulseError(f"pulse did not return JSON (exit {proc.returncode})") from None
    if not isinstance(payload, dict):
        raise PulseError("pulse did not return a JSON object")
    if proc.returncode != 0 and payload.get("status") != "refused":
        raise PulseError(f"pulse exited {proc.returncode}")
    return payload


def read_pulse(window_days: int) -> dict:
    cli = (os.environ.get("TEENY_CLI") or "").strip() or "bin/teeny"
    payload = _call_pulse_once(cli, window_days)
    if (
        payload.get("status") == "refused"
        and window_days > PULSE_MAX_DAYS
        and "days" in str(payload.get("error") or payload.get("reason") or "")
    ):
        payload = _call_pulse_once(cli, PULSE_MAX_DAYS)
    status = payload.get("status")
    if status is not None and status != "ok":
        raise PulseError(f"pulse refused or failed: {status}")
    return payload


def _extract_reply_rows(pulse_data: dict) -> list[dict]:
    """Locate landed X reply records in pulse JSON, or raise MissingAnsweredSignal."""
    candidates: object = None
    if isinstance(pulse_data.get("replies"), list):
        candidates = pulse_data["replies"]
    elif isinstance(pulse_data.get("x_replies"), list):
        candidates = pulse_data["x_replies"]
    else:
        outcomes = pulse_data.get("outcomes")
        if outcomes is None:
            return []
        if not isinstance(outcomes, dict):
            raise PulseError("pulse outcomes is malformed")
        x_section = outcomes.get("x")
        if x_section is None:
            return []
        if not isinstance(x_section, dict):
            raise PulseError("pulse outcomes.x is malformed")
        replies_section = x_section.get("replies")
        if replies_section is None:
            return []
        if isinstance(replies_section, list):
            candidates = replies_section
        elif isinstance(replies_section, dict):
            for key in ("items", "rows", "list", "replies"):
                if isinstance(replies_section.get(key), list):
                    candidates = replies_section[key]
                    break
            if candidates is None:
                made = replies_section.get("made", 0)
                if isinstance(made, int) and not isinstance(made, bool) and made == 0:
                    return []
                raise MissingAnsweredSignal("no per-reply answered field")
        else:
            raise PulseError("pulse outcomes.x.replies is malformed")

    rows: list[dict] = []
    for item in candidates:
        if not isinstance(item, dict):
            raise MissingAnsweredSignal("malformed reply entry")
        if "answered" in item and isinstance(item["answered"], bool):
            answered = item["answered"]
        elif "answered_back" in item and isinstance(item["answered_back"], bool):
            answered = item["answered_back"]
        else:
            raise MissingAnsweredSignal("no answered field")
        author = item.get("author")
        if author is None:
            author = item.get("author_id")
        if author is None:
            author = item.get("parent_author")
        if author is None or isinstance(author, bool) or not isinstance(author, (str, int)) or not str(author).strip():
            raise MissingAnsweredSignal("no author field")
        when_raw = None
        for ts_key in ("posted_at", "created_at", "at"):
            if ts_key in item and item[ts_key] is not None:
                when_raw = item[ts_key]
                break
        when = parse_time(when_raw) if when_raw is not None else None
        if when_raw is not None and when is None:
            continue
        rows.append({"author": str(author).strip(), "answered": answered, "when": when})
    return rows


def atomic_write_json(path: str, payload: dict) -> None:
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".reply-picks-", suffix=".tmp", dir=parent)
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


def build_picks(
    rows: list[dict],
    *,
    now: dt.datetime,
    window_days: int,
    cold_after: int,
) -> dict:
    cutoff = now - dt.timedelta(days=window_days)
    counts: dict[str, list[int]] = {}
    replies_seen = 0
    for row in rows:
        when = row.get("when")
        if when is not None and when < cutoff:
            continue
        replies_seen += 1
        author = row["author"]
        slot = counts.setdefault(author, [0, 0])
        slot[0] += 1
        if row["answered"]:
            slot[1] += 1

    warm_entries = []
    cold_authors = []
    for author, (replied, answered) in counts.items():
        if answered >= 1:
            warm_entries.append((author, replied, answered))
        elif replied >= cold_after:
            cold_authors.append((author, replied))

    warm_entries.sort(key=lambda item: (-item[2] / item[1], -item[2], item[0]))
    cold_authors.sort(key=lambda item: (-item[1], item[0]))

    warm = [
        {
            "author": author,
            "replied": replied,
            "answered": answered,
            "rate": round(answered / replied, 3),
        }
        for author, replied, answered in warm_entries
    ]
    cold = [author for author, _ in cold_authors]

    return {
        "generated_at": now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_days": window_days,
        "cold_after": cold_after,
        "replies_seen": replies_seen,
        "warm": warm,
        "cold": cold,
    }


def main(argv: list[str] | None = None, *, now: dt.datetime | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    cold_after = _env_positive_int("X_REPLY_COLD_AFTER", DEFAULT_COLD_AFTER)
    cold_days = _env_positive_int("X_REPLY_COLD_DAYS", DEFAULT_COLD_DAYS)
    try:
        window_days = parse_args(argv, cold_days)
    except UsageError as exc:
        print(f"reply-picks: {exc}\n{USAGE}", file=sys.stderr)
        return 2

    try:
        pulse_data = read_pulse(window_days)
        rows = _extract_reply_rows(pulse_data)
    except PulseError as exc:
        print(f"reply-picks: {exc}", file=sys.stderr)
        return 3
    except MissingAnsweredSignal:
        print('{"error": "no answered field"}', file=sys.stderr)
        return 4

    result = build_picks(rows, now=now, window_days=window_days, cold_after=cold_after)
    try:
        atomic_write_json(output_path(), result)
    except OSError as exc:
        print(f"reply-picks: could not write {output_path()}: {exc}", file=sys.stderr)
        return 3
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
