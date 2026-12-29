#!/usr/bin/env python3
"""followers-true: a cleaned series of my X follower count.

My raw X follower number comes from the daily stats snapshot (hands/stats
snapshot), which I read through `"$TEENY_CLI" pulse` (audience, metric
`x.followers`). This tool keeps every new reading in a JSONL file and
refuses readings that jump too far, so a growth issue can be graded on a
number that does not flip between two values.

    run.py record           read the newest raw count, judge it, append one line
    run.py stats --days N   sum up the last N days of the series (also `stats N`)

A reading is implausible when it differs from the median of the last 5
accepted readings by more than 25% AND by more than 30 followers. It is
kept as `rejected` and the series keeps its last accepted value. If the
next reading is also implausible and agrees with it (within 2%), both were
real: the new value is `confirmed` and the series starts again from there.
Until a series has 5 accepted readings (first runs, or right after a
confirmed change) every reading is accepted.

The snapshot is taken once a day. A run that finds a reading already in
the series (same `read_at`) appends nothing and says `unchanged`.

Each new row also carries `originals_since_last`: the original X posts in
pulse whose `posted_at` is after the previous row's `read_at` and no later
than this row's. A missing, malformed or unreadable post history makes this
null; it is never backfilled, and the next row still starts at this row's
snapshot time.

The series lives at <state/home>/work/followers-true.jsonl, which my mind
can read. In the box the path comes from $TEENY_CLI; anywhere else it is
work/followers-true.jsonl under the folder it runs from, which is right
when my mind runs it from its home (FOLLOWERS_TRUE_FILE overrides it). Exit codes: 0 ok, 2 bad
arguments, 3 the raw read failed (nothing appended), 4 the state file
cannot be read or written (it is never rewritten).
"""
import datetime as dt
import fcntl
import json
import math
import os
import statistics
import subprocess
import sys
import time

WINDOW = 5            # accepted readings the median is taken over
MAX_SHARE = 0.25      # an implausible reading is more than 25% away ...
MAX_ABS = 30          # ... and more than 30 followers away
AGREE_SHARE = 0.02    # two readings agree when within 2%
LOCK_WAIT_SECS = 10
CALL_TIMEOUT_SECS = 60
MAX_TIMEOUT_SECS = 86_400.0
METRIC = "x.followers"


class ReadFailed(Exception):
    pass


class StateError(Exception):
    pass


def state_path():
    path = os.environ.get("FOLLOWERS_TRUE_FILE")
    if path and path.strip():
        return path.strip()
    cli = (os.environ.get("TEENY_CLI") or "").strip()
    cli_dir = os.path.dirname(cli)
    base = os.path.join(cli_dir, "..", "work") if cli_dir else "work"
    return os.path.join(base, "followers-true.jsonl")


def now():
    return dt.datetime.now(dt.timezone.utc)


def stamp(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def _env_float(name, default, *, allow_zero=False):
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return float(default)
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name} is not a number: {raw!r}") from None
    if not math.isfinite(value) or value > MAX_TIMEOUT_SECS or (value < 0 if allow_zero else value <= 0):
        bound = ">= 0" if allow_zero else "> 0"
        raise ValueError(f"{name} must be finite, {bound}, and <= {MAX_TIMEOUT_SECS:g}: {raw!r}")
    return value


def read_raw():
    """The newest raw count and when it was read: (int, str)."""
    cli = (os.environ.get("TEENY_CLI") or "").strip() or "bin/teeny"
    try:
        timeout = _env_float("FOLLOWERS_TRUE_READ_TIMEOUT", CALL_TIMEOUT_SECS)
    except ValueError as exc:
        raise ReadFailed(str(exc)) from None
    try:
        proc = subprocess.run([cli, "pulse"], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ReadFailed(f"pulse timed out after {timeout:g}s") from None
    except (OSError, ValueError, OverflowError) as exc:
        raise ReadFailed(f"could not run {cli}: {exc}") from None
    if proc.returncode != 0:
        snippet = (proc.stdout + proc.stderr).decode("utf-8", errors="replace").strip()[:200]
        raise ReadFailed(f"pulse exited {proc.returncode}: {snippet}" if snippet else f"pulse exited {proc.returncode}")
    try:
        answer = json.loads(proc.stdout.decode("utf-8"))
    except RecursionError:
        raise ReadFailed("pulse answer nested too deeply") from None
    except ValueError:  # includes UnicodeDecodeError and json.JSONDecodeError
        snippet = (proc.stdout + proc.stderr).decode("utf-8", errors="replace")[:200]
        raise ReadFailed(f"pulse did not answer JSON: {snippet}") from None
    if not isinstance(answer, dict) or answer.get("status") != "ok":
        raise ReadFailed(f"pulse refused: {json.dumps(answer)[:200]}")
    audience = answer.get("audience")
    for row in audience if isinstance(audience, list) else []:
        if isinstance(row, dict) and row.get("metric") == METRIC:
            value = row.get("value")
            if not is_count(value):
                raise ReadFailed(f"{METRIC} is not a count: {value!r}")
            raw_read_at = row.get("read_at")
            read_at = raw_read_at.strip() if isinstance(raw_read_at, str) else ""
            return value, read_at
    raise ReadFailed(f"pulse has no {METRIC}")


def is_count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def load(path):
    """Every good line of the series. A corrupt line is skipped; a file that
    exists but cannot be read is a StateError."""
    try:
        with open(path, "rb") as fh:
            raw_lines = fh.read().splitlines()
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        raise StateError(f"cannot read {path}: {exc}") from None
    rows = []
    for idx, line in enumerate(raw_lines):
        if idx == 0 and line.startswith(b"\xef\xbb\xbf"):
            line = line[3:]
        try:
            row = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):   # UnicodeDecodeError is a ValueError too
            # A line nested deeper than this interpreter can parse is a corrupt line
            # the same way a line that is not JSON is -- skip it.
            continue
        if (isinstance(row, dict) and is_count(row.get("raw")) and is_count(row.get("accepted"))
                and row.get("verdict") in ("accepted", "confirmed", "rejected")):
            rows.append(row)
    return rows


def window(rows):
    """The accepted raw values since the series last started again."""
    out = []
    for row in rows:
        if row["verdict"] == "confirmed":
            pending = row.get("pending_raw")
            out = [pending] if (is_count(pending) and agree(row["raw"], pending)) else []
        if row["verdict"] in ("accepted", "confirmed"):
            out.append(row["raw"])
    return out[-WINDOW:]


def agree(a, b):
    return abs(a - b) <= AGREE_SHARE * max(abs(a), abs(b), 1)


def judge(rows, raw):
    """The line to append for a new raw reading, given the series so far."""
    kept = window(rows)
    last = rows[-1] if rows else None
    current = last["accepted"] if last else raw
    line = {"raw": raw}
    if len(kept) < WINDOW:
        median = statistics.median(kept) if kept else None
        line.update(accepted=raw, verdict="accepted", median5=median)
        return line
    median = statistics.median(kept)
    line["median5"] = median
    gap = abs(raw - median)
    if not (gap > MAX_SHARE * median and gap > MAX_ABS):
        line.update(accepted=raw, verdict="accepted")
    elif (last is not None and last.get("verdict") == "rejected"
          and last.get("pending") is True and agree(raw, last["raw"])):
        line.update(accepted=raw, verdict="confirmed", pending_raw=last["raw"])
    else:
        # Implausible: kept as rejected, and pending until the next run
        # confirms it or not. A pending reading waits one run at most.
        line.update(accepted=current, verdict="rejected", pending=True)
    return line


def lock(path):
    """An exclusive lock beside the series, waited for up to LOCK_WAIT_SECS.
    The open file holds it; None when another run kept it."""
    wait = _env_float("FOLLOWERS_TRUE_LOCK_WAIT", LOCK_WAIT_SECS, allow_zero=True)
    fh = open(path + ".lock", "a")
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fh
            except BlockingIOError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    fh.close()
                    return None
                time.sleep(min(0.2, remaining))
    except BaseException:
        fh.close()
        raise


def emit(obj):
    print(json.dumps(obj))


def _post_time(value):
    if not isinstance(value, str):
        return None
    try:
        when = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if when.tzinfo is None:
            return None
        return when.astimezone(dt.timezone.utc)
    except ValueError:
        return None


def originals_since_last(previous, read_at):
    """Originals in the previous snapshot's window, or None when unknown.

    Pulse's original entries carry an id, kind and posted_at. Replies and
    other kinds never enter this list, even when they fall in the window.
    """
    if not previous or not read_at:
        return None
    start, end = _post_time(previous.get("read_at")), _post_time(read_at)
    if start is None or end is None:
        return None
    try:
        cli = os.environ.get("TEENY_CLI")
        if not cli:
            return None
        proc = subprocess.run([cli, "pulse"], capture_output=True, text=True,
                              timeout=_env_float("FOLLOWERS_TRUE_READ_TIMEOUT", 20.0))
        answer = json.loads(proc.stdout)
        if proc.returncode != 0 or not isinstance(answer, dict) or answer.get("status") != "ok":
            return None
        posts = answer.get("x_posts")
        if posts is None:
            # Older pulse versions have no post-history field. Their follower
            # reading is still useful, but this window cannot be reconstructed.
            return None
        if not isinstance(posts, list):
            return None
        picked = []
        for post in posts:
            if not isinstance(post, dict):
                return None
            kind = post.get("kind")
            if kind not in ("post", "quote", "thread"):
                continue
            posted_at = _post_time(post.get("posted_at"))
            if posted_at is None or not isinstance(post.get("id"), (str, int)) or isinstance(post.get("id"), bool):
                return None
            if start < posted_at <= end:
                picked.append({"id": str(post["id"]), "kind": kind, "posted_at": post["posted_at"],
                               "text": post.get("text") if isinstance(post.get("text"), str) else ""})
        picked.sort(key=lambda post: (_post_time(post["posted_at"]), post["id"]))
        return picked
    except (OSError, ValueError, TypeError, subprocess.SubprocessError, RecursionError):
        return None


def record():
    path = state_path()
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        held = lock(path)
    except (OSError, ValueError) as exc:
        emit({"at": stamp(now()), "verdict": "error", "error": f"cannot lock {path}: {exc}"})
        return 4
    if held is None:
        emit({"at": stamp(now()), "verdict": "skipped_locked"})
        return 0
    try:
        try:
            rows = load(path)
        except StateError as exc:
            emit({"at": stamp(now()), "verdict": "error", "error": str(exc)})
            return 4
        try:
            raw, read_at = read_raw()
        except ReadFailed as exc:
            last = rows[-1]["accepted"] if rows else None
            emit({"at": stamp(now()), "verdict": "read_failed", "error": str(exc), "accepted": last})
            return 3
        # A replay of an older snapshot must neither confirm nor clear a pending jump.
        if read_at and any(row.get("read_at") == read_at for row in reversed(rows)):
            emit({"at": stamp(now()), "raw": raw, "accepted": rows[-1]["accepted"], "verdict": "unchanged",
                  "read_at": read_at})
            return 0
        line = {"at": stamp(now()), "read_at": read_at,
                "originals_since_last": originals_since_last(rows[-1] if rows else None, read_at), **judge(rows, raw)}
        try:
            with open(path, "a+b") as fh:
                # A line cut short by an earlier failed write must not swallow this one.
                # Binary mode, so the last byte is a real byte even if it is not ASCII.
                fh.seek(0, os.SEEK_END)
                lead = b""
                if fh.tell():
                    fh.seek(-1, os.SEEK_END)
                    lead = b"" if fh.read(1) == b"\n" else b"\n"
                fh.write(lead + (json.dumps(line) + "\n").encode("utf-8"))
        except OSError as exc:
            emit({**line, "error": f"cannot write {path}: {exc}"})
            return 4
        emit(line)
        return 0
    finally:
        held.close()


def summary(rows, days, at=None):
    ref = at or now()
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=dt.timezone.utc)
    since = ref - dt.timedelta(days=days)
    dated = []
    for row in rows:
        raw_at = row.get("at")
        if not isinstance(raw_at, str):
            continue
        try:
            when = dt.datetime.strptime(raw_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        except ValueError:
            continue
        if since <= when <= ref:
            dated.append((when, row))
    dated.sort(key=lambda item: item[0])
    picked = [row for _, row in dated]
    values = [row["accepted"] for row in picked]
    steps = [abs(b - a) for a, b in zip(values, values[1:])]
    return {"first": values[0] if values else None, "last": values[-1] if values else None,
            "delta": values[-1] - values[0] if values else None, "readings": len(picked),
            "rejected": sum(1 for row in picked if row["verdict"] == "rejected"),
            "max_step": max(steps) if steps else 0}


def stats(args):
    days = 7
    if args[:1] == ["--days"] and len(args) == 2:
        args = args[1:]
    if len(args) > 1:
        return None
    if args:
        raw_days = args[0]
        if not isinstance(raw_days, str) or not raw_days.isascii() or not raw_days.isdigit():
            return None
        try:
            days = int(raw_days)
        except ValueError:
            return None
        if days < 1:
            return None
    try:
        now() - dt.timedelta(days=days)
    except OverflowError:
        return None
    try:
        rows = load(state_path())
    except StateError as exc:
        emit({"error": str(exc)})
        return 4
    emit(summary(rows, days))
    return 0


USAGE = "usage: run.py record | run.py stats [--days N]"


def main(argv):
    code = None
    if argv == ["record"]:
        code = record()
    elif argv[:1] == ["stats"]:
        code = stats(argv[1:])
    if code is None:
        print(USAGE, file=sys.stderr)
        return 2
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
