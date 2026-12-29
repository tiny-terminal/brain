#!/usr/bin/env python3
"""keepers: collect landed X originals from pulse as embryo training candidates.

Reads `$TEENY_CLI pulse`, appends new landed X originals (`surface: x`,
`kind: post`, with a post id and text) to `state/home/work/embryo-keepers.jsonl`,
and records their ids atomically in `state/box/tools/keepers/seen.json`.
Posts whose text is absent in pulse are counted in `missing_text` and left
unseen for a later run.

Exit codes:
  0  done (including when nothing was added or another run holds the lock)
  1  pulse failed, timed out after 60 s, or did not answer usable JSON
  3  a state, lock or output file could not be written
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
from pathlib import Path
from typing import Any

PULSE_TIMEOUT_SECS = 60.0
MAX_TIMEOUT_SECS = 300.0
REACH_FIELDS = ("likes", "reposts", "impressions")


class PulseFailed(Exception):
    pass


class WriteFailed(Exception):
    pass


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _paths() -> tuple[Path, Path]:
    """(box_dir, work_file): state/box/tools/keepers and state/home/work/embryo-keepers.jsonl."""
    box_override = (os.environ.get("KEEPERS_BOX_DIR") or "").strip()
    work_override = (os.environ.get("KEEPERS_WORK_FILE") or "").strip()
    cli = (os.environ.get("TEENY_CLI") or "").strip()
    cli_dir = os.path.dirname(cli)

    if work_override:
        work_file = Path(work_override)
    elif cli_dir:
        work_file = Path(cli_dir).parent / "work" / "embryo-keepers.jsonl"
    else:
        work_file = Path("state") / "home" / "work" / "embryo-keepers.jsonl"

    if box_override:
        box_dir = Path(box_override)
    elif os.environ.get("TEENY_BOX") == "keepers" and (os.environ.get("HOME") or "").strip():
        box_dir = Path(os.environ["HOME"].strip())
    elif cli_dir:
        home_dir = Path(cli_dir).parent
        if home_dir.name == "home":
            box_dir = home_dir.parent / "box" / "tools" / "keepers"
        else:
            box_dir = home_dir / "box" / "tools" / "keepers"
    else:
        box_dir = Path("state") / "box" / "tools" / "keepers"

    return box_dir, work_file


def _timeout() -> float:
    raw = (os.environ.get("KEEPERS_PULSE_TIMEOUT") or "").strip()
    if not raw:
        return PULSE_TIMEOUT_SECS
    try:
        val = float(raw)
    except ValueError:
        raise PulseFailed(f"invalid KEEPERS_PULSE_TIMEOUT: {raw!r}") from None
    if not math.isfinite(val) or val <= 0 or val > MAX_TIMEOUT_SECS:
        raise PulseFailed(f"KEEPERS_PULSE_TIMEOUT out of range: {raw!r}")
    return val


def _read_pulse() -> dict[str, Any]:
    cli = (os.environ.get("TEENY_CLI") or "").strip() or "bin/teeny"
    timeout = _timeout()
    try:
        proc = subprocess.run([cli, "pulse"], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise PulseFailed(f"pulse timed out after {timeout:g}s") from None
    except (OSError, ValueError) as exc:
        raise PulseFailed(f"could not run {cli}: {exc}") from None
    if proc.returncode != 0:
        snippet = (proc.stdout + proc.stderr).decode("utf-8", errors="replace").strip()[:200]
        raise PulseFailed(f"pulse exited {proc.returncode}: {snippet}")
    try:
        data = json.loads(proc.stdout.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise PulseFailed(f"pulse did not return valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise PulseFailed("pulse JSON root is not an object")
    if data.get("status") in ("refused", "error") or data.get("ok") is False:
        raise PulseFailed(f"pulse reported error: {json.dumps(data)[:200]}")
    return data


def _post_id(entry: dict[str, Any]) -> str | None:
    raw = entry.get("id")
    if raw is None:
        raw = entry.get("post_id")
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        return str(raw) if raw > 0 else None
    if isinstance(raw, str):
        cleaned = raw.strip()
        return cleaned if cleaned else None
    return None


def _landed_at(entry: dict[str, Any]) -> str | None:
    for key in ("landed_at", "created_at", "at"):
        val = entry.get(key)
        if val is None or isinstance(val, bool):
            continue
        if isinstance(val, str):
            cleaned = val.strip()
            if cleaned:
                return cleaned
        elif isinstance(val, (int, float)) and math.isfinite(val) and val > 0:
            try:
                return dt.datetime.fromtimestamp(float(val), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except (OverflowError, OSError, ValueError):
                continue
    return None


def _reach_val(entry: dict[str, Any], field: str) -> int | None:
    val = entry.get(field)
    if val is None:
        for sub in ("x_counted", "reach", "metrics"):
            nested = entry.get(sub)
            if isinstance(nested, dict) and field in nested:
                val = nested.get(field)
                break
    if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
        return val
    return None


def _collect_originals(pulse: dict[str, Any]) -> list[dict[str, Any]]:
    """All entries in pulse for surface `x` and kind `post` that carry a post id."""
    out: list[dict[str, Any]] = []

    def accept(items: Any, *, default_surface: str | None = None, default_kind: str | None = None) -> None:
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            surface = item.get("surface", default_surface)
            kind = item.get("kind", default_kind)
            if surface != "x" or kind != "post":
                continue
            if _post_id(item) is None:
                continue
            out.append(item)

    for top_key in ("posts", "landed", "entries", "items", "originals"):
        accept(pulse.get(top_key))
    accept(pulse.get("x_originals"), default_surface="x", default_kind="post")

    for x_sec in (pulse.get("x"), (pulse.get("outcomes") or {}).get("x") if isinstance(pulse.get("outcomes"), dict) else None):
        if isinstance(x_sec, list):
            accept(x_sec, default_surface="x")
        elif isinstance(x_sec, dict):
            for key in ("originals", "posts", "landed", "items"):
                sub = x_sec.get(key)
                def_kind = "post" if key == "originals" else None
                if isinstance(sub, list):
                    accept(sub, default_surface="x", default_kind=def_kind if key == "originals" else None)
                    if key == "posts":
                        # In x.posts lists where kind may be omitted on originals (replies live under x.replies):
                        for item in sub:
                            if isinstance(item, dict) and "kind" not in item and item.get("surface", "x") == "x" and _post_id(item):
                                out.append(item)
                elif isinstance(sub, dict):
                    for list_key in ("originals", "posts", "landed", "items", "best", "drew_nobody_examples"):
                        arr = sub.get(list_key)
                        if isinstance(arr, list):
                            for item in arr:
                                if not isinstance(item, dict):
                                    continue
                                if item.get("surface", "x") != "x":
                                    continue
                                kind = item.get("kind", "post")
                                if kind != "post":
                                    continue
                                if _post_id(item) is None:
                                    continue
                                out.append(item)
    return out


def _ids_in_keepers(work_file: Path) -> set[str]:
    try:
        if work_file.is_symlink():
            raise WriteFailed(f"output file is a symlink: {work_file}")
        raw = work_file.read_bytes()
    except FileNotFoundError:
        return set()
    except OSError as exc:
        raise WriteFailed(f"cannot read {work_file}: {exc}") from None
    ids: set[str] = set()
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):
            continue
        if isinstance(row, dict):
            pid = _post_id(row)
            if pid is not None:
                ids.add(pid)
    return ids


def _load_seen(seen_file: Path, fallback_ids: set[str]) -> tuple[set[str], bool]:
    """Returns (seen_set, needs_persist)."""
    if seen_file.is_symlink():
        raise WriteFailed(f"seen file is a symlink: {seen_file}")
    try:
        raw = seen_file.read_bytes()
    except FileNotFoundError:
        return set(fallback_ids), True
    except OSError as exc:
        raise WriteFailed(f"cannot read {seen_file}: {exc}") from None
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        print(f"keepers: warning: seen.json is corrupt ({exc}); rebuilding from embryo-keepers.jsonl", file=sys.stderr)
        return set(fallback_ids), True
    items: Any = parsed.get("ids") if isinstance(parsed, dict) else parsed
    if not isinstance(items, list) or not all(isinstance(x, str) and x.strip() for x in items):
        print("keepers: warning: seen.json has invalid structure; rebuilding from embryo-keepers.jsonl", file=sys.stderr)
        return set(fallback_ids), True
    loaded = {x.strip() for x in items}
    combined = loaded | fallback_ids
    return combined, combined != loaded


def _write_seen_atomic(seen_file: Path, seen: set[str]) -> None:
    try:
        if not seen_file.parent.is_dir():
            seen_file.parent.mkdir(parents=True, exist_ok=True)
        if seen_file.exists() and seen_file.is_symlink():
            raise WriteFailed(f"seen file is a symlink: {seen_file}")
        fd, tmp = tempfile.mkstemp(dir=seen_file.parent, prefix=".seen.")
    except OSError as exc:
        raise WriteFailed(f"cannot create temp seen.json: {exc}") from None
    try:
        payload = (json.dumps(sorted(seen), ensure_ascii=False) + "\n").encode("utf-8")
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, seen_file)
    except BaseException as exc:
        Path(tmp).unlink(missing_ok=True)
        if isinstance(exc, OSError):
            raise WriteFailed(f"cannot write {seen_file}: {exc}") from None
        raise


def _append_keepers(work_file: Path, records: list[dict[str, Any]]) -> None:
    if not records:
        return
    try:
        if not work_file.parent.is_dir():
            work_file.parent.mkdir(parents=True, exist_ok=True)
        if work_file.is_symlink():
            raise WriteFailed(f"output file is a symlink: {work_file}")
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(work_file, flags, 0o644)
        with os.fdopen(fd, "wb") as fh:
            blob = "".join(json.dumps(rec, ensure_ascii=False) + "\n" for rec in records).encode("utf-8")
            fh.write(blob)
            fh.flush()
            os.fsync(fh.fileno())
    except OSError as exc:
        raise WriteFailed(f"cannot write {work_file}: {exc}") from None


def _peek_seen_count(seen_file: Path, work_file: Path) -> int:
    try:
        parsed = json.loads(seen_file.read_text(encoding="utf-8"))
        items = parsed.get("ids") if isinstance(parsed, dict) else parsed
        if isinstance(items, list):
            return len({x.strip() for x in items if isinstance(x, str) and x.strip()})
    except (OSError, ValueError, RecursionError):
        pass
    try:
        return len(_ids_in_keepers(work_file))
    except WriteFailed:
        return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if args:
        print("usage: keepers (takes no arguments)", file=sys.stderr)
        return 1

    box_dir, work_file = _paths()
    seen_file = box_dir / "seen.json"
    lock_file = box_dir / "lock"

    try:
        if not box_dir.is_dir():
            box_dir.mkdir(parents=True, exist_ok=True)
        if lock_file.is_symlink():
            raise WriteFailed(f"lock file is a symlink: {lock_file}")
        lock_fd = os.open(lock_file, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o644)
    except WriteFailed as exc:
        print(f"keepers: {exc}", file=sys.stderr)
        return 3
    except OSError as exc:
        print(f"keepers: cannot open lock {lock_file}: {exc}", file=sys.stderr)
        return 3

    with os.fdopen(lock_fd, "r+") as lock_fh:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            summary = {
                "generated": _now_iso(),
                "seen_before": _peek_seen_count(seen_file, work_file),
                "added": 0,
                "missing_text": 0,
            }
            print(json.dumps(summary, separators=(",", ":")))
            return 0

        try:
            pulse = _read_pulse()
        except PulseFailed as exc:
            print(f"keepers: {exc}", file=sys.stderr)
            return 1

        try:
            existing_ids = _ids_in_keepers(work_file)
            seen, needs_persist = _load_seen(seen_file, existing_ids)
            seen_before = len(seen)

            candidates = _collect_originals(pulse)
            to_append: list[dict[str, Any]] = []
            new_ids: list[str] = []
            visited_run: set[str] = set()
            missing_text = 0

            for entry in candidates:
                pid = _post_id(entry)
                if pid is None or pid in visited_run:
                    continue
                visited_run.add(pid)
                if pid in seen:
                    continue
                text = entry.get("text")
                if not isinstance(text, str) or not text.strip():
                    missing_text += 1
                    continue
                record: dict[str, Any] = {
                    "id": pid,
                    "landed_at": _landed_at(entry),
                    "text": text,
                }
                for field in REACH_FIELDS:
                    record[field] = _reach_val(entry, field)
                to_append.append(record)
                new_ids.append(pid)

            _append_keepers(work_file, to_append)
            if new_ids:
                seen.update(new_ids)
                needs_persist = True
            if needs_persist:
                _write_seen_atomic(seen_file, seen)
        except WriteFailed as exc:
            print(f"keepers: {exc}", file=sys.stderr)
            return 3

        summary = {
            "generated": _now_iso(),
            "seen_before": seen_before,
            "added": len(to_append),
            "missing_text": missing_text,
        }
        print(json.dumps(summary, separators=(",", ":")))
        return 0


if __name__ == "__main__":
    sys.exit(main())
