#!/usr/bin/env python3
"""originals-count: how many original X posts I made on each UTC day.

An original is a post I wrote that is not a reply, not a retweet and not a
quote of my own post. A quote of someone else's post counts, and is counted
again under `quotes`. The rest of a thread (every tweet after the first) is a
reply to myself, so it does not count.

Where the posts come from: my public receipts in tiny-terminal/diary
(bin/lib/receipts.py). Every X post a hand recorded as sent is a line there,
with its id, its kind (x.post, x.quote, x.reply, x.thread) and its UTC time.
No key and no private ledger is needed. Boxed, each file is read through
"$TEENY_CLI" fetch, so it works with the box's network closed. Run by hand,
it reads raw.githubusercontent.com directly, or a local copy of the diary
(`--source DIR`, e.g. the mind's state/home/diary).

The receipts are published twice a day (bin/receipts, 09:00 and 21:00 UTC),
and a run can stall. So each day says whether it is `complete`: true only if
the newest published receipt is from after that day ended. A day that is not
complete gets `originals: null` and `so_far: N`, never a zero that looks
real. `total` and `zero_days` count complete days only.

    run.py [--days N] [--until DATE|yesterday] [--json] [--log] [--source DIR]
    run.py [--silence-hours N] [--source DIR]

The box passes plain words only, so each flag also has a word form:
`days=N`, `until=yesterday`, `json`, `log`, `source=DIR`, `silence-hours=N`. N is 1 to 30
(default 7). The window is the N UTC days that end on `until` (default
today), oldest first. `--log` appends the same JSON line to
<state/home>/work/originals-count.jsonl, the one folder of the mind's that a
tool may write. The daily job counts the last 7 days each time, so a day the
receipts caught up on late is counted again: for each date, the newest line
where it is complete holds its count.

Only lines up to the published head (head.json) count. A quote of a post
older than the days read is checked against the receipts of that post's own
day, which its X id gives (X ids carry their time).

`--silence-hours N` checks how long it has been since the newest original
(N positive hours, wall clock). It prints one JSON object and writes it
atomically to <state/home>/work/x-silence.json, keeping `since` in
state/box/tools/originals-count/silence.json; it posts nothing. Quiet hours
come from TEENY_QUIET_HOURS and are reported as `quiet_now` without changing
`silent`. The mode exits 10 when silent, 0 when not, 2 on bad arguments and
3 when the receipts read or either write fails (the flag files stay untouched
on a read failure).

Exit 0: counted (or not silent). Exit 2: bad arguments (usage on stderr).
Exit 3: a read failed, timed out (30 s) or gave malformed data; count mode
prints {"source_ok": false, "error": ...} and no counts. Exit 10: silent.

It reads and prints. It writes nothing to X.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

RAW = "https://raw.githubusercontent.com/tiny-terminal/diary/main/"
TIMEOUT = 30
MIN_DAYS, MAX_DAYS, DEFAULT_DAYS = 1, 30, 7
SILENCE_NAME = "x-silence.json"
SILENCE_STATE_NAME = "silence.json"
SILENCE_EXIT = 10
DEFAULT_TZ = "Asia/Kolkata"
DEFAULT_QUIET = (1, 7)
MAX_SILENCE_LOOKBACK_DAYS = 400
#: How many days before the window are also read, so a quote of one of my own
#: older posts is known to be a self-quote. A quote of anything older is
#: looked up by its id's own date (X ids carry their time), see quoted_days.
LOOKBACK_DAYS = 14
#: How many push days after a post its receipt may land in.
PUSH_SLACK_DAYS = 3
#: X's snowflake epoch, in ms: an id >> 22 is ms since then.
X_EPOCH_MS = 1288834974657
LOG_NAME = "originals-count.jsonl"
USAGE = ("usage: run.py [--days N] [--until YYYY-MM-DD|yesterday] [--json] [--log] [--source DIR]\n"
         "       (or the words days=N until=... json log source=DIR); N is 1 to 30\n"
         "       run.py [--silence-hours N] [--source DIR]  (or silence-hours=N source=DIR)")


class Usage(Exception):
    pass


class SourceError(Exception):
    pass


# --- arguments -------------------------------------------------------------------------------------------


_KNOWN_FLAGS = ("--days", "--until", "--source", "--json", "--log", "--silence-hours")


def parse_args(argv: list[str], today: dt.date) -> dict:
    opts = {"days": str(DEFAULT_DAYS), "until": None, "log": False, "source": None, "silence_hours": None}
    args = list(argv)
    while args:
        arg = args.pop(0)
        is_flag = arg.startswith("--")
        if arg.startswith("-") and not is_flag:
            raise Usage(f"unknown argument {arg!r}")
        raw = arg[2:] if is_flag else arg
        if raw.startswith("-"):
            raise Usage(f"unknown argument {arg!r}")
        name, eq, value = raw.partition("=")
        if name in ("json",) and not eq:
            continue  # the output is always JSON; kept so the documented call works
        if name == "log" and not eq:
            opts["log"] = True
            continue
        if name not in ("days", "until", "source", "silence-hours"):
            raise Usage(f"unknown argument {arg!r}")
        if not eq:
            if not is_flag or not args or args[0] in _KNOWN_FLAGS:
                raise Usage(f"{arg} needs a value")
            value = args.pop(0)
        if not value:
            raise Usage(f"{arg} needs a value")
        if name == "source" and "\x00" in value:
            raise Usage("source path cannot contain NUL bytes")
        if name == "silence-hours":
            try:
                hours = float(value)
            except ValueError:
                raise Usage(f"silence-hours must be a positive number, not {value!r}") from None
            if not math.isfinite(hours) or hours <= 0:
                raise Usage(f"silence-hours must be a positive number, not {value!r}")
            opts["silence_hours"] = int(hours) if hours.is_integer() else hours
            continue
        opts[name] = value
    if not opts["days"].isascii() or not opts["days"].isdigit():
        raise Usage(f"days must be a whole number, not {opts['days']!r}")
    try:
        days = int(opts["days"])
    except ValueError:
        raise Usage(f"days must be a whole number, not {opts['days']!r}") from None
    if not MIN_DAYS <= days <= MAX_DAYS:
        raise Usage(f"days must be {MIN_DAYS} to {MAX_DAYS}, not {days}")
    until = opts["until"]
    if until is None:
        end = today
    elif until == "yesterday":
        try:
            end = today - dt.timedelta(days=1)
        except OverflowError:
            raise Usage("until must leave room for the window, not 'yesterday'") from None
    else:
        try:
            end = dt.date.fromisoformat(until)
        except ValueError:
            raise Usage(f"until must be YYYY-MM-DD or yesterday, not {until!r}") from None
    try:
        # The window, its lookback, and the day after it must all be
        # representable dates; an extreme --until is a usage error,
        # not an OverflowError traceback in main/count.
        end - dt.timedelta(days=days - 1 + LOOKBACK_DAYS)
        end + dt.timedelta(days=1)
    except OverflowError:
        raise Usage(f"until must leave room for the window, not {end.isoformat()}") from None
    return {"days": days, "end": end, "log": opts["log"], "source": opts["source"],
            "silence_hours": opts["silence_hours"]}


# --- reading the receipts --------------------------------------------------------------------------------


def read_local(base: str, rel: str) -> str | None:
    path = os.path.join(base, rel)
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise SourceError(f"{rel}: {exc}") from None


def read_cli(cli: str, rel: str) -> str | None:
    try:
        p = subprocess.run([cli, "fetch", json.dumps({"url": RAW + rel})],
                           capture_output=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise SourceError(f"{rel}: timed out after {TIMEOUT} s") from None
    except (OSError, ValueError) as exc:
        raise SourceError(f"{rel}: {exc}") from None
    try:
        got = json.loads(p.stdout.decode("utf-8"))
    except RecursionError:
        # A broker answer nested deeper than this interpreter can parse
        # (3.11's json scanner recurses per level; 600-deep fails there)
        # is a source error, the same as an answer that is not JSON -
        # name the cause instead of crashing with a traceback.
        raise SourceError(f"{rel}: the broker's answer is nested too deeply") from None
    except ValueError:
        raise SourceError(f"{rel}: the broker's answer is not JSON (exit {p.returncode})") from None
    if not isinstance(got, dict) or got.get("status") != "ok":
        why = got.get("error") or got.get("reason") or got.get("status") if isinstance(got, dict) else got
        raise SourceError(f"{rel}: fetch refused or failed: {str(why)[:200]}")
    if got.get("http") == 404:
        return None
    if got.get("http") != 200:
        raise SourceError(f"{rel}: HTTP {got.get('http')}")
    if got.get("truncated"):
        raise SourceError(f"{rel}: the page was cut short")
    text = got.get("text")
    if text is None:
        return ""
    if not isinstance(text, str):
        raise SourceError(f"{rel}: the broker's text field is not a string")
    return text


def read_url(rel: str) -> str | None:
    try:
        with urllib.request.urlopen(RAW + rel, timeout=TIMEOUT) as resp:
            return resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise SourceError(f"{rel}: HTTP {exc.code}") from None
    except TimeoutError:
        raise SourceError(f"{rel}: timed out after {TIMEOUT} s") from None
    except (OSError, ValueError) as exc:
        raise SourceError(f"{rel}: {exc}") from None


def reader(source: str | None):
    """A function rel -> text, or None when the file does not exist."""
    if source:
        return lambda rel: read_local(source, rel)
    cli = os.environ.get("TEENY_CLI")
    if cli:
        return lambda rel: read_cli(cli, rel)
    return read_url


def _add_days_clamped(day: dt.date, delta: int) -> dt.date:
    return day + dt.timedelta(days=min(delta, (dt.date.max - day).days))


def _sub_days_clamped(day: dt.date, delta: int) -> dt.date:
    return day - dt.timedelta(days=min(delta, (day - dt.date.min).days))


def receipt_files(first: dt.date, last: dt.date) -> list[str]:
    """Each day's receipts file is named for the day it was pushed, which can
    be later than the day of the post, so every file up to LAST is read."""
    if last < first:
        return []
    return [
        f"receipts/{day:%Y}/{day:%m}/{day.isoformat()}.jsonl"
        for offset in range((last - first).days + 1)
        for day in (first + dt.timedelta(days=offset),)
    ]


def parse_time(value) -> dt.datetime | None:
    if not isinstance(value, str):
        return None
    try:
        when = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if when.tzinfo is None:
            return None
        return when.astimezone(dt.timezone.utc)
    except (ValueError, OverflowError):
        return None


def read_head(read) -> int:
    head_text = read("head.json")
    if head_text is None:
        raise SourceError("head.json is missing: the receipts are not published")
    if head_text.startswith("\ufeff"):
        head_text = head_text[1:]
    try:
        seq = json.loads(head_text)["seq"]
    except RecursionError:
        raise SourceError("head.json is nested too deeply") from None
    except (ValueError, TypeError, KeyError):
        raise SourceError("head.json is malformed") from None
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
        raise SourceError("head.json is malformed")
    return seq


def load(read, first: dt.date, last: dt.date, skip: set[str] = frozenset()) -> list[dict]:
    """Every receipt line in the files from FIRST to LAST, but those in SKIP.
    A line that is not a JSON object is malformed data."""
    lines: list[dict] = []
    for rel in receipt_files(first, last):
        if rel in skip:
            continue
        text = read(rel)
        if text is None:
            continue
        if text.startswith("\ufeff"):
            text = text[1:]
        for n, raw in enumerate(text.splitlines(), 1):
            if not raw.strip():
                continue
            try:
                row = json.loads(raw)
            except RecursionError:
                raise SourceError(f"{rel} line {n} is nested too deeply") from None
            except ValueError:
                raise SourceError(f"{rel} line {n} is not JSON") from None
            if not isinstance(row, dict):
                raise SourceError(f"{rel} line {n} is not a JSON object")
            lines.append(row)
    return lines


def x_id_date(post_id) -> dt.date | None:
    """The UTC day an X id was made on: ids are snowflakes with their time in them."""
    if isinstance(post_id, bool) or not isinstance(post_id, (str, int)):
        return None
    raw = str(post_id)
    if not raw or not raw.isascii() or not raw.isdigit():
        return None
    try:
        value = int(raw)
        if value <= 0:
            return None
        ms = (value >> 22) + X_EPOCH_MS
        return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).date()
    except (ValueError, OverflowError, OSError):
        return None


def quoted_days(lines: list[dict], start: dt.date, end: dt.date, first: dt.date) -> set[dt.date]:
    """The days, before FIRST, of the posts quoted by quotes in the window:
    their receipts must be read too, to know whether each quoted post is mine."""
    out = set()
    for row in lines:
        ref = row.get("ref") if isinstance(row.get("ref"), dict) else {}
        when = parse_time(row.get("at"))
        if row.get("kind") != "x.quote" or when is None or not start <= when.date() <= end:
            continue
        day = x_id_date(ref.get("quote_of"))
        if day is not None and day < first:
            out.add(day)
    return out


# --- counting --------------------------------------------------------------------------------------------


def parse_receipts(head_seq: int, lines: list[dict]) -> dict:
    """The published receipt rows, shared by the count and silence modes."""
    skipped = 0
    seen: set[str] = set()
    mine: set[str] = set()  # every X post id of mine, any kind, to spot self-quotes
    posts: list[tuple[dt.datetime, str, str, str | None]] = []  # (when, id, kind, quote_of)
    newest: dt.datetime | None = None
    for row in lines:
        when = parse_time(row.get("at"))
        kind = row.get("kind")
        seq = row.get("seq")
        if when is None or not isinstance(kind, str) or not kind or isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            skipped += 1
            continue
        if seq > head_seq:
            continue  # written but not yet published: neither counted nor coverage
        if newest is None or when > newest:
            newest = when
        if not kind.startswith("x."):
            continue
        ref = row.get("ref") if isinstance(row.get("ref"), dict) else {}
        post_id = ref.get("id")
        if isinstance(post_id, bool) or not isinstance(post_id, (str, int)) or not str(post_id):
            skipped += 1
            continue
        post_id = str(post_id)
        if kind in ("x.post", "x.quote", "x.reply", "x.thread"):
            mine.add(post_id)
        if post_id in seen:
            continue
        seen.add(post_id)
        quote_of = ref.get("quote_of")
        if isinstance(quote_of, bool) or not isinstance(quote_of, (str, int)) or not str(quote_of):
            quote_of_id = None
        else:
            quote_of_id = str(quote_of)
        posts.append((when, post_id, kind, quote_of_id))
    return {"skipped": skipped, "mine": mine, "posts": posts, "newest_receipt": newest}


def is_original(kind: str, quote_of: str | None, mine: set[str]) -> bool:
    return kind == "x.post" or (kind == "x.quote" and quote_of not in mine)


def newest_original(receipts: dict) -> dt.datetime | None:
    """The newest original post in parsed receipts, using count()'s rule."""
    return max((when for when, _pid, kind, quote_of in receipts["posts"]
                if is_original(kind, quote_of, receipts["mine"])), default=None)


def count(head_seq: int, lines: list[dict], start: dt.date, end: dt.date) -> dict:
    parsed = parse_receipts(head_seq, lines)
    skipped, mine, posts = parsed["skipped"], parsed["mine"], parsed["posts"]
    newest = max((x for x in (parsed["newest_receipt"], newest_original(parsed)) if x is not None), default=None)

    days = {
        start + dt.timedelta(days=offset): {"originals": 0, "quotes": 0, "ids": []}
        for offset in range((end - start).days + 1)
    }
    for when, post_id, kind, quote_of in sorted(posts):
        bucket = days.get(when.date())
        if bucket is None:
            continue
        if is_original(kind, quote_of, mine):
            bucket["originals"] += 1
            bucket["ids"].append(post_id)
            if kind == "x.quote":
                bucket["quotes"] += 1

    rows, total, zero_days, incomplete = [], 0, 0, 0
    for day, got in days.items():
        ends = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), dt.timezone.utc)
        complete = newest is not None and newest >= ends
        row = {"date": day.isoformat(), "complete": complete}
        if complete:
            row.update(got)
            total += got["originals"]
            zero_days += got["originals"] == 0
        else:
            row.update({"originals": None, "so_far": got["originals"], "quotes": got["quotes"], "ids": got["ids"]})
            incomplete += 1
        rows.append(row)
    return {"days": rows, "total": total, "zero_days": zero_days, "incomplete_days": incomplete,
            "skipped": skipped, "receipts_through": newest.strftime("%Y-%m-%dT%H:%M:%SZ") if newest else None,
            "source_ok": True}


def iso_utc(at: dt.datetime | None) -> str | None:
    return at.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if at is not None else None


def work_dir() -> str:
    return os.path.dirname(log_path())


def silence_output_path() -> str:
    return os.path.join(work_dir(), SILENCE_NAME)


def silence_state_path() -> str:
    return os.path.join(os.path.expanduser("~"), SILENCE_STATE_NAME)


def atomic_write_json(path: str, obj: dict) -> None:
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(obj, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def load_silence_state(path: str) -> tuple[dict | None, str | None]:
    """The stored stretch, or (None, warning) when missing or corrupt."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError, RecursionError):
        return None, "silence.json is corrupt or unreadable; rebuilding from this run"
    if not isinstance(data, dict):
        return None, "silence.json is corrupt or unreadable; rebuilding from this run"
    since = parse_time(data.get("since"))
    last = parse_time(data.get("last_original_at"))
    if ((data.get("since") is not None and since is None)
            or (data.get("last_original_at") is not None and last is None)):
        return None, "silence.json is corrupt or unreadable; rebuilding from this run"
    return {"since": since, "last_original_at": last}, None


def quiet_now(now: dt.datetime) -> tuple[bool, str | None]:
    """TEENY_QUIET_HOURS in bin/lib/rhythm.py's format; unset or malformed is false."""
    raw = (os.environ.get("TEENY_QUIET_HOURS") or "").strip()
    if not raw:
        return False, "TEENY_QUIET_HOURS is unset; quiet_now=false"
    if raw.lower() in ("off", "none", "0"):
        return False, None
    try:
        start, end = (int(x) for x in raw.split("-"))
    except ValueError:
        return False, "TEENY_QUIET_HOURS is malformed; quiet_now=false"
    if not (0 <= start <= 23 and 0 <= end <= 23):
        return False, "TEENY_QUIET_HOURS is malformed; quiet_now=false"
    if start == end:
        return False, None
    try:
        local = now.astimezone(ZoneInfo(os.environ.get("CALENDAR_TZ") or DEFAULT_TZ))
    except (ValueError, KeyError, ZoneInfoNotFoundError):
        local = now
    hour = local.hour
    return (start <= hour < end if start < end else (hour >= start or hour < end)), None


def run_silence(now: dt.datetime, read, threshold_hours: float) -> tuple[dict, int, list[str]]:
    warnings: list[str] = []
    today = now.astimezone(dt.timezone.utc).date()
    days_back = min(int(threshold_hours // 24) + LOOKBACK_DAYS + PUSH_SLACK_DAYS,
                    MAX_SILENCE_LOOKBACK_DAYS)
    first = _sub_days_clamped(today, days_back)
    last = _add_days_clamped(today, 1)
    head_seq = read_head(read)
    files = receipt_files(first, last)
    lines = load(read, first, last)
    scan_start = _sub_days_clamped(first, LOOKBACK_DAYS)
    for day in sorted(quoted_days(lines, scan_start, last, first)):
        slack_end = _add_days_clamped(day, PUSH_SLACK_DAYS)
        lines += load(read, day, slack_end, skip=set(files))
        files += receipt_files(day, slack_end)
    parsed = parse_receipts(head_seq, lines)
    last_original_at = newest_original(parsed)
    hours_since = max(0.0, (now - last_original_at).total_seconds() / 3600.0) if last_original_at else None
    silent = last_original_at is None or hours_since >= threshold_hours
    is_quiet, quiet_warning = quiet_now(now)
    if quiet_warning:
        warnings.append(quiet_warning)
    state, state_warning = load_silence_state(silence_state_path())
    if state_warning:
        warnings.append(state_warning)
    since = now
    if state is not None:
        stored_last = state["last_original_at"]
        advanced = (last_original_at is not None
                    and (stored_last is None or last_original_at > stored_last))
        if advanced:
            since = now if silent else None
            stored_last = last_original_at
        elif silent:
            since = state["since"] or now
        else:
            since = state["since"]
        new_state = {"since": iso_utc(since), "last_original_at": iso_utc(stored_last)}
    else:
        new_state = {"since": iso_utc(now) if silent else None,
                     "last_original_at": iso_utc(last_original_at)}
    out = {"checked_at": iso_utc(now), "last_original_at": iso_utc(last_original_at),
           "hours_since": hours_since, "silent": silent, "since": iso_utc(since) if silent else None,
           "threshold_hours": threshold_hours, "quiet_now": is_quiet}
    try:
        atomic_write_json(silence_state_path(), new_state)
        atomic_write_json(silence_output_path(), out)
    except (OSError, ValueError):
        return None, 3, ['{"error": "write"}']
    return out, SILENCE_EXIT if silent else 0, warnings


def _warning_lines(warnings: list[str]) -> None:
    for warning in warnings:
        prefix = "" if warning.startswith('{"error"') else "originals-count: "
        print(prefix + warning, file=sys.stderr)


# --- main ------------------------------------------------------------------------------------------------


def log_path() -> str:
    # Boxed: TEENY_CLI is <state/home>/bin/teeny, so work/ sits beside bin/.
    cli = os.environ.get("TEENY_CLI")
    base = os.path.join(os.path.dirname(cli), "..", "work") if cli else "work"
    return os.path.join(base, LOG_NAME)


def append_log(out: dict) -> None:
    path = log_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    prefix = ""
    try:
        with open(path, "rb") as existing:
            existing.seek(0, os.SEEK_END)
            if existing.tell() > 0:
                existing.seek(-1, os.SEEK_END)
                if existing.read(1) != b"\n":
                    prefix = "\n"
    except OSError:
        pass
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(prefix + json.dumps(out, sort_keys=True) + "\n")


def main(argv: list[str], now: dt.datetime | None = None, read=None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(dt.timezone.utc).date()
    try:
        opts = parse_args(argv, today)
    except Usage as exc:
        print(f"originals-count: {exc}\n{USAGE}", file=sys.stderr)
        return 2
    read = read or reader(opts["source"])
    if opts["silence_hours"] is not None:
        try:
            out, code, warnings = run_silence(now, read, opts["silence_hours"])
        except SourceError as exc:
            print(f"originals-count: {exc}", file=sys.stderr)
            return 3
        _warning_lines(warnings)
        if out is None:
            return code
        print(json.dumps(out, sort_keys=True))
        return code
    end = opts["end"]
    start = end - dt.timedelta(days=opts["days"] - 1)
    first = start - dt.timedelta(days=LOOKBACK_DAYS)
    try:
        head_seq = read_head(read)
        fetch_end = _add_days_clamped(max(end, today), 1)
        files = receipt_files(first, fetch_end)
        lines = load(read, first, fetch_end)
        for day in sorted(quoted_days(lines, start, end, first)):
            slack_end = _add_days_clamped(day, PUSH_SLACK_DAYS)
            lines += load(read, day, slack_end, skip=set(files))
            files += receipt_files(day, slack_end)
        out = count(head_seq, lines, start, end)
        # Readable receipts are not necessarily usable measurements. If the
        # publication pipeline has stalled before this whole window, preserve
        # the partial rows but make the scheduled run visibly fail instead of
        # reporting a healthy zero-measurement day forever.
        if not any(day["complete"] for day in out["days"]):
            out["coverage_ok"] = False
            out["error"] = "receipts do not completely cover any requested day"
            code = 4
        else:
            out["coverage_ok"] = True
            code = 0
    except SourceError as exc:
        out = {"source_ok": False, "error": str(exc)}
        code = 3
    out = {"at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), **out}
    print(json.dumps(out, sort_keys=True))
    if opts["log"]:
        try:
            append_log(out)
        except (OSError, ValueError) as exc:
            print(f"originals-count: could not append to {log_path()}: {exc}", file=sys.stderr)
            return code or 1
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
