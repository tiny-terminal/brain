#!/usr/bin/env python3
"""Skip a routine read until its last answer has had time to change.

    changed-since <name> --due
    command | changed-since <name> --min-gap 2h
    changed-since stats --hours 48
    changed-since hash <path>
    changed-since blocked

The read command hashes stdin, remembers the hash and next useful look, and
prints one JSON object. Unchanged answers double the gap up to 12 hours; a
changed answer resets it. A missing or corrupt state file is always due.
Every call appends to log.jsonl beside the state files. No network or keys.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import errno
import fcntl
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

MAX_GAP = dt.timedelta(hours=12)
MAX_STDIN = 2 * 1024 * 1024
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
HEX64 = re.compile(r"[0-9a-fA-F]{64}")
DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")


class PathNotAllowedError(Exception):
    """Raised when a target path escapes the allowed roots or is not a regular file."""


def parse_time(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except (ValueError, OverflowError):
        return None


def fmt_time(value):
    return value.astimezone(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def duration(value):
    match = re.fullmatch(r"([1-9][0-9]{0,3})([mh])", value or "")
    if not match:
        raise ValueError("duration must be 1-9999m or 1-9999h")
    unit = "minutes" if match[2] == "m" else "hours"
    return dt.timedelta(**{unit: int(match[1])})


def state_dir(flags):
    configured = flags.get("state-dir") or os.environ.get("CHANGED_SINCE_DIR")
    if configured:
        return Path(configured)
    if os.environ.get("TEENY_CLI"):
        return Path("/h/work/changed-since")
    return Path("work/changed-since")


def repo_dir(flags):
    configured = flags.get("repo-dir") or os.environ.get("CHANGED_SINCE_REPO_DIR")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[3]


def home_dir(flags):
    configured = flags.get("home-dir") or os.environ.get("CHANGED_SINCE_HOME_DIR")
    if configured:
        return Path(configured)
    teeny_cli = os.environ.get("TEENY_CLI")
    if teeny_cli:
        cli_path = Path(teeny_cli)
        if cli_path.is_absolute() and len(cli_path.parts) >= 3 and cli_path.parent.name == "bin":
            return cli_path.parent.parent
        return Path("/h")
    repo = repo_dir(flags).resolve(strict=False)
    # Working-copy layout lives under state/home/repo/ (home/README.md).
    if repo.name == "repo" and (
        (repo.parent.name == "home" and repo.parent.parent.name == "state")
        or (repo.parent / "notes").is_dir()
    ):
        return repo.parent
    return repo / "state" / "home"


def blocked_file(flags):
    configured = flags.get("blocked-file") or os.environ.get("CHANGED_SINCE_BLOCKED_FILE")
    if configured:
        return Path(configured)
    return home_dir(flags) / "notes" / "blocked.json"


def valid_name(value):
    if not value or not NAME.fullmatch(value):
        raise ValueError("name must be 1-64 lowercase letters, digits or dashes")
    return value


def load_state(path):
    try:
        raw = path.read_text(encoding="utf-8")
        if len(raw) > 65536:
            raise ValueError("oversize state")
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("state is not an object")
        if not isinstance(value.get("hash"), str) or parse_time(value.get("next_at")) is None:
            raise ValueError("incomplete state")
        gap_seconds = value["gap_seconds"]
        if isinstance(gap_seconds, bool) or not isinstance(gap_seconds, (int, float)):
            raise ValueError("bad gap")
        gap = dt.timedelta(seconds=gap_seconds)
        if not dt.timedelta(0) < gap <= MAX_GAP:
            raise ValueError("bad gap")
        return value
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError, json.JSONDecodeError):
        return None


def append_log(directory, entry):
    with (directory / "log.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")


def save_state(directory, name, value):
    # Atomic replacement keeps a cut-off wake from turning a good state into
    # a misleading one. The caller holds the per-name lock across read/write.
    fd, temporary = tempfile.mkstemp(prefix=f".{name}.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, directory / f"{name}.json")
    finally:
        if os.path.exists(temporary):
            with contextlib.suppress(OSError):
                os.unlink(temporary)


@contextlib.contextmanager
def locked(directory, name):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / f".{name}.lock").open("a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def emit(**values):
    print(json.dumps(values, sort_keys=True))


def command_due(directory, name, at):
    directory.mkdir(parents=True, exist_ok=True)
    state = load_state(directory / f"{name}.json")
    due = state is None or at >= parse_time(state["next_at"])
    next_at = state["next_at"] if state else None
    append_log(directory, {"at": fmt_time(at), "name": name, "kind": "due", "due": due})
    emit(name=name, due=due, next_at=next_at, reason=None if state else "missing_or_corrupt_state")
    # A not-due result is a normal skip, but must stop a shell `if` from
    # running the producer and advancing the backoff before the next check.
    return 0 if due else 1


def command_read(directory, name, flags, at):
    minimum = duration(flags.get("min-gap", "2h"))
    raw = sys.stdin.buffer.read(MAX_STDIN + 1)
    if len(raw) > MAX_STDIN:
        raise ValueError(f"stdin exceeds {MAX_STDIN} bytes")
    digest = hashlib.sha256(raw).hexdigest()
    path = directory / f"{name}.json"
    with locked(directory, name):
        previous = load_state(path)
        changed = previous is None or previous["hash"] != digest
        if changed:
            gap = min(minimum, MAX_GAP)
        else:
            old_gap = dt.timedelta(seconds=previous["gap_seconds"])
            gap = min(max(old_gap * 2, minimum), MAX_GAP)
        try:
            next_at = at + gap
        except OverflowError:
            raise ValueError("bad --now time") from None
        state = {"hash": digest, "gap_seconds": int(gap.total_seconds()),
                 "last_at": fmt_time(at), "next_at": fmt_time(next_at)}
        save_state(directory, name, state)
        append_log(directory, {"at": fmt_time(at), "name": name, "kind": "read",
                               "changed": changed, "next_at": state["next_at"]})
        emit(name=name, changed=changed, result="changed" if changed else "unchanged",
             next_at=state["next_at"], gap_seconds=state["gap_seconds"])
    return 0


def command_stats(directory, flags, at):
    hours = int(flags.get("hours", "48"))
    if not 1 <= hours <= 24 * 366:
        raise ValueError("hours must be between 1 and 8784")
    # A corrupt log is data to ignore, never a reason to hide a due check.
    try:
        since = at - dt.timedelta(hours=hours)
    except OverflowError:
        raise ValueError("bad --now time") from None
    directory.mkdir(parents=True, exist_ok=True)
    append_log(directory, {"at": fmt_time(at), "name": "stats", "kind": "stats", "hours": hours})
    counts = {"checks_made": 0, "skipped": 0, "changed": 0, "unchanged": 0, "due_calls": 0}
    try:
        lines = (directory / "log.jsonl").read_bytes().splitlines()
    except OSError:
        lines = []
    for raw_line in lines[-100000:]:
        try:
            entry = json.loads(raw_line.decode("utf-8"))
            timestamp = parse_time(entry["at"])
            if timestamp is None or timestamp < since or timestamp > at:
                continue
            if entry.get("kind") == "stats":
                continue
            if entry.get("kind") == "read":
                counts["checks_made"] += 1
                if entry.get("changed") is True:
                    counts["changed"] += 1
                elif entry.get("changed") is False:
                    counts["unchanged"] += 1
            elif entry.get("kind") == "due":
                counts["due_calls"] += 1
                if entry.get("due") is False:
                    counts["skipped"] += 1
        except (ValueError, TypeError, KeyError, RecursionError, json.JSONDecodeError):
            continue
    emit(hours=hours, since=fmt_time(since), **counts)
    return 0


def _is_within(path, root):
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _parse_relative_parts(raw_path):
    if not isinstance(raw_path, str) or not raw_path or "\x00" in raw_path or "\\" in raw_path:
        raise PathNotAllowedError("path_not_allowed")
    try:
        raw_path.encode("utf-8")
    except UnicodeEncodeError:
        raise PathNotAllowedError("path_not_allowed") from None
    if raw_path.startswith("/") or raw_path.endswith("/") or DRIVE_PREFIX.match(raw_path):
        raise PathNotAllowedError("path_not_allowed")
    raw_parts = raw_path.split("/")
    if any(part == ".." for part in raw_parts):
        raise PathNotAllowedError("path_not_allowed")
    parts = tuple(part for part in raw_parts if part and part != ".")
    if not parts or any(len(part.encode("utf-8")) > 255 for part in parts):
        raise PathNotAllowedError("path_not_allowed")
    return parts


def resolve_allowed_path(raw_path, flags):
    """Resolve raw_path inside the checkout or state/home/, or return None if missing."""
    parts = _parse_relative_parts(raw_path)
    try:
        repo_root = repo_dir(flags).resolve(strict=False)
        home_root = home_dir(flags).resolve(strict=False)
    except (OSError, RuntimeError):
        raise PathNotAllowedError("path_not_allowed") from None

    if parts[:2] == ("state", "home"):
        sub = parts[2:]
        if not sub:
            raise PathNotAllowedError("path_not_allowed")
        root, candidate = home_root, home_root.joinpath(*sub)
    else:
        root, candidate = repo_root, repo_root.joinpath(*parts)

    try:
        resolved = candidate.resolve(strict=False)
        exists = os.path.lexists(candidate) or resolved.exists()
    except (OSError, RuntimeError, ValueError):
        raise PathNotAllowedError("path_not_allowed") from None
    if not _is_within(resolved, root):
        raise PathNotAllowedError("path_not_allowed")
    if exists:
        try:
            st = os.stat(resolved)
        except FileNotFoundError:
            return None
        except ValueError:
            raise PathNotAllowedError("path_not_allowed") from None
        except OSError:
            return resolved
        if not stat.S_ISREG(st.st_mode):
            raise PathNotAllowedError("path_not_allowed")
        return resolved
    return None


def hash_file(path):
    open_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    if hasattr(os, "O_BINARY"):
        open_flags |= os.O_BINARY
    try:
        fd = os.open(path, open_flags)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.EISDIR):
            raise PathNotAllowedError("path_not_allowed") from None
        raise
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise PathNotAllowedError("path_not_allowed")
        digest = hashlib.sha256()
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            digest.update(chunk)
        return digest.hexdigest()
    finally:
        os.close(fd)


def command_hash(raw_path, flags):
    try:
        resolved = resolve_allowed_path(raw_path, flags)
    except PathNotAllowedError:
        emit(error="path_not_allowed")
        return 2
    if resolved is None:
        emit(error="missing", path=raw_path)
        return 3
    try:
        digest = hash_file(resolved)
    except PathNotAllowedError:
        emit(error="path_not_allowed")
        return 2
    except OSError:
        emit(error="missing", path=raw_path)
        return 3
    emit(path=raw_path, sha256=digest)
    return 0


def _check_watched_entry(entry, flags):
    what = entry.get("what") if isinstance(entry.get("what"), str) else ""
    watch = entry.get("watch")
    if not isinstance(watch, dict):
        return {"what": what, "path": None, "state": "refused", "was": None, "now": None}
    raw_path = watch.get("path")
    raw_sha = watch.get("sha256")
    if not isinstance(raw_path, str) or not raw_path or not isinstance(raw_sha, str) or not HEX64.fullmatch(raw_sha):
        return {
            "what": what,
            "path": raw_path if isinstance(raw_path, str) else None,
            "state": "refused",
            "was": raw_sha if isinstance(raw_sha, str) else None,
            "now": None,
        }
    expected = raw_sha.lower()
    try:
        resolved = resolve_allowed_path(raw_path, flags)
    except PathNotAllowedError:
        return {"what": what, "path": raw_path, "state": "refused", "was": expected, "now": None}
    if resolved is None:
        return {"what": what, "path": raw_path, "state": "missing", "was": expected, "now": None}
    try:
        current = hash_file(resolved)
    except PathNotAllowedError:
        return {"what": what, "path": raw_path, "state": "refused", "was": expected, "now": None}
    except OSError:
        return {"what": what, "path": raw_path, "state": "missing", "was": expected, "now": None}
    state = "changed" if current != expected else "unchanged"
    return {"what": what, "path": raw_path, "state": state, "was": expected, "now": current}


def command_blocked(directory, flags, at):
    ledger_path = blocked_file(flags)
    try:
        raw = ledger_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        data = []
    except (OSError, UnicodeDecodeError):
        emit(error="blocked_corrupt")
        return 1
    else:
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError, json.JSONDecodeError):
            emit(error="blocked_corrupt")
            return 1
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            emit(error="blocked_corrupt")
            return 1

    entries = []
    unwatched = 0
    for item in data:
        if "watch" not in item:
            unwatched += 1
            continue
        entries.append(_check_watched_entry(item, flags))

    payload = {"checked_at": fmt_time(at), "entries": entries, "unwatched": unwatched}
    try:
        directory.mkdir(parents=True, exist_ok=True)
        save_state(directory, "blocked-check", payload)
    except OSError:
        payload["mirror"] = "failed"
    print(json.dumps(payload, sort_keys=True))
    return 10 if any(entry["state"] in ("changed", "missing") for entry in entries) else 0


def split_flags(argv):
    flags, positional = {}, []
    i = 0
    while i < len(argv):
        if argv[i] in ("--due",):
            flags[argv[i][2:]] = True
            i += 1
        elif argv[i] in ("--min-gap", "--hours", "--state-dir", "--now", "--repo-dir", "--home-dir", "--blocked-file"):
            if i + 1 >= len(argv):
                raise ValueError(f"{argv[i]} needs a value")
            flags[argv[i][2:]] = argv[i + 1]
            i += 2
        elif argv[i].startswith("--"):
            raise ValueError(f"unknown flag {argv[i]}")
        else:
            positional.append(argv[i])
            i += 1
    return flags, positional


def main(argv=None):
    try:
        flags, positional = split_flags(list(sys.argv[1:] if argv is None else argv))
        if not positional:
            raise ValueError(
                "usage: changed-since <name> --due | <name> --min-gap 2h | stats --hours 48 | hash <path> | blocked"
            )
        at = parse_time(flags["now"]) if "now" in flags else dt.datetime.now(dt.timezone.utc)
        if at is None:
            raise ValueError("bad --now time")
        directory = state_dir(flags)
        if positional[0] == "stats":
            if len(positional) != 1:
                raise ValueError("stats takes no name")
            return command_stats(directory, flags, at)
        if positional[0] == "hash":
            if len(positional) != 2:
                raise ValueError("usage: changed-since hash <path>")
            return command_hash(positional[1], flags)
        if positional[0] == "blocked":
            if len(positional) != 1:
                raise ValueError("blocked takes no name")
            return command_blocked(directory, flags, at)
        if len(positional) != 1:
            raise ValueError("give exactly one check name")
        name = valid_name(positional[0])
        if flags.get("due"):
            return command_due(directory, name, at)
        return command_read(directory, name, flags, at)
    except (ValueError, OSError) as error:
        print(f"changed-since: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
