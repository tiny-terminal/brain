"""Validator and wake-floor helpers for notes/blocked.json (brain/skills/blocked/SKILL.md)."""
from __future__ import annotations

import argparse
from collections.abc import Sequence
import datetime as dt
import json
from pathlib import Path
import re
import sys
from typing import Any

SEED_LEDGER: tuple[dict[str, str], ...] = (
    {
        "what": "upstream contribution check",
        "why": "cached, cannot change before expiry",
        "until": "2026-11-30T05:02:00Z",
    },
)

DEFAULT_BLOCK_HOURS = 6
_REQUIRED_KEYS = frozenset({"what", "why", "until"})
_ALLOWED_KEYS = frozenset({"what", "why", "until", "watch"})
_WATCH_KEYS = frozenset({"path", "sha256"})
_SHA256_HEX_RE = re.compile(r"[0-9a-fA-F]{64}")
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")
_ISO_UTC_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?(Z|[+-]\d{2}:\d{2})$"
)


def _has_unsafe_char(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if (
            code <= 0x1F
            or 0x7F <= code <= 0x9F
            or 0x200B <= code <= 0x200F
            or 0x202A <= code <= 0x202E
            or 0x2060 <= code <= 0x2069
            or code == 0xFEFF
            or 0xD800 <= code <= 0xDFFF
        ):
            return True
    return False


def parse_utc_iso(raw: Any) -> dt.datetime:
    """Parse a strict real-calendar ISO-8601 timestamp with explicit UTC or offset."""
    if not isinstance(raw, str) or not raw or raw != raw.strip() or _has_unsafe_char(raw):
        raise ValueError("timestamp must be a trimmed ISO-8601 string")
    match = _ISO_UTC_RE.fullmatch(raw)
    if match is None:
        raise ValueError(f"invalid ISO-8601 UTC timestamp: {raw!r}")
    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    hour, minute = int(match.group(4)), int(match.group(5))
    second = int(match.group(6) or "0")
    micro_raw = match.group(7)
    micro = int(micro_raw.ljust(6, "0")) if micro_raw else 0
    tz_raw = match.group(8)
    if tz_raw == "Z":
        tzinfo = dt.timezone.utc
    else:
        sign = 1 if tz_raw[0] == "+" else -1
        off_h, off_m = int(tz_raw[1:3]), int(tz_raw[4:6])
        if off_h > 23 or off_m > 59:
            raise ValueError(f"invalid timezone offset: {tz_raw!r}")
        tzinfo = dt.timezone(sign * dt.timedelta(hours=off_h, minutes=off_m))
    parsed = dt.datetime(year, month, day, hour, minute, second, micro, tzinfo=tzinfo)
    return parsed.astimezone(dt.timezone.utc)


def format_utc_iso(when: dt.datetime) -> str:
    if when.tzinfo is None:
        raise ValueError("datetime must be timezone-aware")
    utc_val = when.astimezone(dt.timezone.utc)
    return utc_val.strftime("%Y-%m-%dT%H:%M:%SZ")


def default_until(now_iso: str, *, hours: int = DEFAULT_BLOCK_HOURS) -> str:
    if isinstance(hours, bool) or not isinstance(hours, int) or hours <= 0:
        raise ValueError("hours must be a positive integer")
    base = parse_utc_iso(now_iso)
    return format_utc_iso(base + dt.timedelta(hours=hours))


def _normalize_key(what: str) -> str:
    return " ".join(what.strip().lower().split())


def _validate_watch(watch: Any, label: str) -> list[str]:
    if not isinstance(watch, dict):
        return [f"{label} must be an object"]
    if set(watch.keys()) != _WATCH_KEYS:
        return [f"{label} must have exact keys path, sha256"]
    reasons: list[str] = []
    raw_path = watch["path"]
    raw_sha = watch["sha256"]
    if not isinstance(raw_path, str) or not raw_path or raw_path != raw_path.strip() or _has_unsafe_char(raw_path):
        reasons.append(f"{label}.path must be a clean non-empty string")
    elif (
        "\\" in raw_path
        or raw_path.startswith("/")
        or raw_path.endswith("/")
        or _DRIVE_PREFIX_RE.match(raw_path)
    ):
        reasons.append(f"{label}.path must be a relative POSIX path")
    else:
        raw_parts = raw_path.split("/")
        parts = tuple(part for part in raw_parts if part and part != ".")
        if any(part == ".." for part in raw_parts) or not parts or parts == ("state", "home"):
            reasons.append(f"{label}.path must stay inside checkout or state/home/")
    if not isinstance(raw_sha, str) or not _SHA256_HEX_RE.fullmatch(raw_sha):
        reasons.append(f"{label}.sha256 must be 64 hex characters")
    return reasons


def _normalize_watch(watch: dict[str, Any]) -> dict[str, str]:
    return {"path": watch["path"], "sha256": watch["sha256"].lower()}


def validate_blocked_ledger(entries: Any) -> dict[str, Any]:
    """Validate the structure, strings, uniqueness, and timestamps of notes/blocked.json."""
    if not isinstance(entries, list):
        return {"ok": False, "reasons": ["ledger root must be a JSON list"], "count": 0}
    reasons: list[str] = []
    seen: set[str] = set()
    for idx, item in enumerate(entries):
        if not isinstance(item, dict):
            reasons.append(f"entry[{idx}] must be an object")
            continue
        keys = set(item.keys())
        if not _REQUIRED_KEYS.issubset(keys) or not keys.issubset(_ALLOWED_KEYS):
            reasons.append(f"entry[{idx}] must have keys what, why, until (and optional watch)")
            continue
        what, why, until = item["what"], item["why"], item["until"]
        if not isinstance(what, str) or not what.strip() or _has_unsafe_char(what):
            reasons.append(f"entry[{idx}].what must be a clean non-empty string")
        else:
            norm = _normalize_key(what)
            if norm in seen:
                reasons.append(f"duplicate blocked target: {what.strip()!r}")
            seen.add(norm)
        if not isinstance(why, str) or not why.strip() or _has_unsafe_char(why):
            reasons.append(f"entry[{idx}].why must be a clean non-empty string")
        try:
            parse_utc_iso(until)
        except ValueError as exc:
            reasons.append(f"entry[{idx}].until invalid: {exc}")
        if "watch" in item:
            reasons.extend(_validate_watch(item["watch"], f"entry[{idx}].watch"))
    return {"ok": len(reasons) == 0, "reasons": reasons, "count": len(entries)}


def prune_and_merge_blocked(
    raw_entries: list[dict[str, Any]] | None,
    *,
    now_iso: str,
    update: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Drop expired entries (starting from SEED_LEDGER if missing) and upsert only caller's entry."""
    now_dt = parse_utc_iso(now_iso)
    source = [dict(row) for row in SEED_LEDGER] if raw_entries is None else raw_entries
    verdict = validate_blocked_ledger(source)
    if not verdict["ok"]:
        raise ValueError("; ".join(verdict["reasons"]))

    kept: list[dict[str, Any]] = []
    for row in source:
        until_dt = parse_utc_iso(row["until"])
        if until_dt > now_dt:
            kept_row: dict[str, Any] = {
                "what": row["what"].strip(),
                "why": row["why"].strip(),
                "until": format_utc_iso(until_dt),
            }
            if "watch" in row:
                kept_row["watch"] = _normalize_watch(row["watch"])
            kept.append(kept_row)

    if update is not None:
        if not isinstance(update, dict):
            raise ValueError("update must be a dict")
        what = update.get("what")
        why = update.get("why")
        if not isinstance(what, str) or not what.strip() or _has_unsafe_char(what):
            raise ValueError("update.what must be a clean non-empty string")
        if not isinstance(why, str) or not why.strip() or _has_unsafe_char(why):
            raise ValueError("update.why must be a clean non-empty string")
        raw_until = update.get("until")
        until_iso = default_until(now_iso) if raw_until is None else format_utc_iso(parse_utc_iso(raw_until))
        if parse_utc_iso(until_iso) <= now_dt:
            raise ValueError("update.until must be strictly in the future")
        new_row: dict[str, Any] = {"what": what.strip(), "why": why.strip(), "until": until_iso}
        if "watch" in update:
            watch_errors = _validate_watch(update["watch"], "update.watch")
            if watch_errors:
                raise ValueError("; ".join(watch_errors))
            new_row["watch"] = _normalize_watch(update["watch"])
        target_key = _normalize_key(what)
        replaced = False
        for idx, existing in enumerate(kept):
            if _normalize_key(existing["what"]) == target_key:
                kept[idx] = new_row
                replaced = True
                break
        if not replaced:
            kept.append(new_row)
    return kept


def soonest_until(entries: Sequence[dict[str, Any]], *, now_iso: str) -> str | None:
    """Return the earliest active `until` strictly after `now_iso`, or None."""
    now_dt = parse_utc_iso(now_iso)
    active = [
        parse_utc_iso(row["until"])
        for row in entries
        if isinstance(row, dict) and "until" in row and parse_utc_iso(row["until"]) > now_dt
    ]
    if not active:
        return None
    return format_utc_iso(min(active))


def idle_wake_summary(entries: Sequence[dict[str, Any]], *, now_iso: str) -> str | None:
    soonest = soonest_until(entries, now_iso=now_iso)
    return f"nothing to do: {soonest}" if soonest is not None else None


def can_schedule_wake_at(
    wake_iso: str,
    entries: Sequence[dict[str, Any]],
    *,
    now_iso: str,
    has_new_stimulus: bool = False,
) -> bool:
    """Check Rules 4 and 5: never schedule before soonest active `until` unless a new stimulus landed."""
    wake_dt = parse_utc_iso(wake_iso)
    now_dt = parse_utc_iso(now_iso)
    if wake_dt <= now_dt:
        return False
    if has_new_stimulus:
        return True
    soonest = soonest_until(entries, now_iso=now_iso)
    if soonest is None:
        return True
    return wake_dt >= parse_utc_iso(soonest)


def _write_stdout(payload: str) -> bool:
    out = sys.stdout
    if out is None:
        return False
    try:
        if getattr(out, "closed", False):
            return False
        out.write(payload + "\n")
        out.flush()
    except (BrokenPipeError, OSError, ValueError):
        return False
    return True


def main(argv: Sequence[str] | None = None) -> int:
    if argv is not None and (
        isinstance(argv, (str, bytes, bytearray))
        or not isinstance(argv, Sequence)
        or not all(isinstance(a, str) for a in argv)
    ):
        return 2
    parser = argparse.ArgumentParser(prog="blocked-skill")
    parser.add_argument("--validate", required=True, help="path to blocked.json")
    parser.add_argument("--now", help="current UTC ISO timestamp")
    parser.add_argument("--wake-at", help="candidate wake UTC ISO timestamp")
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    try:
        data = json.loads(Path(args.validate).read_text(encoding="utf-8"))
        verdict = validate_blocked_ledger(data)
        if verdict["ok"] and args.now is not None:
            verdict["soonest_until"] = soonest_until(data, now_iso=args.now)
            if args.wake_at is not None:
                verdict["wake_allowed"] = can_schedule_wake_at(args.wake_at, data, now_iso=args.now)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        verdict = {"ok": False, "reasons": [str(exc)], "count": 0}
    if not _write_stdout(json.dumps(verdict, sort_keys=True)):
        return 1
    return 0 if verdict["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
