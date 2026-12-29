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

    run.py [--days N] [--until DATE|yesterday] [--json] [--log] [--slots] [--source DIR]

The box passes plain words only, so each flag also has a word form:
`days=N`, `until=yesterday`, `json`, `log`, `slots`, `source=DIR`. N is 1 to 30
(default 7). The window is the N UTC days that end on `until` (default
today), oldest first. `--log` appends the same JSON line to
<state/home>/work/originals-count.jsonl, the one folder of the mind's that a
tool may write. The daily job counts the last 7 days each time, so a day the
receipts caught up on late is counted again: for each date, the newest line
where it is complete holds its count. `--slots` (or `slots`) also buckets
each day's originals into the gm window (13:00:00Z to 13:59:59Z), catch-up
window (17:00:00Z to 17:59:59Z) and other hours, checks yesterday's `teeny.gm`
receipt via `$TEENY_CLI pulse`, records quiet-ok days in
`state/box/tools/originals-count/quiet-days.json` and writes the `slots`
object to `<state/home>/work/originals-slots.json`.

Only lines up to the published head (head.json) count. A quote of a post
older than the days read is checked against the receipts of that post's own
day, which its X id gives (X ids carry their time).

Exit 0: counted. Exit 2: bad arguments (usage on stderr), or with `slots`
when `originals-slots.json` or `quiet-days.json` cannot be written (after the
log line is written). Exit 3: a read failed, timed out (30 s) or gave
malformed data; it prints {"source_ok": false, "error": ...} and no counts.

It reads and prints. It writes nothing to X.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback outside POSIX
    fcntl = None  # type: ignore[assignment]

RAW = "https://raw.githubusercontent.com/tiny-terminal/diary/main/"
TIMEOUT = 30
MIN_DAYS, MAX_DAYS, DEFAULT_DAYS = 1, 30, 7
#: How many days before the window are also read, so a quote of one of my own
#: older posts is known to be a self-quote. A quote of anything older is
#: looked up by its id's own date (X ids carry their time), see quoted_days.
LOOKBACK_DAYS = 14
#: How many push days after a post its receipt may land in.
PUSH_SLACK_DAYS = 3
#: X's snowflake epoch, in ms: an id >> 22 is ms since then.
X_EPOCH_MS = 1288834974657
#: UTC hour windows [start, end) for the daily gm slot and its catch-up.
GM_WINDOW = (13, 14)
CATCHUP_WINDOW = (17, 18)
LOG_NAME = "originals-count.jsonl"
SLOTS_WORK_NAME = "originals-slots.json"
QUIET_DAYS_NAME = "quiet-days.json"
QUIET_DAYS_RETENTION = 30
USAGE = ("usage: run.py [--days N] [--until YYYY-MM-DD|yesterday] [--json] [--log] [--slots] [--source DIR]\n"
         "       (or the words days=N until=... json log slots source=DIR); N is 1 to 30")


class Usage(Exception):
    pass


class SourceError(Exception):
    pass


# --- arguments -------------------------------------------------------------------------------------------


_KNOWN_FLAGS = ("--days", "--until", "--source", "--json", "--log", "--slots")


def parse_args(argv: list[str], today: dt.date) -> dict:
    opts = {"days": str(DEFAULT_DAYS), "until": None, "log": False, "slots": False, "source": None}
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
        if name == "slots" and not eq:
            opts["slots"] = True
            continue
        if name not in ("days", "until", "source"):
            raise Usage(f"unknown argument {arg!r}")
        if not eq:
            if not is_flag or not args or args[0] in _KNOWN_FLAGS:
                raise Usage(f"{arg} needs a value")
            value = args.pop(0)
        if not value:
            raise Usage(f"{arg} needs a value")
        if name == "source" and "\x00" in value:
            raise Usage("source path cannot contain NUL bytes")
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
    return {"days": days, "end": end, "log": opts["log"], "slots": opts["slots"], "source": opts["source"]}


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


def _collect_posts(head_seq: int, lines: list[dict]) -> tuple[
    list[tuple[dt.datetime, str, str, str | None]],
    set[str],
    dt.datetime | None,
    int,
    int,
]:
    """Parse receipt lines up to head_seq. Returns (posts, mine, newest, skipped,
    unreadable_time_originals) so count() and slots share the exact same original rule."""
    skipped = 0
    seen: set[str] = set()
    mine: set[str] = set()  # every X post id of mine, any kind, to spot self-quotes
    posts: list[tuple[dt.datetime, str, str, str | None]] = []  # (when, id, kind, quote_of)
    bad_time_originals: list[tuple[str | None, str, str | None]] = []
    newest: dt.datetime | None = None
    for row in lines:
        when = parse_time(row.get("at"))
        kind = row.get("kind")
        seq = row.get("seq")
        if when is None or not isinstance(kind, str) or not kind or isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            skipped += 1
            if (when is None and isinstance(kind, str) and kind in ("x.post", "x.quote")
                    and not isinstance(seq, bool) and isinstance(seq, int) and 0 <= seq <= head_seq):
                ref = row.get("ref") if isinstance(row.get("ref"), dict) else {}
                post_id = ref.get("id")
                pid = (None if isinstance(post_id, bool) or not isinstance(post_id, (str, int)) or not str(post_id)
                       else str(post_id))
                quote_of = ref.get("quote_of")
                qof = (None if isinstance(quote_of, bool) or not isinstance(quote_of, (str, int)) or not str(quote_of)
                       else str(quote_of))
                bad_time_originals.append((pid, kind, qof))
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

    skipped_originals = 0
    seen_bad_ids: set[str] = set()
    for pid, kind, qof in bad_time_originals:
        if pid is not None and (pid in seen or pid in seen_bad_ids):
            continue
        if kind == "x.post" or (kind == "x.quote" and qof not in mine):
            skipped_originals += 1
            if pid is not None:
                seen_bad_ids.add(pid)
    return posts, mine, newest, skipped, skipped_originals


def count(head_seq: int, lines: list[dict], start: dt.date, end: dt.date) -> dict:
    posts, mine, newest, skipped, _ = _collect_posts(head_seq, lines)

    days = {
        start + dt.timedelta(days=offset): {"originals": 0, "quotes": 0, "ids": []}
        for offset in range((end - start).days + 1)
    }
    for when, post_id, kind, quote_of in sorted(posts):
        bucket = days.get(when.date())
        if bucket is None:
            continue
        if kind == "x.post" or (kind == "x.quote" and quote_of not in mine):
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


# --- slots -----------------------------------------------------------------------------------------------


def slot_days(head_seq: int, lines: list[dict], start: dt.date, end: dt.date) -> tuple[list[dict], int]:
    """Bucket originals in [start, end] into gm_window, catchup_window and other."""
    posts, mine, _, _, skipped_originals = _collect_posts(head_seq, lines)
    buckets = {
        start + dt.timedelta(days=offset): {"gm_window": 0, "catchup_window": 0, "other": 0}
        for offset in range((end - start).days + 1)
    }
    for when, _, kind, quote_of in sorted(posts):
        bucket = buckets.get(when.date())
        if bucket is None:
            continue
        if not (kind == "x.post" or (kind == "x.quote" and quote_of not in mine)):
            continue
        hour = when.hour
        if GM_WINDOW[0] <= hour < GM_WINDOW[1]:
            bucket["gm_window"] += 1
        elif CATCHUP_WINDOW[0] <= hour < CATCHUP_WINDOW[1]:
            bucket["catchup_window"] += 1
        else:
            bucket["other"] += 1
    rows = [
        {
            "date": day.isoformat(),
            "gm_window": got["gm_window"],
            "catchup_window": got["catchup_window"],
            "other": got["other"],
            "gm_empty": got["gm_window"] == 0,
        }
        for day, got in buckets.items()
    ]
    return rows, skipped_originals


def parse_gm_receipt(answer, now: dt.datetime | None = None) -> str:
    """Interpret a pulse payload's teeny.gm job entry as clean, failed or unknown.
    Silence (0 runs, missing entry, or unreadable pulse) is never clean. When
    NOW (or pulse timestamps) is available, require the pulse window to cover
    yesterday's gm window without mixing in today's gm run."""
    if not isinstance(answer, dict):
        return "unknown"
    if "status" in answer and answer.get("status") != "ok":
        return "unknown"
    jobs = answer.get("jobs")
    if not isinstance(jobs, list):
        return "unknown"

    p_since = None
    if "since" in answer and answer["since"] is not None:
        p_since = parse_time(answer["since"])
        if p_since is None:
            return "unknown"
    p_at = None
    if "at" in answer and answer["at"] is not None:
        p_at = parse_time(answer["at"])
        if p_at is None:
            return "unknown"

    ref_now = now.astimezone(dt.timezone.utc) if now is not None else p_at
    yesterday = None
    y_gm_start = y_gm_end = t_gm_start = None
    w_since = w_at = None
    if ref_now is not None:
        today = ref_now.date()
        if today <= dt.date.min:
            return "unknown"
        yesterday = today - dt.timedelta(days=1)
        y_gm_start = dt.datetime(yesterday.year, yesterday.month, yesterday.day, GM_WINDOW[0], 0, 0, tzinfo=dt.timezone.utc)
        y_gm_end = dt.datetime(yesterday.year, yesterday.month, yesterday.day, GM_WINDOW[1], 0, 0, tzinfo=dt.timezone.utc)
        t_gm_start = dt.datetime(today.year, today.month, today.day, GM_WINDOW[0], 0, 0, tzinfo=dt.timezone.utc)
        w_at = p_at or ref_now
        w_since = p_since or (w_at - dt.timedelta(hours=24))

    for row in jobs:
        if not isinstance(row, dict):
            continue
        name = row.get("job") if isinstance(row.get("job"), str) else row.get("name")
        if name not in ("gm", "teeny.gm"):
            continue
        runs = row.get("runs")
        failed = row.get("failed")
        if (isinstance(runs, bool) or not isinstance(runs, int) or runs < 0
                or isinstance(failed, bool) or not isinstance(failed, int) or failed < 0):
            return "unknown"
        if yesterday is not None:
            failures = row.get("last_failures")
            if isinstance(failures, list):
                for item in failures:
                    if isinstance(item, dict):
                        fat = parse_time(item.get("at"))
                        if fat is not None and fat.date() == yesterday:
                            return "failed"
            last_at = None
            if "last_at" in row and row["last_at"] is not None:
                last_at = parse_time(row["last_at"])
                if last_at is None or last_at.date() != yesterday:
                    return "unknown"
            assert w_since is not None and w_at is not None
            assert y_gm_start is not None and y_gm_end is not None and t_gm_start is not None
            if w_since > y_gm_start or w_at < y_gm_end:
                return "unknown"
            if w_at >= t_gm_start and (last_at is None or last_at.date() != yesterday):
                return "unknown"
        if failed > 0:
            return "failed"
        if runs >= 1:
            return "clean"
        return "unknown"
    return "unknown"


def read_gm_receipt(pulse=None, now: dt.datetime | None = None) -> str:
    """Read yesterday's teeny.gm receipt once from `$TEENY_CLI pulse` (default 1-day window)."""
    if pulse is not None:
        try:
            answer = pulse()
        except Exception:
            return "unknown"
        return parse_gm_receipt(answer, now=now)
    cli = (os.environ.get("TEENY_CLI") or "").strip()
    if not cli:
        return "unknown"
    try:
        proc = subprocess.run([cli, "pulse"], capture_output=True, timeout=TIMEOUT)
    except (subprocess.TimeoutExpired, OSError, ValueError, OverflowError):
        return "unknown"
    if proc.returncode != 0:
        return "unknown"
    try:
        answer = json.loads(proc.stdout.decode("utf-8"))
    except (RecursionError, ValueError):
        return "unknown"
    return parse_gm_receipt(answer, now=now)


def _valid_iso_date(value) -> dt.date | None:
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        day = dt.date.fromisoformat(value)
    except ValueError:
        return None
    return day if day.isoformat() == value else None


def work_dir() -> str:
    # Boxed: TEENY_CLI is <state/home>/bin/teeny, so work/ sits beside bin/.
    cli = os.environ.get("TEENY_CLI")
    return os.path.join(os.path.dirname(cli), "..", "work") if cli else "work"


def log_path() -> str:
    return os.path.join(work_dir(), LOG_NAME)


def slots_work_path() -> str:
    return os.path.join(work_dir(), SLOTS_WORK_NAME)


def quiet_days_path() -> str:
    # Boxed: HOME and cwd are state/box/tools/originals-count (writable in the jail).
    if os.environ.get("TEENY_BOX"):
        return os.path.join(os.environ.get("HOME") or ".", QUIET_DAYS_NAME)
    cli = os.environ.get("TEENY_CLI")
    if cli:
        return os.path.normpath(os.path.join(
            os.path.dirname(cli), "..", "..", "box", "tools", "originals-count", QUIET_DAYS_NAME))
    return QUIET_DAYS_NAME


def _write_json_atomic(path: str, payload: dict) -> None:
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    tmp = os.path.join(parent, f".{os.path.basename(path)}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, sort_keys=True) + "\n")
        for attempt in range(4):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if os.name != "nt" or os.path.isdir(path) or attempt == 3:
                    raise
                time.sleep(0.01)
    except (OSError, ValueError):
        with contextlib.suppress(OSError, ValueError):
            os.unlink(tmp)
        raise


def load_quiet_days(path: str, today: dt.date) -> tuple[list[str], bool]:
    """Read quiet-days.json, pruning dates older than QUIET_DAYS_RETENTION days.
    A corrupt file is moved aside as quiet-days.json.bad and seen_reset is True."""
    if not os.path.exists(path):
        return [], False
    corrupt = False
    dates: list[str] = []
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read().removeprefix("\ufeff")
        raw = json.loads(text)
    except (ValueError, RecursionError):
        corrupt = True
    else:
        items = raw.get("quiet_ok") if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            corrupt = True
        else:
            cutoff = today - dt.timedelta(days=min(QUIET_DAYS_RETENTION, (today - dt.date.min).days))
            seen: set[str] = set()
            for item in items:
                day = _valid_iso_date(item)
                if day is None:
                    corrupt = True
                    break
                if day >= cutoff:
                    seen.add(day.isoformat())
            if not corrupt:
                dates = sorted(seen)
    if corrupt:
        os.replace(path, path + ".bad")
        return [], True
    return dates, False


@contextlib.contextmanager
def _locked_quiet_state(path: str):
    """Hold an exclusive lock beside quiet-days.json for one read-modify-write."""
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    fd = os.open(path + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        else:  # pragma: no cover - Windows fallback when fcntl is absent
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            while True:
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.01)
        yield
    finally:
        if fcntl is None:  # pragma: no cover
            import msvcrt
            with contextlib.suppress(OSError):
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        os.close(fd)


def build_slots(
    head_seq: int,
    lines: list[dict],
    count_out: dict,
    start: dt.date,
    end: dt.date,
    today: dt.date,
    quiet_path: str,
    pulse=None,
    now: dt.datetime | None = None,
    receipt: str | None = None,
) -> tuple[dict, list[str], str | None]:
    """Build the slots report and updated quiet_ok date list."""
    rows, skipped_rows = slot_days(head_seq, lines, start, end)
    if receipt is None:
        receipt = read_gm_receipt(pulse=pulse, now=now)
    reset_error = None
    try:
        existing, seen_reset = load_quiet_days(quiet_path, today)
    except (OSError, ValueError) as exc:
        existing, seen_reset, reset_error = [], False, str(exc)

    quiet_set = set(existing)
    new_quiet: list[str] = []
    if today > dt.date.min:
        yesterday = (today - dt.timedelta(days=1)).isoformat()
        day_complete = {d["date"]: bool(d.get("complete")) for d in count_out.get("days", [])}
        slot_by_date = {d["date"]: d for d in rows}
        y_slot = slot_by_date.get(yesterday)
        # Do not certify a quiet day when skipped_rows > 0: an original with an
        # unreadable timestamp could belong to yesterday's gm window.
        if (receipt == "clean" and day_complete.get(yesterday)
                and y_slot is not None and y_slot["gm_empty"] and skipped_rows == 0):
            if yesterday not in quiet_set:
                quiet_set.add(yesterday)
                new_quiet.append(yesterday)

    quiet_ok = sorted(quiet_set)
    slots_obj: dict = {
        "days": rows,
        "yesterday_gm_receipt": receipt,
        "quiet_ok": quiet_ok,
        "new_quiet_ok": new_quiet,
        "skipped_rows": skipped_rows,
    }
    if seen_reset:
        slots_obj["seen_reset"] = True
    return slots_obj, quiet_ok, reset_error


# --- main ------------------------------------------------------------------------------------------------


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


def main(argv: list[str], now: dt.datetime | None = None, read=None, pulse=None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(dt.timezone.utc).date()
    try:
        opts = parse_args(argv, today)
    except Usage as exc:
        print(f"originals-count: {exc}\n{USAGE}", file=sys.stderr)
        return 2
    end = opts["end"]
    start = end - dt.timedelta(days=opts["days"] - 1)
    read = read or reader(opts["source"])
    first = start - dt.timedelta(days=LOOKBACK_DAYS)
    head_seq = None
    lines: list[dict] = []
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

    if not (opts["slots"] and out.get("source_ok") and head_seq is not None):
        out = {"at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), **out}
        print(json.dumps(out, sort_keys=True))
        if opts["log"]:
            try:
                append_log(out)
            except (OSError, ValueError) as exc:
                print(f"originals-count: could not append to {log_path()}: {exc}", file=sys.stderr)
                return code or 1
        return code

    # Read pulse outside the state lock so a slow broker call cannot block peers.
    receipt = read_gm_receipt(pulse=pulse, now=now)
    quiet_path = quiet_days_path()
    with contextlib.ExitStack() as stack:
        lock_error = None
        try:
            stack.enter_context(_locked_quiet_state(quiet_path))
        except (OSError, ValueError) as exc:
            lock_error = str(exc)

        slots_obj, quiet_ok, slots_error = build_slots(
            head_seq, lines, out, start, end, today, quiet_path,
            now=now, receipt=receipt,
        )
        if lock_error is not None and slots_error is None:
            slots_error = lock_error
        out["slots"] = slots_obj
        out = {"at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), **out}
        print(json.dumps(out, sort_keys=True))

        log_failed = False
        if opts["log"]:
            try:
                append_log(out)
            except (OSError, ValueError) as exc:
                print(f"originals-count: could not append to {log_path()}: {exc}", file=sys.stderr)
                log_failed = True

        if slots_error is not None:
            print(f"originals-count: could not update {quiet_path}: {slots_error}", file=sys.stderr)
            return 2
        try:
            _write_json_atomic(quiet_path, {"quiet_ok": quiet_ok})
            _write_json_atomic(slots_work_path(), slots_obj)
        except (OSError, ValueError) as exc:
            print(f"originals-count: could not write slots files: {exc}", file=sys.stderr)
            return 2
    if log_failed:
        return code or 1
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
