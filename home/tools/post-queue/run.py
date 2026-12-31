#!/usr/bin/env python3
"""post-queue: one queue for Teeny's staged original posts.

A small tool of Teeny's, run inside her own home folder. It stores draft
references and times in one JSON Lines file and never posts: publishing still
goes through the existing broker, guard, posting rules and caps.

    python3 run.py add <ref> [priority] [expiry]
    python3 run.py next [--now <time>]
    python3 run.py refused <id> [--reason gap|cap|voice|other]
    python3 run.py sent <id>
    python3 run.py stats [--since <time> | --days N]
    python3 run.py status [--now <time>]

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
  refusal without moving the retry time. Three non-cap refusals park the
  entry, whether it is `queued` or `waiting`.
- `sent` closes an entry and records `posted`.
- Every result is appended to `events`: `posted`, `carried`, `expired` or
  `refused`. `stats --days 7` counts those events in the window, including
  `no_slot_refused` separately. `no_slot_lost` counts final expiry/refusal
  events after a no-slot carry, and `longest_ready_to_posted_seconds` is
  the longest completed wait. Legacy entries without events still load.

- `status` reports queue depth, counts per state (`due`, `queued`, `waiting`,
  `needs-rewrite`, `parked`, `refused`, `sent`, `expired`), oldest due age in
  hours, the `next` pick without consuming it, and how many draft references
  fail to resolve inside `state/home/`. It writes the same JSON to
  `state/home/work/post-queue-status.json`.

Exit codes: 0 on success, 1 on a usage error (unknown id, bad reason, bad
time), 2 when the queue file cannot be read or is malformed, 3 when `status`
cannot write its work file.
"""
import contextlib
import datetime
import fcntl
import json
import os
import stat
import sys
import uuid

GAP_RETRY = datetime.timedelta(hours=6)
STALE_WINDOW = datetime.timedelta(hours=24)
PARK_AFTER_REFUSALS = 3
REASONS = ("gap", "cap", "voice", "other")
KINDS = ("release", "show", "news", "thought")
RESULTS = ("posted", "carried", "expired", "refused")
ACTIVE_STATUSES = ("queued", "waiting")
STATUS_WORK_NAME = "post-queue-status.json"
STATUS_STATES = ("due", "queued", "waiting", "needs-rewrite", "parked", "refused", "sent", "expired")
DEPTH_EXCLUDED_STATES = ("sent", "expired", "parked")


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
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc)


def next_utc_day(at):
    """The next daily-cap reset: midnight at the start of the next UTC day."""
    return (at + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def default_queue_path():
    cli = os.environ.get("TEENY_CLI")
    if cli:
        base = os.path.normpath(os.path.join(os.path.dirname(cli), "..", "work"))
    else:
        base = "work"
    return os.path.join(base, "post-queue.jsonl")


def mind_home_dir(queue_path):
    """The mind's home directory (`state/home/`) used to resolve draft refs."""
    cli = os.environ.get("TEENY_CLI")
    if cli:
        return os.path.normpath(os.path.join(os.path.dirname(cli), ".."))
    qdir = os.path.dirname(os.path.abspath(queue_path))
    if os.path.basename(qdir) == "work":
        return os.path.dirname(qdir)
    return qdir


def status_work_path(queue_path):
    """Where `status` writes post-queue-status.json (`state/home/work/`)."""
    cli = os.environ.get("TEENY_CLI")
    if cli:
        base = os.path.normpath(os.path.join(os.path.dirname(cli), "..", "work"))
    else:
        base = os.path.dirname(os.path.abspath(queue_path))
    return os.path.join(base, STATUS_WORK_NAME)


def _same_path(a, b):
    try:
        if os.path.exists(a) and os.path.exists(b) and os.path.samefile(a, b):
            return True
    except (OSError, ValueError):
        pass
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def _normalize_seps(value):
    """Normalize alternate host path separators to '/' without rewriting
    literal backslashes on POSIX filesystems where os.altsep is None."""
    if os.altsep:
        return value.replace(os.sep, "/").replace(os.altsep, "/")
    return value


def _ends_with_dir(norm_path):
    """True when a normalized path has a trailing '/' or '.' component, which
    requires the target to be a directory rather than a regular file."""
    return norm_path.endswith("/") or norm_path.split("/")[-1] == "."


def _split_symlink_target(target, home_real):
    """Split one raw symlink target into ('abs'|'rel', segments, trailing_dir)
    without following any further links. Absolute targets outside home_real
    return None."""
    if not target or "\x00" in target:
        return None
    t_norm = _normalize_seps(target)
    trailing_dir = _ends_with_dir(t_norm)
    if t_norm.startswith("/") or os.path.isabs(target) or os.path.splitdrive(target)[0]:
        h_norm = _normalize_seps(home_real).rstrip("/")
        prefix = h_norm + "/"
        if os.name == "nt":
            t_cmp, h_cmp, p_cmp = os.path.normcase(t_norm), os.path.normcase(h_norm), os.path.normcase(prefix)
            if t_cmp == h_cmp:
                return ("abs", [], True)
            if not t_cmp.startswith(p_cmp):
                return None
        else:
            if t_norm == h_norm:
                return ("abs", [], True)
            if not t_norm.startswith(prefix):
                return None
        rel_suffix = t_norm[len(prefix):]
        segs = [part for part in rel_suffix.split("/") if part and part != "."]
        return ("abs", segs, trailing_dir)
    segs = [part for part in t_norm.split("/") if part and part != "."]
    return ("rel", segs, trailing_dir)


def ref_resolves(ref, home_dir):
    """True when `ref` names an existing regular file strictly inside `home_dir`.
    Resolves one component and one symlink hop at a time using dir_fd and
    O_NOFOLLOW when available, so detour symlinks and TOCTOU swaps cannot
    escape `home_dir`."""
    if not isinstance(ref, str) or not ref.strip() or "\x00" in ref:
        return False
    ref_norm = _normalize_seps(ref)
    if ref_norm.startswith("/") or os.path.isabs(ref):
        return False
    if os.path.splitdrive(ref)[0]:
        return False
    if _ends_with_dir(ref_norm):
        return False
    raw_parts = ref_norm.split("/")
    if any(part == ".." for part in raw_parts):
        return False
    parts = [part for part in raw_parts if part and part != "."]
    if not parts:
        return False
    try:
        home_real = os.path.realpath(home_dir)
        use_dir_fd = (
            hasattr(os, "O_NOFOLLOW")
            and os.open in os.supports_dir_fd
            and os.stat in os.supports_dir_fd
            and os.stat in os.supports_follow_symlinks
            and os.readlink in os.supports_dir_fd
        )
        if use_dir_fd:
            # Prefer search-only descriptors (O_PATH on Linux, O_SEARCH on BSD)
            # so execute-only (0111) directories still resolve without O_RDONLY.
            dir_base_flag = getattr(os, "O_PATH", getattr(os, "O_SEARCH", os.O_RDONLY))
            open_dir_flags = dir_base_flag | getattr(os, "O_DIRECTORY", 0)
            nofollow_dir_flags = open_dir_flags | os.O_NOFOLLOW
            dir_fds = [os.open(home_real, open_dir_flags)]
            try:
                pending = list(parts)
                symlinks_left = 40
                while pending:
                    part = pending.pop(0)
                    if part == ".":
                        continue
                    if part == "..":
                        if len(dir_fds) <= 1:
                            return False
                        os.close(dir_fds.pop())
                        continue
                    if pending:
                        try:
                            next_fd = os.open(part, nofollow_dir_flags, dir_fd=dir_fds[-1])
                        except OSError:
                            st = os.stat(part, dir_fd=dir_fds[-1], follow_symlinks=False)
                            if not stat.S_ISLNK(st.st_mode) or symlinks_left <= 0:
                                return False
                            symlinks_left -= 1
                            parsed = _split_symlink_target(os.readlink(part, dir_fd=dir_fds[-1]), home_real)
                            if parsed is None:
                                return False
                            kind, segs, _ = parsed
                            if kind == "abs":
                                while len(dir_fds) > 1:
                                    os.close(dir_fds.pop())
                            pending = segs + pending
                        else:
                            dir_fds.append(next_fd)
                    else:
                        st = os.stat(part, dir_fd=dir_fds[-1], follow_symlinks=False)
                        if stat.S_ISLNK(st.st_mode):
                            if symlinks_left <= 0:
                                return False
                            symlinks_left -= 1
                            parsed = _split_symlink_target(os.readlink(part, dir_fd=dir_fds[-1]), home_real)
                            if parsed is None:
                                return False
                            kind, segs, trailing_dir = parsed
                            if kind == "abs":
                                while len(dir_fds) > 1:
                                    os.close(dir_fds.pop())
                            if trailing_dir or not segs:
                                return False
                            pending = segs
                        else:
                            return stat.S_ISREG(st.st_mode)
                return False
            finally:
                for fd in reversed(dir_fds):
                    with contextlib.suppress(OSError):
                        os.close(fd)

        # Fallback for platforms without dir_fd/O_NOFOLLOW: resolve one
        # component and one symlink hop at a time while pinning each accepted
        # ancestor's (st_dev, st_ino) identity and verifying it is not a
        # symlink before and after every child lookup.
        home_st = os.lstat(home_real)
        if not stat.S_ISDIR(home_st.st_mode) or stat.S_ISLNK(home_st.st_mode):
            return False
        dir_ids = [(home_real, (home_st.st_dev, home_st.st_ino))]

        def _ancestors_intact():
            for anc_path, expected_id in dir_ids:
                anc_st = os.lstat(anc_path)
                if not stat.S_ISDIR(anc_st.st_mode) or stat.S_ISLNK(anc_st.st_mode):
                    return False
                if expected_id != (0, 0) and (anc_st.st_dev, anc_st.st_ino) != expected_id:
                    return False
                anc_real = os.path.realpath(anc_path)
                if os.path.normcase(anc_real) != os.path.normcase(anc_path):
                    return False
            return True

        rel_stack = []
        pending = list(parts)
        symlinks_left = 40
        while pending:
            part = pending.pop(0)
            if part == ".":
                continue
            if part == "..":
                if not rel_stack:
                    return False
                rel_stack.pop()
                dir_ids.pop()
                continue
            if not _ancestors_intact():
                return False
            cur = os.path.join(home_real, *rel_stack, part)
            st = os.lstat(cur)
            if not _ancestors_intact():
                return False
            if stat.S_ISLNK(st.st_mode):
                if symlinks_left <= 0:
                    return False
                symlinks_left -= 1
                parsed = _split_symlink_target(os.readlink(cur), home_real)
                if parsed is None:
                    return False
                kind, segs, trailing_dir = parsed
                if kind == "abs":
                    rel_stack.clear()
                    del dir_ids[1:]
                if not pending and (trailing_dir or not segs):
                    return False
                pending = segs + pending
            elif pending:
                if not stat.S_ISDIR(st.st_mode):
                    return False
                rel_stack.append(part)
                dir_ids.append((cur, (st.st_dev, st.st_ino)))
            else:
                if not stat.S_ISREG(st.st_mode):
                    return False
                final_real = os.path.realpath(cur)
                if not _ancestors_intact():
                    return False
                return os.path.commonpath([home_real, final_real]) == home_real and final_real != home_real
        return False
    except (OSError, ValueError):
        return False


def _write_status_file(path, payload):
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    tmp = os.path.join(parent, f".{os.path.basename(path)}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(payload, sort_keys=True) + "\n")
        os.replace(tmp, path)
    except (OSError, ValueError):
        with contextlib.suppress(OSError, ValueError):
            os.unlink(tmp)
        raise


def _is_entry(row):
    """A queue row the commands can run without crashing: an object whose
    typed fields have the types the tool itself writes. A hand edit, a
    corrupt write or an old row with a mistyped field fails this, so the
    load below reports it instead of a command crashing on it later."""
    if not isinstance(row, dict):
        return False
    for key in ("id", "ref", "kind", "status"):
        if key in row and not isinstance(row[key], str):
            return False
    if "id" in row and not row["id"].strip():
        return False
    if "ref" in row and not row["ref"].strip():
        return False
    for key in ("added", "ready", "expires", "next_try"):
        if key in row and row[key] is not None and not isinstance(row[key], str):
            return False
    for key in ("priority", "refusal_count"):
        if key in row and (not isinstance(row[key], int)
                           or isinstance(row[key], bool)):
            return False
    if "refusal_count" in row and row["refusal_count"] < 0:
        return False
    if "events" in row:
        if not isinstance(row["events"], list):
            return False
        for item in row["events"]:
            if not isinstance(item, dict):
                return False
            if "result" in item and not isinstance(item["result"], str):
                return False
            if "at" in item and item["at"] is not None and not isinstance(item["at"], str):
                return False
            if "reason" in item and item["reason"] is not None and not isinstance(item["reason"], str):
                return False
    if "refusals" in row:
        if not isinstance(row["refusals"], list):
            return False
        for item in row["refusals"]:
            if not isinstance(item, dict):
                return False
            if "reason" in item and item["reason"] is not None and not isinstance(item["reason"], str):
                return False
            if "at" in item and item["at"] is not None and not isinstance(item["at"], str):
                return False
    return True


def load_queue(path):
    """Read the queue file. Returns a list of entries; a missing file is empty."""
    try:
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            text = f.read().removeprefix("\ufeff")
            lines = text.splitlines()
    except (OSError, UnicodeDecodeError, ValueError) as e:
        print(f"post-queue: cannot read {path}: {e}", file=sys.stderr)
        raise SystemExit(2)
    entries = []
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            # A line nested deeper than this interpreter can parse (json
            # recurses per level), or holding an integer past Python's
            # digit-conversion limit, is unreadable like invalid JSON.
            print(f"post-queue: unreadable line in {path}: {line[:80]!r}", file=sys.stderr)
            raise SystemExit(2)
        if not _is_entry(row):
            print(f"post-queue: unreadable line in {path}: {line[:80]!r}", file=sys.stderr)
            raise SystemExit(2)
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


_VALUE_FLAGS = ("--queue", "--now", "--reason", "--since", "--days",
                "--kind", "--ready", "--expires")


def split_flags(argv):
    """Split --flag value pairs out of argv; the rest are positionals."""
    flags = {}
    positional = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--":
            positional.extend(argv[i + 1:])
            break
        if arg in _VALUE_FLAGS:
            if i + 1 >= len(argv) or argv[i + 1] in _VALUE_FLAGS:
                raise ValueError(f"{arg} requires a value")
            flags[arg[2:]] = argv[i + 1]
            i += 2
        elif arg.startswith("--"):
            raise ValueError(f"unknown flag {arg}")
        else:
            positional.append(arg)
            i += 1
    return flags, positional


def fail(message):
    print(f"post-queue: {message}", file=sys.stderr)
    return 1


def new_entry(ref, priority, expires, at, kind="thought", ready=None):
    return {
        "id": uuid.uuid4().hex[:8],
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
    stale = expires is not None and (expires - at) <= STALE_WINDOW
    return (
        0 if entry.get("kind", "thought") == "release" else 1,
        0 if stale else 1,
        fmt_time(expires) if stale else "",
        entry.get("ready") or entry.get("added") or "",
        -int(entry.get("priority", 0)),
        entry.get("id", ""),
    )


def cmd_add(flags, pos, at):
    if not pos or len(pos) > 3:
        return fail("usage: add <ref> [priority] [expiry] [--kind KIND] [--ready TIME]")
    ref = pos[0]
    if not ref.strip() or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in ref):
        return fail(f"ref must be a non-empty printable string, got {ref!r}")
    try:
        priority = int(pos[1]) if len(pos) > 1 else 0
    except ValueError:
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
    path = flags.get("queue") or os.environ.get("POST_QUEUE_FILE") or default_queue_path()
    entries = load_queue(path)
    expired_changed = close_expired(entries, at)
    for entry in entries:
        if entry.get("ref") == ref and entry.get("status") in ACTIVE_STATUSES:
            if expired_changed:
                save_queue(path, entries)
            print(json.dumps({"already_queued": True, "entry": entry}, sort_keys=True))
            return 0
    entry = new_entry(ref, priority, expires, at, kind, ready)
    entries.append(entry)
    save_queue(path, entries)
    print(json.dumps({"already_queued": False, "entry": entry}, sort_keys=True))
    return 0


def cmd_next(flags, pos, at):
    if len(pos) > 1 or ("now" in flags and pos):
        return fail("usage: next [--now <time>]")
    when = parse_time(flags.get("now") or (pos[0] if pos else None)) or at
    if pos and parse_time(pos[0]) is None and not flags.get("now"):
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


def cmd_refused(flags, pos, at):
    if not pos or len(pos) > 2 or ("reason" in flags and len(pos) > 1):
        return fail("usage: refused <id> [--reason gap|cap|voice|other]")
    entry_id = pos[0]
    reason = flags.get("reason") or (pos[1] if len(pos) > 1 else None)
    if reason not in REASONS:
        return fail(f"reason must be one of {', '.join(REASONS)}, got {reason!r}")
    path = flags.get("queue") or os.environ.get("POST_QUEUE_FILE") or default_queue_path()
    entries = load_queue(path)
    entry = next((e for e in entries if e.get("id") == entry_id), None)
    if entry is None:
        return fail(f"no entry with id {entry_id!r}")
    if entry.get("status") not in ACTIVE_STATUSES:
        return fail(f"entry {entry_id!r} is {entry.get('status')}, not active")
    close_expired(entries, at)
    if entry.get("status") == "expired":
        save_queue(path, entries)
        return fail(f"entry {entry_id!r} expired before the refusal was recorded")
    retry_at = None
    try:
        if reason == "cap":
            retry_at = fmt_time(next_utc_day(at))
        elif reason == "gap":
            retry_at = fmt_time(at + GAP_RETRY)
    except OverflowError:
        return fail(f"cannot schedule {reason} retry from --now time {fmt_time(at)!r}")
    entry.setdefault("refusals", []).append({"reason": reason, "at": fmt_time(at)})
    entry["refusal_count"] = len(entry["refusals"])
    if reason == "cap":
        entry["status"] = "waiting"
        entry["next_try"] = retry_at
        record_result(entry, "carried", at, "no-slot")
    else:
        record_result(entry, "refused", at, reason)
        if reason == "gap":
            entry["next_try"] = retry_at
        elif reason == "voice":
            entry["status"] = "needs-rewrite"
            entry["next_try"] = None
    non_cap = sum(1 for r in entry["refusals"] if r.get("reason") != "cap")
    if non_cap >= PARK_AFTER_REFUSALS and entry["status"] in ACTIVE_STATUSES:
        entry["status"] = "parked"
        entry["next_try"] = None
    save_queue(path, entries)
    print(json.dumps({"entry": entry}, sort_keys=True))
    return 0


def cmd_sent(flags, pos, at):
    if len(pos) != 1:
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
    entry["status"] = "sent"
    entry["next_try"] = None
    record_result(entry, "posted", at)
    save_queue(path, entries)
    print(json.dumps({"entry": entry}, sort_keys=True))
    return 0


def cmd_stats(flags, pos, at):
    if len(pos) > 1 or ("since" in flags and pos):
        return fail("usage: stats [--since <time> | --days N]")
    since_text = flags["since"] if "since" in flags else (pos[0] if pos else None)
    if since_text is not None and "days" in flags:
        return fail("give --since or --days, not both")
    since = parse_time(since_text)
    if since_text is not None and since is None:
        return fail(f"bad time {since_text!r}")
    days = None
    if "days" in flags:
        try:
            days = int(flags["days"])
            since = at - datetime.timedelta(days=days)
        except (ValueError, OverflowError):
            return fail(f"days must be a positive integer, got {flags['days']!r}")
        if days < 1:
            return fail("days must be a positive integer")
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
        carried_at = None
        lost = False
        for index, event in enumerate(events):
            when = parse_time(event.get("at"))
            result = event.get("result")
            if days is not None:
                if when is None or when > at:
                    continue
                # Only the last event through --now decides a loss. A later
                # acknowledgement can undo expiry once it enters the window.
                # A parked/rewrite status belongs only to the final refusal
                # on file, never to an earlier retryable one.
                terminal_refusal = (result == "refused" and index == len(events) - 1
                                    and e.get("status") in ("parked", "needs-rewrite"))
                carried_before = carried_at is not None and carried_at <= when
                lost = when >= since and carried_before and (result == "expired" or terminal_refusal)
                if result == "carried" and event.get("reason") == "no-slot":
                    carried_at = when if carried_at is None or when < carried_at else carried_at
            if since is not None and (when is None or when < since):
                continue
            if result in RESULTS and days is not None:
                counts[result] += 1
                day = counts["by_day"].setdefault(
                    fmt_time(when)[:10], dict.fromkeys(RESULTS, 0))
                day[result] += 1
            if result == "carried" and event.get("reason") == "no-slot":
                counts["no_slot_refused"] += 1
            if result == "posted" and days is not None and when is not None:
                ready = parse_time(e.get("ready") or e.get("added"))
                if ready is not None:
                    wait = max(0, int((when - ready).total_seconds()))
                    counts["longest_ready_to_posted_seconds"] = max(
                        counts["longest_ready_to_posted_seconds"], wait)
        if lost:
            counts["no_slot_lost"] += 1
    print(json.dumps(counts, sort_keys=True))
    return 0


def _validate_status_entry(entry):
    ref = entry.get("ref")
    if not isinstance(ref, str) or not ref.strip():
        return False
    has_added = "added" in entry and entry["added"] is not None
    has_ready = "ready" in entry and entry["ready"] is not None
    added_dt = parse_time(entry["added"]) if has_added else None
    ready_dt = parse_time(entry["ready"]) if has_ready else None
    if has_added and added_dt is None:
        return False
    if has_ready and ready_dt is None:
        return False
    if (ready_dt or added_dt) is None:
        return False
    for key in ("expires", "next_try"):
        if key in entry and entry[key] is not None and parse_time(entry[key]) is None:
            return False
    return True


def cmd_status(flags, pos, at):
    if len(pos) > 1 or ("now" in flags and pos):
        return fail("usage: status [--now <time>]")
    if pos and parse_time(pos[0]) is None and not flags.get("now"):
        return fail(f"bad time {pos[0]!r}")
    when = parse_time(flags.get("now") or (pos[0] if pos else None)) or at
    path = flags.get("queue") or os.environ.get("POST_QUEUE_FILE") or default_queue_path()
    work_path = status_work_path(path)
    if _same_path(path, work_path):
        print(f"post-queue: status output path collides with queue path {path}", file=sys.stderr)
        return 2
    by_state = dict.fromkeys(STATUS_STATES, 0)

    if not os.path.exists(path):
        report = {
            "depth": 0,
            "by_state": by_state,
            "oldest_due_age_h": None,
            "next": None,
            "unresolved": 0,
            "entries": [],
            "queue_file": "missing",
            "generated": fmt_time(when),
        }
        try:
            _write_status_file(work_path, report)
        except (OSError, ValueError) as e:
            print(f"post-queue: cannot write {work_path}: {e}", file=sys.stderr)
            return 3
        print(json.dumps(report, sort_keys=True))
        return 0

    try:
        entries = load_queue(path)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    for entry in entries:
        if not _validate_status_entry(entry):
            print(f"post-queue: malformed entry in {path}: missing reference or time", file=sys.stderr)
            return 2

    expired_changed = close_expired(entries, when)
    home_dir = mind_home_dir(path)
    entry_rows = []
    due_ages = []
    for entry in entries:
        state = "due" if is_due(entry, when) else (entry.get("status") or "unknown")
        by_state[state] = by_state.get(state, 0) + 1
        origin = parse_time(entry.get("ready")) or parse_time(entry.get("added"))
        age_h = round(max(0.0, (when - origin).total_seconds() / 3600.0), 1)
        resolves = ref_resolves(entry["ref"], home_dir)
        entry_rows.append({
            "ref": entry["ref"],
            "state": state,
            "age_h": age_h,
            "resolves": resolves,
        })
        if state == "due":
            due_ages.append(age_h)

    due = [e for e in entries if is_due(e, when)]
    due.sort(key=lambda e: next_score(e, when))
    depth = sum(1 for row in entry_rows if row["state"] not in DEPTH_EXCLUDED_STATES)
    unresolved = sum(1 for row in entry_rows if not row["resolves"])
    report = {
        "depth": depth,
        "by_state": by_state,
        "oldest_due_age_h": max(due_ages) if due_ages else None,
        "next": due[0]["ref"] if due else None,
        "unresolved": unresolved,
        "entries": entry_rows,
        "generated": fmt_time(when),
    }

    try:
        _write_status_file(work_path, report)
    except (OSError, ValueError) as e:
        print(f"post-queue: cannot write {work_path}: {e}", file=sys.stderr)
        return 3

    if expired_changed:
        save_queue(path, entries)

    print(json.dumps(report, sort_keys=True))
    return 0


COMMANDS = {
    "add": cmd_add,
    "next": cmd_next,
    "refused": cmd_refused,
    "sent": cmd_sent,
    "stats": cmd_stats,
    "status": cmd_status,
}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        flags, pos = split_flags(argv)
    except ValueError as e:
        return fail(str(e))
    if not pos or pos[0] not in COMMANDS:
        print("usage: post-queue <add|next|refused|sent|stats|status> ...", file=sys.stderr)
        return 1
    command = pos[0]
    at = parse_time(flags.get("now"))
    if "now" in flags and at is None:
        return fail(f"bad --now time {flags['now']!r}")
    if at is None:
        at = now_utc()
    path = flags.get("queue") or os.environ.get("POST_QUEUE_FILE") or default_queue_path()
    with locked(path):
        return COMMANDS[command](flags, pos[1:], at)


if __name__ == "__main__":
    raise SystemExit(main())
