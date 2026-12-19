#!/usr/bin/env python3
"""post-queue: one queue for Teeny's staged original posts.

A small tool of Teeny's, run inside her own home folder. It stores draft
references and times in one JSON Lines file and never posts: publishing still
goes through the existing broker, guard, posting rules and caps.

    python3 run.py add <ref> [priority] [expiry]
    python3 run.py next [--now <time>]
    python3 run.py refused <id> [--reason gap|cap|voice|x_paused|other]
    python3 run.py sent <id>
    python3 run.py stats [--since <time> | --days N]
    python3 run.py drain [--now <time>]
    python3 run.py pause-status

`add` also accepts `--kind release|show|news|thought` (default `thought`),
`--ready <time>` and `--expires <time>`. Old positional arguments and old
queue rows remain valid.

Every command also takes --queue <path> (default work/post-queue.jsonl, or
<state/home>/work/post-queue.jsonl when TEENY_CLI is set) and --now <time>
(default: the current UTC time). Flags may also be given as plain words
(`next <time>`, `refused <id> <reason>`, `stats <time>`, `add <ref>
<priority> <expiry>`), so the tool works through `bin/box`, which passes
only plain words.

Rules (issue #839):

- `add` stores a draft reference, kind, ready time, a priority (higher
  first, default 0) and an optional expiry. The same reference cannot be
  queued twice while an active entry for it exists; re-adding prints that
  entry. A sent,
  parked or needs-rewrite entry does not block a fresh add of the same
  reference (a rewritten draft gets a new queue slot; the old entry stays
  as the record).
- `next` returns at most one entry that is due, or says when to look again.
  An entry is due when it is active, not expired, and its ready and retry
  times have passed. Releases come first, then entries expiring within 24
  hours (soonest first), then age; priority breaks ties. Parked and
  needs-rewrite entries are never returned.
- `refused` records a refusal. `gap` and `cap` set one later retry time
  (6 hours for a minimum-gap refusal, the next UTC midnight for a daily-cap
  refusal). A cap refusal becomes `waiting`
  and records `carried` with reason `no-slot`, never a failed post. `voice`
  marks the entry
  needs-rewrite, which is never retried unchanged. `other` records the
  refusal without moving the retry time. A timing refusal (`gap`, `cap` or
  `x_paused`) is no defect in the draft and never counts toward parking;
  three other refusals park the entry, whether it is `queued` or
  `waiting`.
- `sent` closes an entry and records `posted`.
- `drain` sends at most one due entry per run (issue #1336): it reads its
  own pause file `state/home/work/x-pause.json` (only the drain writes it;
  the X hand keeps its credit pause in its SQLite store, so a pause another
  caller started is learned from the first `x_paused` refusal) and skips
  the run while the pause is active; otherwise it claims the due entry in
  the queue file with a unique claim id (so `next` skips it while the post
  is in flight, and a second drain with a different lock file cannot claim
  the same entry in the same second), posts its
  staged text through `$TEENY_CLI do` (`post_x`, the verb the mind uses)
  and marks it `sent` on success. An entry whose staged text cannot be
  read is recorded as refused and backed off, and the drain moves on to
  the next due entry in the same run. An `x_paused` refusal leaves the
  entry queued, records the refusal and writes the pause file; a `gap`
  refusal sets the entry's `next_try` from the refusal body's `next_at`
  (when the hand says the next slot opens; 6 hours when it carries none
  usable) and, like `cap` and `x_paused`, never counts toward parking —
  other posts keeping the gap open is no defect in the draft. A `cap`
  (the hand's `daily_cap` and `links` rules) or `voice` refusal goes
  to the existing `refused` handling. A guard hold (`held`, a
  `judge_failed` hold included, or a `rewrite` refusal) parks the entry
  at once — a held text is never sent again by the drain: the guard's
  rescreen owns retrying a `judge_failed` hold and can publish the held
  text itself, so the drain resending it later could post it twice. A
  refusal with no rule backs off 6 hours, so it is not resent at the
  next slot. An outcome that may have posted (a timeout, an
  unreadable or id-less answer) keeps the claim: the entry leaves
  automatic selection until it is reconciled with `sent` or `refused`,
  so it is never resent blind. Every drain run lists such entries —
  unknown outcomes, and bare claims older than one drain interval (a
  run killed after claiming) — under `reconcile` in its JSON line, so
  the mind is told to reconcile them instead of the entry sitting
  claimed with nothing pointing at it. A `status: "error"` answer with
  no `result`
  is the broker client reporting it never reached a hand (the broker is
  not answering): nothing was sent, so the claim clears and the entry
  stays due. It takes the non-blocking lock
  `state/box/tools/post-queue/drain.lock`, so a second drain at once
  prints `{"ok": true, "skipped": "locked"}` and exits 0.
- `pause-status` prints the pause file.
- Every result is appended to `events`: `posted`, `carried`, `expired` or
  `refused`. `stats --days 7` counts those events in the window, including
  `no_slot_refused` separately. `no_slot_lost` counts final expiry/refusal
  events after a no-slot carry, and `longest_ready_to_posted_seconds` is
  the longest completed wait. Legacy entries without events still load.

Exit codes: 0 on success, 1 on a usage error (unknown id, bad reason, bad
time) or when a `drain` run could not post (its `do` call failed with no
refusal body, every due staged post was unreadable, or the pause file
could not be written; an unreadable draft skipped for a later entry that
posts still exits 0), 2 when the queue file cannot be read, or when the pause
file was corrupt and was set aside as `.bad`. A `drain` run prints one JSON
line: `{"ok": true, "sent": 0|1, "refused": <rule>|null, "paused": bool,
"next_try": <epoch>|null, "left": <active entries>, "reconcile": [...]}`.
"""
import contextlib
import datetime
import fcntl
import json
import os
import re
import subprocess
import sys
import uuid

GAP_RETRY = datetime.timedelta(hours=6)
STALE_WINDOW = datetime.timedelta(hours=24)
PARK_AFTER_REFUSALS = 3
REASONS = ("gap", "cap", "voice", "other", "x_paused")
#: The X-original verb the mind uses today (`bin/teeny do '{"do": "post_x",
#: "text": "..."}'`, brain/agents/mind.md). Read from the code, not from
#: `$TEENY_CLI do --help`: confirm it still holds before relying on it.
X_POST_VERB = "post_x"
#: One drain interval: the fallback next-try when an `x_paused` refusal
#: carries no usable next-try time (issue #1336: no backoff ladder of its
#: own, so it never disagrees with the hand's 1-hour cap).
PAUSE_INTERVAL = 900.0
#: Seconds a `$TEENY_CLI do` call may take inside a drain. The box kills a
#: tool run at BOX_TIMEOUT_SECS (240 by default, at most 270), so the drain
#: must leave time to record the result after the call.
DO_TIMEOUT = 180
#: Seconds after which a bare `claimed_at` (no `unknown_at`) is stale: a
#: live drain records its `do` result within DO_TIMEOUT plus the write, so
#: a claim older than one drain interval belongs to a run that died after
#: claiming. A stale claim is listed under `reconcile`, never cleared on
#: its own: the broker may still have run the request.
CLAIM_STALE = 900.0
KINDS = ("release", "show", "news", "thought")
RESULTS = ("posted", "carried", "expired", "refused")
ACTIVE_STATUSES = ("queued", "waiting")
_ASCII_POS_INT = re.compile(r"[0-9]+")
_ASCII_SIGNED_INT = re.compile(r"-?[0-9]+")


def parse_ascii_int(text, *, allow_negative=False):
    if not isinstance(text, str):
        return None
    pattern = _ASCII_SIGNED_INT if allow_negative else _ASCII_POS_INT
    if not pattern.fullmatch(text):
        return None
    try:
        return int(text)
    except ValueError:
        return None


def parse_time(text):
    """Parse an ISO 8601 time into an aware UTC datetime, or None."""
    if not isinstance(text, str):
        return None
    try:
        dt = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except (ValueError, OverflowError):
        return None


def fmt_time(dt):
    if dt is None:
        return None
    utc = dt.astimezone(datetime.timezone.utc)
    # strftime %Y does not zero-pad years below 1000 on every platform,
    # which would store a time parse_time cannot read back.
    return (f"{utc.year:04d}-{utc.month:02d}-{utc.day:02d}"
            f"T{utc.hour:02d}:{utc.minute:02d}:{utc.second:02d}Z")


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc)


def next_utc_day(at):
    """The next daily-cap reset: midnight at the start of the next UTC day."""
    return (at + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def _work_base():
    """The mind's shared `work/` folder: beside `bin/` under the home the
    broker's client names, or `work/` where the tool runs standalone."""
    cli = os.environ.get("TEENY_CLI")
    if cli:
        return os.path.normpath(os.path.join(os.path.dirname(cli), "..", "work"))
    return "work"


def default_queue_path():
    return os.path.join(_work_base(), "post-queue.jsonl")


def default_pause_path():
    """The drain's own pause file (issue #1336), which only the drain
    writes: `state/home/work/x-pause.json`. The X hand's credit pause
    itself lives in its SQLite store (`x_credit_pause`)."""
    return os.path.join(_work_base(), "x-pause.json")


def default_drain_lock_path():
    """The drain's own lock: `state/box/tools/post-queue/drain.lock`."""
    cli = os.environ.get("TEENY_CLI")
    if cli:
        base = os.path.normpath(os.path.join(
            os.path.dirname(cli), "..", "..", "box", "tools", "post-queue"))
    else:
        base = os.getcwd()
    return os.path.join(base, "drain.lock")


def pause_path(flags):
    return (flags.get("pause-file") or os.environ.get("POST_QUEUE_PAUSE_FILE")
            or default_pause_path())


def drain_lock_path(flags):
    return (flags.get("drain-lock") or os.environ.get("POST_QUEUE_DRAIN_LOCK")
            or default_drain_lock_path())


def home_dir():
    """The mind's home, which a queue entry's `ref` names a file under
    (`notes/release.md`). The tests stand in with POST_QUEUE_HOME."""
    cli = os.environ.get("TEENY_CLI")
    if os.environ.get("POST_QUEUE_HOME"):
        return os.environ["POST_QUEUE_HOME"]
    if cli:
        return os.path.normpath(os.path.join(os.path.dirname(cli), ".."))
    return os.getcwd()


def _unique_object(pairs):
    """A JSON object that names a key twice has no one meaning: keeping
    the last would silently drop the first value with no sign it was
    there. A torn queue line naming `status` twice could close an entry its first status left queued."""
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("a key appears twice")
    return out


def _loads(text):
    return json.loads(text, object_pairs_hook=_unique_object)


def _is_entry(row):
    """A queue row the commands can run without crashing: an object whose
    typed fields have the types the tool itself writes. A hand edit, a
    corrupt write or an old row with a mistyped field fails this, so the
    load below reports it instead of a command crashing on it later."""
    if not isinstance(row, dict):
        return False
    # Every entry the tool writes carries an id, and refused/sent name
    # an entry by it: a row with no id (or an empty one) could be handed
    # out by next and then never closed or refused, and would block
    # re-adding its ref as already queued. It is unreadable, like any
    # other row the commands cannot run safely.
    if not isinstance(row.get("id"), str) or not row["id"]:
        return False
    for key in ("ref", "kind", "status"):
        if key in row and not isinstance(row[key], str):
            return False
    for key in ("added", "ready", "expires", "next_try",
                "claimed_at", "unknown_at", "claim_id"):
        if key in row and row[key] is not None and not isinstance(row[key], str):
            return False
    if "hold_id" in row and row["hold_id"] is not None and not (
            isinstance(row["hold_id"], str)
            or (isinstance(row["hold_id"], int)
                and not isinstance(row["hold_id"], bool))):
        return False
    for key in ("priority", "refusal_count"):
        if key in row and (not isinstance(row[key], int)
                           or isinstance(row[key], bool)):
            return False
    for key in ("events", "refusals"):
        if key in row and (not isinstance(row[key], list)
                           or any(not isinstance(item, dict)
                                  for item in row[key])):
            return False
    return True


def load_queue(path):
    """Read the queue file. Returns a list of entries; a missing file is empty."""
    try:
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError, ValueError) as e:
        print(f"post-queue: cannot read {path}: {e}", file=sys.stderr)
        raise SystemExit(2)
    entries = []
    seen_ids = set()
    for line in lines:
        if not line.strip():
            continue
        try:
            row = _loads(line)
        except (ValueError, RecursionError):
            # A line nested deeper than this interpreter can parse (json
            # recurses per level) or carrying an integer past int_max_str_digits
            # is unreadable the same way a line that is not JSON is — the same
            # defect class as thread-walk #975.
            print(f"post-queue: unreadable line in {path}: {line[:80]!r}", file=sys.stderr)
            raise SystemExit(2)
        if not _is_entry(row):
            print(f"post-queue: unreadable line in {path}: {line[:80]!r}", file=sys.stderr)
            raise SystemExit(2)
        # An id names one entry: refused/sent act on the first match, so
        # two entries sharing an id would close or refuse whichever came
        # first, not the one named. That queue is unreadable, not a
        # queue with a spare entry.
        if row.get("id") is not None:
            if row["id"] in seen_ids:
                print(f"post-queue: unreadable line in {path}: {line[:80]!r}", file=sys.stderr)
                raise SystemExit(2)
            seen_ids.add(row["id"])
        entries.append(row)
    return entries


def save_queue(path, entries):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            for entry in entries:
                f.write(json.dumps(entry, sort_keys=True) + "\n")
        os.replace(tmp, path)
    except (OSError, ValueError) as e:
        with contextlib.suppress(OSError, ValueError):
            os.unlink(tmp)
        print(f"post-queue: cannot write {path}: {e}", file=sys.stderr)
        raise SystemExit(2)


@contextlib.contextmanager
def locked(path):
    """Hold an exclusive lock for one read-change-write, so two runs at once
    cannot lose each other's entry."""
    parent = os.path.dirname(path)
    try:
        if parent:
            os.makedirs(parent, exist_ok=True)
        fd = os.open(path + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    except (OSError, ValueError) as e:
        print(f"post-queue: cannot lock {path}: {e}", file=sys.stderr)
        raise SystemExit(2)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


@contextlib.contextmanager
def drain_lock(path):
    """The drain's own lock, non-blocking: yields True when this run holds
    it, False when another drain does (that run prints `skipped: locked`
    and exits 0). A lock file that cannot be created is a write failure,
    so it raises SystemExit(1), never a skip."""
    parent = os.path.dirname(path)
    try:
        if parent:
            os.makedirs(parent, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    except (OSError, ValueError) as e:
        print(f"post-queue: cannot lock {path}: {e}", file=sys.stderr)
        raise SystemExit(1)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        held = True
    except BlockingIOError:
        held = False
    try:
        yield held
    finally:
        os.close(fd)


def _set_aside_corrupt(path, why):
    """A pause file that cannot be trusted is renamed to `.bad` (issue
    #1336: corrupt JSON is set aside, X is treated as not paused)."""
    print(f"post-queue: corrupt pause file {path}: {why}", file=sys.stderr)
    if not os.path.isfile(path):
        return
    try:
        os.replace(path, path + ".bad")
    except OSError as exc:
        print(f"post-queue: cannot set aside corrupt pause file {path}: {exc}",
              file=sys.stderr)


def _pause_default():
    return {"paused": False, "next_try": None, "seen_at": None,
            "rule": None, "source": None}


def read_pause(path):
    """The pause file as a dict, and whether it was corrupt and set aside.
    A missing file is not paused. A file that is not a JSON object, or
    whose `paused` is not a boolean or `next_try` not a number or null,
    is corrupt the same way unreadable JSON is."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return _pause_default(), False
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as e:
        _set_aside_corrupt(path, e)
        return _pause_default(), True
    if not isinstance(raw, dict):
        _set_aside_corrupt(path, "not a JSON object")
        return _pause_default(), True
    if raw.get("paused") is not None and not isinstance(raw.get("paused"), bool):
        _set_aside_corrupt(path, "'paused' is not true or false")
        return _pause_default(), True
    next_try = raw.get("next_try")
    if next_try is not None and (isinstance(next_try, bool)
                                 or not isinstance(next_try, (int, float))):
        _set_aside_corrupt(path, "'next_try' is not a number or null")
        return _pause_default(), True
    state = _pause_default()
    state.update({k: raw[k] for k in ("paused", "next_try", "seen_at", "rule", "source")
                  if k in raw})
    if state["seen_at"] is not None and (isinstance(state["seen_at"], bool)
                                         or not isinstance(state["seen_at"], (int, float))):
        state["seen_at"] = None
    for key in ("rule", "source"):
        if state[key] is not None and not isinstance(state[key], str):
            state[key] = None
    return state, False


def write_pause(path, state):
    """Write the pause file whole, by rename. True, or False (logged) when
    it could not be written: the caller records the queue result first,
    then exits 1."""
    parent = os.path.dirname(path)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(state, sort_keys=True) + "\n")
        os.replace(tmp, path)
    except (OSError, ValueError) as e:
        with contextlib.suppress(OSError, ValueError):
            os.unlink(tmp)
        print(f"post-queue: cannot write {path}: {e}", file=sys.stderr)
        return False
    return True


def pause_active(state, at):
    """The pause is active when the file says `paused: true` and `now` is
    before `next_try`. A paused file with no usable `next_try` is not
    active: the hand refuses the call locally (publish.py:127) if X is
    still paused, so the drain may try."""
    if not state.get("paused"):
        return False
    next_try = state.get("next_try")
    if not isinstance(next_try, (int, float)) or isinstance(next_try, bool):
        return False
    return at.timestamp() < float(next_try)


def refusal_next_try(result, at):
    """The next-try time an `x_paused` refusal carries, as an epoch, and
    where it came from. The hand's refusal body carries it in `next_at`
    (an ISO time: hands/lib/teeny_hands/x/client.py, `XPaused.detail`).
    No next-try, a non-numeric one, or one in the past: `now + 900`, with
    source `interval`."""
    raw = result.get("next_at") if isinstance(result, dict) else None
    when = None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        when = float(raw)
    elif isinstance(raw, str):
        dt = parse_time(raw)
        if dt is not None:
            when = dt.timestamp()
        else:
            try:
                when = float(raw)
            except ValueError:
                when = None
    now = at.timestamp()
    if when is not None and when > now:
        return when, "refusal"
    return now + PAUSE_INTERVAL, "interval"


def gap_retry_at(result, at):
    """When a `gap` refusal says the next slot opens, as a datetime. The
    hand's refusal body carries it in `next_at`
    (posting_rules._too_soon: the last post plus the minimum gap). No
    usable `next_at`, or one already past: the fixed 6-hour retry the
    queue used before the drain read the body."""
    raw = result.get("next_at") if isinstance(result, dict) else None
    when = None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        try:
            when = datetime.datetime.fromtimestamp(
                float(raw), tz=datetime.timezone.utc)
        except (ValueError, OverflowError, OSError):
            when = None
    elif isinstance(raw, str):
        when = parse_time(raw)
        if when is None:
            try:
                when = datetime.datetime.fromtimestamp(
                    float(raw), tz=datetime.timezone.utc)
            except (ValueError, OverflowError, OSError):
                when = None
    if when is not None and when > at:
        return when
    return at + GAP_RETRY


def read_ref_text(ref):
    """A staged post's words: the file the queue entry's `ref` names, in
    the mind's home. The ref is a path the mind wrote (`notes/release.md`),
    never the text itself: the queue stores draft references, and the mind
    posts a due entry by reading its file. Returns the stripped text, or
    None (logged) when it cannot be read, is empty, or escapes the home."""
    if not isinstance(ref, str) or not ref:
        return None
    base = os.path.realpath(home_dir())
    path = ref if os.path.isabs(ref) else os.path.join(home_dir(), ref)
    full = os.path.realpath(path)
    if full != base and not full.startswith(base + os.sep):
        print(f"post-queue: staged post {ref!r} escapes the mind's home",
              file=sys.stderr)
        return None
    try:
        with open(full, "r", encoding="utf-8") as f:
            text = f.read().strip()
    except (OSError, UnicodeDecodeError) as e:
        print(f"post-queue: cannot read staged post {ref!r}: {e}", file=sys.stderr)
        return None
    if not text:
        print(f"post-queue: staged post {ref!r} is empty", file=sys.stderr)
        return None
    return text


def _call_do(cli, body, timeout=DO_TIMEOUT):
    """One `$TEENY_CLI do` call: (returncode, stdout), the broker's JSON
    answer. A small seam so the tests can stand in for the broker."""
    proc = subprocess.run([cli, "do", json.dumps(body)],
                          capture_output=True, text=True, encoding="utf-8",
                          timeout=timeout)
    return proc.returncode, proc.stdout


def record_result(entry, result, at, reason=None):
    """Append one immutable outcome; stats reads these events, not statuses."""
    event = {"result": result, "at": fmt_time(at)}
    if reason is not None:
        event["reason"] = reason
    entry.setdefault("events", []).append(event)


def close_expired(entries, at):
    """Expire active entries whose expiry has passed; True if any changed."""
    changed = False
    for e in entries:
        expires = parse_time(e.get("expires"))
        if e.get("status") in ACTIVE_STATUSES and expires is not None and expires <= at:
            e["status"] = "expired"
            e["next_try"] = None
            record_result(e, "expired", at)
            changed = True
    return changed


def split_flags(argv):
    """Split --flag value pairs out of argv; the rest are positionals.

    A flag given twice raises ValueError: keeping only the last value
    would silently discard the first, so `--reason voice --reason gap`
    recorded a refusal nobody asked for."""
    flags = {}
    positional = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("--queue", "--now", "--reason", "--since", "--days",
                   "--kind", "--ready", "--expires", "--pause-file",
                   "--drain-lock") and i + 1 < len(argv):
            if arg[2:] in flags:
                raise ValueError(f"{arg} given twice")
            flags[arg[2:]] = argv[i + 1]
            i += 2
        else:
            positional.append(arg)
            i += 1
    return flags, positional


def fail(message):
    print(f"post-queue: {message}", file=sys.stderr)
    return 1


def new_entry(ref, priority, expires, at, kind="thought", ready=None, taken=()):
    # Eight hex digits collide sooner than they look, and an id that
    # names two entries makes refused/sent act on the first of them.
    entry_id = uuid.uuid4().hex[:8]
    while entry_id in taken:
        entry_id = uuid.uuid4().hex[:8]
    return {
        "id": entry_id,
        "ref": ref,
        "kind": kind,
        "priority": priority,
        "added": fmt_time(at),
        "ready": fmt_time(ready or at),
        "expires": fmt_time(expires),
        "status": "queued",
        "next_try": None,
        "refusals": [],
        "refusal_count": 0,
        "events": [],
    }


def is_due(entry, at):
    if entry.get("status") not in ACTIVE_STATUSES:
        return False
    # A claimed entry is being posted by the drain right now, or its post's
    # outcome is unknown: `next` must not hand it to the mind, and no later
    # drain may send it again until the claim is reconciled (`sent` when the
    # post went out, `refused` when it provably did not).
    if entry.get("claimed_at") or entry.get("unknown_at"):
        return False
    expires = parse_time(entry.get("expires"))
    if expires is not None and expires <= at:
        return False
    ready = parse_time(entry.get("ready") or entry.get("added"))
    if ready is not None and ready > at:
        return False
    next_try = parse_time(entry.get("next_try"))
    if next_try is not None and next_try > at:
        return False
    return True


def next_score(entry, at):
    """Releases, then entries stale within 24h, then oldest; legacy priority
    remains the final tie-breaker so old queue files and commands still work."""
    expires = parse_time(entry.get("expires"))
    stale = expires is not None and expires - at <= STALE_WINDOW
    return (
        0 if entry.get("kind", "thought") == "release" else 1,
        0 if stale else 1,
        fmt_time(expires) if stale else "",
        (ready_dt.isoformat(timespec="microseconds") if (ready_dt := parse_time(entry.get("ready") or entry.get("added"))) else ""),
        -int(entry.get("priority", 0)),
        entry.get("id", ""),
    )


def cmd_add(flags, pos, at):
    if not pos:
        return fail("usage: add <ref> [priority] [expiry] [--kind KIND] [--ready TIME]")
    ref = pos[0]
    priority = parse_ascii_int(pos[1], allow_negative=True) if len(pos) > 1 else 0
    if priority is None:
        return fail(f"priority must be an integer, got {pos[1]!r}")
    kind = flags.get("kind", "thought")
    if kind not in KINDS:
        return fail(f"kind must be one of {', '.join(KINDS)}, got {kind!r}")
    if "expires" in flags and len(pos) > 2:
        return fail("give expiry either positionally or with --expires, not both")
    expiry_text = flags["expires"] if "expires" in flags else (pos[2] if len(pos) > 2 else None)
    expires = parse_time(expiry_text)
    if expiry_text is not None and expires is None:
        return fail(f"expiry must be an ISO 8601 time, got {expiry_text!r}")
    ready = parse_time(flags["ready"]) if "ready" in flags else at
    if ready is None:
        return fail(f"ready must be an ISO 8601 time, got {flags['ready']!r}")
    if expires is not None:
        # Due means ready has passed and expiry has not: an expiry at or
        # before now, or at or before the ready time, can never be due,
        # so queueing it would only report success for a post that is
        # already lost. Refuse it where the times are named. The queue
        # stores whole seconds (fmt_time), so compare the stored times:
        # ready .100 and expiry .900 in the same second store as one
        # instant, which is likewise never due.
        stored_expires = parse_time(fmt_time(expires))
        if stored_expires <= parse_time(fmt_time(at)) or stored_expires <= parse_time(fmt_time(ready)):
            return fail("expiry must be after now and after the ready time")
    path = flags.get("queue") or os.environ.get("POST_QUEUE_FILE") or default_queue_path()
    entries = load_queue(path)
    expired_changed = close_expired(entries, at)
    for entry in entries:
        # A claimed or unknown-outcome entry reserves its reference even
        # after it expires: re-adding would queue a second copy of a post
        # that may already have gone out, until `sent`/`refused`
        # reconciliation clears the markers.
        if entry.get("ref") == ref and (entry.get("status") in ACTIVE_STATUSES
                                        or entry.get("claimed_at")
                                        or entry.get("unknown_at")):
            if expired_changed:
                save_queue(path, entries)
            print(json.dumps({"already_queued": True, "entry": entry}, sort_keys=True))
            return 0
    entry = new_entry(ref, priority, expires, at, kind, ready,
                      taken={e.get("id") for e in entries})
    entries.append(entry)
    save_queue(path, entries)
    print(json.dumps({"already_queued": False, "entry": entry}, sort_keys=True))
    return 0


def cmd_next(flags, pos, at):
    if pos and "now" in flags:
        return fail("give the time either positionally or with --now, not both")
    when = at
    if pos:
        when = parse_time(pos[0])
        if when is None:
            return fail(f"bad time {pos[0]!r}")
    path = flags.get("queue") or os.environ.get("POST_QUEUE_FILE") or default_queue_path()
    entries = load_queue(path)
    if close_expired(entries, when):
        save_queue(path, entries)
    due = [e for e in entries if is_due(e, when)]
    due.sort(key=lambda e: next_score(e, when))
    future = []
    for e in entries:
        if e.get("status") not in ACTIVE_STATUSES:
            continue
        if e.get("claimed_at") or e.get("unknown_at"):
            continue
        expires = parse_time(e.get("expires"))
        if expires is not None and expires <= when:
            continue
        ready = parse_time(e.get("ready") or e.get("added"))
        retry = parse_time(e.get("next_try"))
        available = max(t for t in (ready, retry) if t is not None) if ready or retry else None
        if available is not None and available > when:
            if expires is None or available < expires:
                future.append(available)
    look_again = fmt_time(min(future)) if future else None
    print(json.dumps({"entry": due[0] if due else None, "look_again_at": look_again}, sort_keys=True))
    return 0


def _apply_refused(entry, reason, at, retry_at=None):
    """The queue change a refusal makes, without the load, save or print,
    so the drain can record a refusal it saw from the broker. `x_paused`
    records the refusal and moves nothing: the pause file, not the entry,
    says when to try again, and a credit pause is not a defect in the draft,
    so it does not count toward parking either (a `cap` refusal is already
    exempt the same way, and so is `gap`: other posts keeping the minimum
    gap open says nothing about this draft). A `gap` refusal the drain saw
    carries the hand's own next-slot time in `retry_at`; without one the
    retry is the fixed 6 hours. Raises OverflowError when the retry time
    is out of range."""
    if reason == "cap":
        retry_at = next_utc_day(at)
    elif reason == "gap" and retry_at is None:
        retry_at = at + GAP_RETRY
    entry.setdefault("refusals", []).append({"reason": reason, "at": fmt_time(at)})
    entry["refusal_count"] = len(entry["refusals"])
    active = entry.get("status") in ACTIVE_STATUSES
    if reason == "cap" and active:
        entry["status"] = "waiting"
        entry["next_try"] = fmt_time(retry_at)
        record_result(entry, "carried", at, "no-slot")
    else:
        record_result(entry, "refused", at, reason)
        if reason == "gap" and active:
            entry["next_try"] = fmt_time(retry_at)
        elif reason == "voice" and active:
            entry["status"] = "needs-rewrite"
            entry["next_try"] = None
    entry.pop("claimed_at", None)
    entry.pop("unknown_at", None)
    entry.pop("claim_id", None)
    parking = sum(1 for r in entry["refusals"]
                  if r.get("reason") not in ("cap", "x_paused", "gap"))
    if parking >= PARK_AFTER_REFUSALS and entry["status"] in ACTIVE_STATUSES:
        entry["status"] = "parked"
        entry["next_try"] = None


def _mark_sent(entry, at):
    """Close an entry as posted, without the load, save or print."""
    entry["status"] = "sent"
    entry["next_try"] = None
    entry.pop("claimed_at", None)
    entry.pop("unknown_at", None)
    entry.pop("claim_id", None)
    record_result(entry, "posted", at)


def cmd_refused(flags, pos, at):
    if not pos:
        return fail("usage: refused <id> [--reason gap|cap|voice|x_paused|other]")
    entry_id = pos[0]
    if "reason" in flags and len(pos) > 1:
        return fail("give the reason either positionally or with --reason, not both")
    reason = flags.get("reason") or (pos[1] if len(pos) > 1 else None)
    if reason not in REASONS:
        return fail(f"reason must be one of {', '.join(REASONS)}, got {reason!r}")
    path = flags.get("queue") or os.environ.get("POST_QUEUE_FILE") or default_queue_path()
    entries = load_queue(path)
    entry = next((e for e in entries if e.get("id") == entry_id), None)
    if entry is None:
        return fail(f"no entry with id {entry_id!r}")
    # Like `sent`, `refused` reconciles an entry whose post outcome was
    # unknown, so it is accepted after expiry too: recording it clears the
    # claim markers that reserve the reference against a fresh `add`.
    if entry.get("status") not in ACTIVE_STATUSES + ("expired",):
        return fail(f"entry {entry_id!r} is {entry.get('status')}, not active")
    close_expired(entries, at)
    try:
        _apply_refused(entry, reason, at)
    except OverflowError:
        return fail(f"retry time for {reason!r} is out of range")
    save_queue(path, entries)
    print(json.dumps({"entry": entry}, sort_keys=True))
    return 0


def cmd_sent(flags, pos, at):
    if not pos:
        return fail("usage: sent <id>")
    entry_id = pos[0]
    path = flags.get("queue") or os.environ.get("POST_QUEUE_FILE") or default_queue_path()
    entries = load_queue(path)
    entry = next((e for e in entries if e.get("id") == entry_id), None)
    if entry is None:
        return fail(f"no entry with id {entry_id!r}")
    # `sent` acknowledges a post that already went out, so it is recorded even
    # when the entry expired meanwhile; expiry only limits what `next` returns.
    if entry.get("status") not in ACTIVE_STATUSES + ("expired",):
        return fail(f"entry {entry_id!r} is {entry.get('status')}, not active")
    _mark_sent(entry, at)
    save_queue(path, entries)
    print(json.dumps({"entry": entry}, sort_keys=True))
    return 0


def cmd_stats(flags, pos, at):
    if "since" in flags and pos:
        return fail("give the time either positionally or with --since, not both")
    since_text = flags["since"] if "since" in flags else (pos[0] if pos else None)
    if since_text is not None and "days" in flags:
        return fail("give --since or --days, not both")
    since = parse_time(since_text)
    if since_text is not None and since is None:
        return fail(f"bad time {since_text!r}")
    days = None
    if "days" in flags:
        days = parse_ascii_int(flags["days"])
        if days is None or days < 1:
            return fail(f"days must be a positive integer, got {flags['days']!r}")
        try:
            since = at - datetime.timedelta(days=days)
        except OverflowError:
            return fail(f"days must be a positive integer, got {flags['days']!r}")
    path = flags.get("queue") or os.environ.get("POST_QUEUE_FILE") or default_queue_path()
    entries = load_queue(path)
    if since is not None and days is None:
        entries = [e for e in entries if (parse_time(e.get("added")) or since) >= since]
    counts = {
        "total": len(entries),
        "queued": 0,
        "waiting": 0,
        "needs_rewrite": 0,
        "parked": 0,
        "expired": 0,
        "sent": 0,
        "more_than_two_refusals": 0,
        "no_slot_refused": 0,
    }
    if days is not None:
        counts.update({"posted": 0, "carried": 0, "expired": 0, "refused": 0,
                       "no_slot_lost": 0, "longest_ready_to_posted_seconds": 0,
                       "by_day": {}})
    for e in entries:
        status = str(e.get("status")).replace("-", "_")
        if status in counts and (days is None or status not in RESULTS):
            counts[status] += 1
        if int(e.get("refusal_count", 0)) > 2:
            counts["more_than_two_refusals"] += 1
        events = e.get("events", [])
        carried_before = False
        for index, event in enumerate(events):
            was_carried = carried_before
            if event.get("result") == "carried" and event.get("reason") == "no-slot":
                carried_before = True
            when = parse_time(event.get("at"))
            if since is not None and (when is None or when < since or (
                    days is not None and when > at)):
                continue
            result = event.get("result")
            if result in RESULTS and days is not None:
                counts[result] += 1
                day = counts["by_day"].setdefault(
                    fmt_time(when)[:10], dict.fromkeys(RESULTS, 0))
                day[result] += 1
                # A loss is the entry's final event, after a no-slot carry:
                # expiry, or a refusal that left it parked or needing a rewrite.
                # A retryable refusal that later posts is not a lost post.
                final = index == len(events) - 1
                if (was_carried and final and (result == "expired" or (
                        result == "refused"
                        and e.get("status") in ("parked", "needs-rewrite")))):
                    counts["no_slot_lost"] += 1
            if result == "carried" and event.get("reason") == "no-slot":
                counts["no_slot_refused"] += 1
            if result == "posted" and days is not None and when is not None:
                ready = parse_time(e.get("ready") or e.get("added"))
                if ready is not None:
                    wait = max(0, int((when - ready).total_seconds()))
                    counts["longest_ready_to_posted_seconds"] = max(
                        counts["longest_ready_to_posted_seconds"], wait)
    print(json.dumps(counts, sort_keys=True))
    return 0


def _active_left(entries):
    return sum(1 for e in entries if e.get("status") in ACTIVE_STATUSES)


def _reconcile_list(entries, at):
    """Entries waiting on the mind to reconcile them: an outcome that may
    have posted (`unknown_at`), or a bare claim older than CLAIM_STALE (a
    run killed after claiming, before it could record anything). A young
    bare claim is a drain still in flight and is not listed. Listing is
    all the drain does with them: clearing one blind could resend a post
    that went out, so `sent`/`refused` reconciliation stays the mind's."""
    waiting = []
    for e in entries:
        unknown_at = e.get("unknown_at")
        claimed_at = e.get("claimed_at")
        if not unknown_at and not claimed_at:
            continue
        if not unknown_at:
            claimed = parse_time(claimed_at)
            if claimed is not None \
                    and (at - claimed).total_seconds() <= CLAIM_STALE:
                continue
        waiting.append({"id": e.get("id"), "ref": e.get("ref"),
                        "claimed_at": claimed_at,
                        "unknown_at": unknown_at})
    waiting.sort(key=lambda w: (w["unknown_at"] or w["claimed_at"] or "",
                                w["id"] or ""))
    return waiting


def _drain_out(sent, refused, paused, next_try, left, entries, at,
               skipped=None):
    out = {"ok": True, "sent": sent, "refused": refused, "paused": paused,
           "next_try": next_try, "left": left,
           "reconcile": _reconcile_list(entries, at)}
    if skipped is not None:
        out["skipped"] = skipped
    print(json.dumps(out, sort_keys=True))


def _pick_due(path, at):
    """The entry `next` would return, under the queue lock, with expired
    entries closed first. Returns (entries, entry or None)."""
    entries = load_queue(path)
    if close_expired(entries, at):
        save_queue(path, entries)
    due = [e for e in entries if is_due(e, at)]
    due.sort(key=lambda e: next_score(e, at))
    return entries, due[0] if due else None


def _reread_entry(path, entry_id):
    """The queue as it stands now, and one entry by id (or None). The drain
    re-reads before it records a `do` result: the mind may have acted on
    the entry while the call was under way."""
    entries = load_queue(path)
    entry = next((e for e in entries if e.get("id") == entry_id), None)
    return entries, entry


def _record_on_entry(queue, entry_id, change):
    """Re-read the queue under its lock, apply `change` to one entry if it
    is still there, save, and return (entries, entry or None)."""
    with locked(queue):
        entries, live = _reread_entry(queue, entry_id)
        if live is not None:
            change(live)
            save_queue(queue, entries)
        return entries, live


def _clear_claim(entry):
    entry.pop("claimed_at", None)
    entry.pop("unknown_at", None)
    entry.pop("claim_id", None)


def _back_off(entry, at):
    """A not-now outcome that is no defect in the draft (dry_run, a studio
    pitch): clear the claim and move the retry past the next drain slots,
    so the entry does not block the queue behind it."""
    _clear_claim(entry)
    if entry.get("status") in ACTIVE_STATUSES:
        entry["next_try"] = fmt_time(at + GAP_RETRY)


def cmd_drain(flags, pos, at):
    """Send at most one due staged post (issue #1336). In order: the drain
    lock, the pause file, the due entry, one `$TEENY_CLI do` call, then the
    record. The entry is claimed in the queue file before the `do` call, so
    `next` skips it while the post is in flight and no later drain resends
    it while its outcome is unknown; the queue lock itself is held only
    around each read-change-write, never across the `do` call. An entry
    whose staged text cannot be read is recorded as refused and backed
    off, and the drain moves on to the next due entry in the same run, so
    one unreadable draft never blocks the queue. Exit 2 wins when the
    pause file was corrupt this run (it was set aside); otherwise 1 when
    the post did not go out and no refusal body explains why, when every
    due entry was unreadable, or when the pause file could not be written;
    else 0."""
    if pos:
        return fail("usage: drain takes no arguments")
    queue = flags.get("queue") or os.environ.get("POST_QUEUE_FILE") or default_queue_path()
    pfile = pause_path(flags)
    lock_file = drain_lock_path(flags)
    now = at.timestamp()
    with drain_lock(lock_file) as held:
        if not held:
            print(json.dumps({"ok": True, "skipped": "locked"}, sort_keys=True))
            return 0
        pause, corrupt = read_pause(pfile)
        exit_corrupt = 2 if corrupt else 0
        if pause_active(pause, at):
            with locked(queue):
                entries, _ = _pick_due(queue, at)
                left = _active_left(entries)
            _drain_out(0, None, True, float(pause["next_try"]), left,
                       entries, at, skipped="x_paused")
            return 0
        # Pick the due entry, stepping over unreadable drafts: each is
        # recorded as an `other` refusal with a backoff (three park it), so
        # a deleted or empty draft cannot head-of-line block later posts.
        unreadable = 0
        claim_id = uuid.uuid4().hex
        while True:
            with locked(queue):
                entries, entry = _pick_due(queue, at)
            if entry is None:
                _drain_out(0, "other" if unreadable else None, False, None,
                           _active_left(entries), entries, at)
                return exit_corrupt or (1 if unreadable else 0)
            text = read_ref_text(entry["ref"])
            if text is None:
                unreadable += 1
                print(f"post-queue: drain could not read {entry['id']}'s staged "
                      "post; recording a refusal and moving on", file=sys.stderr)
                def refuse_unreadable(live, at=at):
                    if live.get("status") in ACTIVE_STATUSES:
                        _apply_refused(live, "other", at)
                        if live.get("status") in ACTIVE_STATUSES:
                            live["next_try"] = fmt_time(at + GAP_RETRY)
                _record_on_entry(queue, entry["id"], refuse_unreadable)
                continue
            # Claim the entry before releasing the queue lock for the `do`
            # call: `next` skips a claimed entry, so the mind cannot post
            # the same text while this call is in flight. The claim carries
            # a unique id, not just the timestamp, so a second drain whose
            # lock file differs (standalone vs cron) and which picked the
            # same entry in the same second still loses the claim. Due-ness
            # is rechecked under the lock: another caller may have recorded
            # a refusal (a future `next_try`) since the pick.
            def claim(live, at=at, claim_id=claim_id):
                if is_due(live, at):
                    live["claimed_at"] = fmt_time(at)
                    live["claim_id"] = claim_id
            entries, live = _record_on_entry(queue, entry["id"], claim)
            if live is not None and live.get("claim_id") == claim_id:
                break
            # Lost the claim (claimed elsewhere, refused, expired): that
            # entry is no longer due, so picking again moves on. The text
            # read above is discarded with it.
        cli = os.environ.get("TEENY_CLI", "bin/teeny")
        try:
            # The broker client's exit code (0 ok, 2 refused, 1 error) says
            # the same as the answer's `status`, so only the JSON is read.
            _, stdout = _call_do(cli, {"do": X_POST_VERB, "text": text})
        except subprocess.TimeoutExpired:
            # The broker may still be posting: the outcome is unknown, so
            # the claim stays and the entry leaves automatic selection
            # until it is reconciled, never resent on the next slot.
            print(f"post-queue: $TEENY_CLI do timed out after {DO_TIMEOUT}s; "
                  f"{entry['id']}'s outcome is unknown and it stays claimed",
                  file=sys.stderr)
            entries, _ = _record_on_entry(
                queue, entry["id"],
                lambda live: live.__setitem__("unknown_at", fmt_time(at)))
            _drain_out(0, None, False, None, _active_left(entries), entries, at)
            return exit_corrupt or 1
        except OSError as exc:
            # The call never ran, so nothing was posted: clear the claim
            # and the entry stays eligible for the next drain.
            print(f"post-queue: cannot run $TEENY_CLI do: {exc}; "
                  f"{entry['id']} stays queued", file=sys.stderr)
            entries, _ = _record_on_entry(queue, entry["id"], _clear_claim)
            _drain_out(0, None, False, None, _active_left(entries), entries, at)
            return exit_corrupt or 1
        try:
            answer = json.loads(stdout)
        except (ValueError, RecursionError):
            answer = None
        if not isinstance(answer, dict):
            print("post-queue: $TEENY_CLI do answered unreadable JSON; "
                  f"{entry['id']}'s outcome is unknown and it stays claimed",
                  file=sys.stderr)
            entries, _ = _record_on_entry(
                queue, entry["id"],
                lambda live: live.__setitem__("unknown_at", fmt_time(at)))
            _drain_out(0, None, False, None, _active_left(entries), entries, at)
            return exit_corrupt or 1
        status = answer.get("status")
        result = answer.get("result") if isinstance(answer.get("result"), dict) else {}
        if status == "ok" and isinstance(result.get("id"), str) and "filed" not in answer:
            # Sent. Record the queue result first, then the pause file: a
            # pause file that cannot be written still leaves the post
            # recorded, and exits 1 so the cron receipt shows it. An entry
            # that expired while `do` ran still records its posted event:
            # expiry limits selection, it does not erase a completed post.
            def mark(live, at=at):
                if live.get("status") in ACTIVE_STATUSES + ("expired",):
                    _mark_sent(live, at)
            entries, _ = _record_on_entry(queue, entry["id"], mark)
            left = _active_left(entries)
            ok = write_pause(pfile, {"paused": False, "next_try": None,
                                     "seen_at": now, "rule": None,
                                     "source": None})
            _drain_out(1, None, False, None, left, entries, at)
            if not ok:
                return 1
            return exit_corrupt
        if status == "ok" and "filed" in answer:
            # Filed as a studio pitch (STUDIO=1), not posted: back the
            # entry off so it does not block the queue every slot.
            print(f"post-queue: $TEENY_CLI do filed {entry['id']} as a "
                  "studio pitch, not a post; backing it off", file=sys.stderr)
            entries, _ = _record_on_entry(
                queue, entry["id"], lambda live: _back_off(live, at))
            _drain_out(0, "studio_pitch", False, None, _active_left(entries), entries, at)
            return exit_corrupt
        if status == "ok" and result.get("dry_run"):
            # Nothing was posted and the entry is not at fault, but
            # leaving it due would retry the same entry every slot and
            # block the queue: back it off without a refusal.
            print("post-queue: $TEENY_CLI do answered dry_run; nothing was "
                  f"posted and {entry['id']} is backed off", file=sys.stderr)
            entries, _ = _record_on_entry(
                queue, entry["id"], lambda live: _back_off(live, at))
            _drain_out(0, None, False, None, _active_left(entries), entries, at)
            return exit_corrupt or 1
        if status == "refused":
            rule = result.get("rule")
            if rule == "x_paused":
                next_try, source = refusal_next_try(result, at)
                ok = write_pause(pfile, {"paused": True, "next_try": next_try,
                                         "seen_at": now, "rule": "x_paused",
                                         "source": source})
                def record_pause(live, at=at):
                    if live.get("status") in ACTIVE_STATUSES:
                        _apply_refused(live, "x_paused", at)
                    else:
                        _clear_claim(live)
                entries, _ = _record_on_entry(queue, entry["id"], record_pause)
                _drain_out(0, "x_paused", True, next_try, _active_left(entries), entries, at)
                if not ok:
                    return 1
                return exit_corrupt
            # The hand's daily-cap rule is `daily_cap`, not `cap`
            # (posting_rules.check_daily_cap), and its link-budget rule
            # `links` is also a not-today refusal: both take the `cap`
            # path and retry at the next UTC day instead of parking after
            # three 15-minute retries. A quote's gap is `quote_gap`, never
            # this verb's. A `gap` refusal carries the next slot in
            # `next_at` (posting_rules._too_soon), so the entry waits
            # until then instead of a fixed 6 hours, and gap refusals
            # never park it: the beat and the mind post originals too, so
            # a due entry collects them for timing alone. A guard hold
            # arrives with no rule (`{"refused": "held", "hold_id": ...}`):
            # a held text is never sent again by the drain, so it parks at
            # once instead of being resent at the next two slots (a new
            # hold row and judge call each time, and a double post if the
            # holds are later released). A `judge_failed` hold parks the
            # same way: the guard's rescreen already owns retrying it (it
            # re-judges the held text and can publish it itself), so a
            # drain back-off would leave two senders for one text and the
            # later one would post it again. The hold id is kept on the
            # entry so the mind can find the hold. A `rewrite` refusal
            # likewise parks at once. Any other refusal with no rule backs
            # off 6 hours; anything else the hand refused with a rule
            # (length, ...) is recorded as `other`.
            held = result.get("refused") == "held"
            park_now = held or bool(result.get("rewrite"))
            back_off = not rule and not held and not result.get("rewrite")
            reason = {"gap": "gap", "daily_cap": "cap", "links": "cap",
                      "voice": "voice"}.get(rule, "other")
            retry_at = gap_retry_at(result, at) if reason == "gap" else None
            hold_id = result.get("hold_id")
            if not (isinstance(hold_id, str)
                    or (isinstance(hold_id, int)
                        and not isinstance(hold_id, bool))):
                hold_id = None
            overflow = []
            def refuse(live, reason=reason, at=at, park_now=park_now,
                       back_off=back_off, retry_at=retry_at,
                       hold_id=hold_id):
                if live.get("status") in ACTIVE_STATUSES:
                    try:
                        _apply_refused(live, reason, at, retry_at)
                    except OverflowError:
                        overflow.append(True)
                        _clear_claim(live)
                        return
                    if hold_id is not None:
                        live["hold_id"] = hold_id
                    if live.get("status") in ACTIVE_STATUSES:
                        if park_now:
                            live["status"] = "parked"
                            live["next_try"] = None
                        elif back_off:
                            live["next_try"] = fmt_time(at + GAP_RETRY)
                else:
                    _clear_claim(live)
            entries, _ = _record_on_entry(queue, entry["id"], refuse)
            if overflow:
                print(f"post-queue: retry time for {reason!r} is out "
                      f"of range; {entry['id']} stays queued",
                      file=sys.stderr)
                return exit_corrupt or 1
            _drain_out(0, reason, False,
                       retry_at.timestamp() if retry_at is not None else None,
                       _active_left(entries), entries, at)
            return exit_corrupt
        if status == "error" and "result" not in answer:
            # The broker client itself answered, with no hand result: it
            # never reached a hand (`{"status": "error", "error": "the
            # broker is not answering at ..."}` in bin/lib/broker_client.py),
            # so nothing was sent. Clear the claim like the OSError branch
            # and leave the entry due for the next slot, instead of
            # quietly taking it out of the queue while the spine is down.
            print(f"post-queue: $TEENY_CLI do could not reach the broker "
                  f"({answer.get('error')!r}); {entry['id']} stays queued",
                  file=sys.stderr)
            entries, _ = _record_on_entry(queue, entry["id"], _clear_claim)
            _drain_out(0, None, False, None, _active_left(entries), entries, at)
            return exit_corrupt or 1
        # An error with a hand result, or an ok answer with no post id and
        # no refusal body: the post may have gone out (the hand raises
        # rather than resend when the provider accepts without an id), so
        # the outcome is unknown: the claim stays, the entry leaves
        # automatic selection until reconciled, and the pause file is left
        # unchanged.
        print(f"post-queue: $TEENY_CLI do failed with no refusal body "
              f"(status {status!r}); {entry['id']}'s outcome is unknown "
              "and it stays claimed", file=sys.stderr)
        entries, _ = _record_on_entry(
            queue, entry["id"],
            lambda live: live.__setitem__("unknown_at", fmt_time(at)))
        _drain_out(0, None, False, None, _active_left(entries), entries, at)
        return exit_corrupt or 1


def cmd_pause_status(flags, pos, at):
    """Print the pause file. Exits 0, or 2 when the file was corrupt (it
    was set aside as `.bad`). A missing file is not paused."""
    if pos:
        return fail("usage: pause-status takes no arguments")
    pause, corrupt = read_pause(pause_path(flags))
    if corrupt:
        return 2
    seen_at = pause.get("seen_at")
    if not isinstance(seen_at, (int, float)) or isinstance(seen_at, bool):
        seen_at = at.timestamp()
    print(json.dumps({"paused": bool(pause.get("paused")),
                      "next_try": pause.get("next_try"),
                      "seen_at": seen_at,
                      "rule": pause.get("rule"),
                      "source": pause.get("source")}, sort_keys=True))
    return 0


COMMANDS = {
    "add": cmd_add,
    "next": cmd_next,
    "refused": cmd_refused,
    "sent": cmd_sent,
    "stats": cmd_stats,
    "drain": cmd_drain,
    "pause-status": cmd_pause_status,
}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        flags, pos = split_flags(argv)
    except ValueError as e:
        return fail(str(e))
    if not pos or pos[0] not in COMMANDS:
        print("usage: post-queue <add|next|refused|sent|stats|drain|pause-status> ...",
              file=sys.stderr)
        return 1
    command = pos[0]
    # A flag that belongs to another command is a mistyped command, not
    # a word to discard: `sent <id> --reason gap` used to close the
    # entry and `next --kind release` answered as if unfiltered.
    allowed = {"add": {"kind", "ready", "expires"}, "next": set(),
               "refused": {"reason"}, "sent": set(),
               "stats": {"since", "days"},
               "drain": {"pause-file", "drain-lock"},
               "pause-status": {"pause-file"}}[command] | {"queue", "now"}
    for flag in flags:
        if flag not in allowed:
            return fail(f"--{flag} does not belong to {command}")
    # A word past the command's own arguments is a mistyped command,
    # not a word to discard: `sent <id> later` used to close the entry
    # and `add <ref> 0 <expiry> urgent` queued it, both looking like
    # they had done what was asked.
    most = {"add": 3, "next": 1, "refused": 2, "sent": 1, "stats": 1,
            "drain": 0, "pause-status": 0}[command]
    if len(pos) - 1 > most:
        return fail(f"{command} takes at most {most} argument(s), got {pos[most + 1]!r} extra")
    # A value named twice is refused before the queue lock is taken, so
    # the usage error creates neither the queue directory nor its lock
    # file (and an unwritable parent cannot mask it as exit 2).
    args = pos[1:]
    if command == "add" and "expires" in flags and len(args) > 2:
        return fail("give expiry either positionally or with --expires, not both")
    if command == "next" and args and "now" in flags:
        return fail("give the time either positionally or with --now, not both")
    if command == "refused" and "reason" in flags and len(args) > 1:
        return fail("give the reason either positionally or with --reason, not both")
    if command == "stats" and "since" in flags and args:
        return fail("give the time either positionally or with --since, not both")
    if command == "stats" and "days" in flags and ("since" in flags or args):
        return fail("give --since or --days, not both")
    at = parse_time(flags["now"]) if "now" in flags else None
    if "now" in flags and at is None:
        return fail(f"bad --now time {flags['now']!r}")
    if at is None:
        at = now_utc()
    # `drain` takes its own locks (the non-blocking drain lock, then the
    # queue lock around each read-change-write, never across the `do`
    # call); `pause-status` touches no queue. The rest run under the queue
    # lock, as before.
    if command in ("drain", "pause-status"):
        return COMMANDS[command](flags, pos[1:], at)
    path = flags.get("queue") or os.environ.get("POST_QUEUE_FILE") or default_queue_path()
    with locked(path):
        return COMMANDS[command](flags, pos[1:], at)


if __name__ == "__main__":
    raise SystemExit(main())
