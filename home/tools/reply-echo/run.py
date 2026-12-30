#!/usr/bin/env python3
"""reply-echo: record whether each of my X replies got an answer back.

Reads my landed X replies from "$TEENY_CLI" pulse over the last --days days
(default 7), reads each unsettled reply's parent thread through "$TEENY_CLI"
call, updates state/box/tools/reply-echo/replies.jsonl atomically (dropping
records older than 14 days), and writes a feature rollup atomically to
state/home/work/reply-echo.json without ever storing strangers' text.

Exit codes:
  0: finished (or skipped when another reply-echo run holds the lock)
  2: pulse could not be read (or bad arguments); nothing written
  3: a state file could not be written
"""
from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import subprocess
import sys
import tempfile

DEFAULT_DAYS = 7
MAX_DAYS = 30
RETENTION_DAYS = 14
SETTLE_HOURS = 24
GIVE_UP_HOURS = 48
MAX_FAILED_READS = 3
PULSE_MAX_DAYS = 7
CALL_TIMEOUT_SECS = 60
OWN_HANDLES = frozenset({"teenydroid", "tinyterminal_"})
USAGE = "usage: run.py [--days N] (or days=N); N is 1 to 30"


class UsageError(Exception):
    pass


class PulseReadError(Exception):
    pass


def home_dir() -> str:
    cli = (os.environ.get("TEENY_CLI") or "").strip()
    cli_dir = os.path.dirname(cli)
    return os.path.normpath(os.path.join(cli_dir, "..")) if cli_dir else "."


def work_dir() -> str:
    cli = (os.environ.get("TEENY_CLI") or "").strip()
    cli_dir = os.path.dirname(cli)
    return os.path.normpath(os.path.join(cli_dir, "..", "work")) if cli_dir else "work"


def rollup_path() -> str:
    return os.path.join(work_dir(), "reply-echo.json")


def box_dir() -> str:
    override = (os.environ.get("REPLY_ECHO_BOX_DIR") or "").strip()
    if override:
        return override
    if os.environ.get("TEENY_BOX") == "reply-echo" and os.environ.get("HOME"):
        return os.environ["HOME"]
    cli = (os.environ.get("TEENY_CLI") or "").strip()
    if cli:
        return os.path.normpath(os.path.join(os.path.dirname(cli), "..", "..", "box", "tools", "reply-echo"))
    return os.path.join("state", "box", "tools", "reply-echo")


def records_path() -> str:
    return os.path.join(box_dir(), "replies.jsonl")


def fmt_iso(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value: object) -> dt.datetime | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return dt.datetime.fromtimestamp(float(value), dt.timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except (ValueError, OverflowError):
        return None


def parse_args(argv: list[str]) -> int:
    days = DEFAULT_DAYS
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
            raise UsageError(f"days must be a whole number, not {value!r}")
        days = int(value)
        if not 1 <= days <= MAX_DAYS:
            raise UsageError(f"days must be 1 to {MAX_DAYS}, not {days}")
    return days


def load_chant_list() -> list[str] | None:
    base = home_dir()
    candidates = (
        os.path.join(base, "chants.json"),
        os.path.join(base, "catchphrases.json"),
        os.path.join(base, "chants.txt"),
        os.path.join(base, "catchphrases.txt"),
        os.path.join(work_dir(), "chants.json"),
        os.path.join(work_dir(), "chants.txt"),
    )
    for path in candidates:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                raw = fh.read()
        except OSError:
            continue
        if path.endswith(".json"):
            try:
                parsed = json.loads(raw)
            except (ValueError, RecursionError):
                continue
            if isinstance(parsed, list):
                terms = [str(x).strip().lower() for x in parsed if isinstance(x, str) and x.strip()]
                return terms
        else:
            terms = [line.strip().lower() for line in raw.splitlines() if line.strip() and not line.lstrip().startswith("#")]
            return terms
    return None


def extract_features(my_text: str, posted_at: dt.datetime, chants: list[str] | None) -> dict:
    own_chant: bool | None
    if chants is None:
        own_chant = None
    else:
        lowered = my_text.lower()
        own_chant = any(term in lowered for term in chants)
    return {
        "len": len(my_text),
        "question": my_text.rstrip().endswith("?"),
        "hour_utc": posted_at.astimezone(dt.timezone.utc).hour,
        "own_chant": own_chant,
    }


def _invoke_cli(args: list[str]) -> dict | None:
    cli = (os.environ.get("TEENY_CLI") or "").strip() or "bin/teeny"
    try:
        proc = subprocess.run([cli, *args], capture_output=True, timeout=CALL_TIMEOUT_SECS)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return None
    if proc.returncode != 0 and not proc.stdout.strip():
        return None
    try:
        data = json.loads(proc.stdout.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    if proc.returncode != 0 and data.get("status") != "refused":
        return None
    return data


def read_pulse(days: int) -> dict:
    payload = _invoke_cli(["pulse", json.dumps({"days": days})])
    if payload is None:
        raise PulseReadError("pulse call failed or timed out")
    if (
        payload.get("status") == "refused"
        and days > PULSE_MAX_DAYS
        and "days" in str(payload.get("error") or payload.get("reason") or "")
    ):
        payload = _invoke_cli(["pulse", json.dumps({"days": PULSE_MAX_DAYS})])
        if payload is None:
            raise PulseReadError("pulse call failed or timed out")
    status = payload.get("status")
    if status is not None and status != "ok":
        raise PulseReadError(f"pulse returned status {status!r}")
    return payload


def _is_me(author: object) -> bool:
    if not isinstance(author, (str, int)) or isinstance(author, bool):
        return False
    own_id = (os.environ.get("REPLY_ECHO_OWN_AUTHOR") or "").strip().lower()
    norm = str(author).strip().lstrip("@").lower()
    if not norm:
        return False
    return norm in OWN_HANDLES or (bool(own_id) and norm == own_id)


def extract_pulse_replies(pulse_data: dict, *, now: dt.datetime, days: int) -> list[dict]:
    cutoff = now - dt.timedelta(days=days)
    raw_list: list[object] = []
    if isinstance(pulse_data.get("replies"), list):
        raw_list = pulse_data["replies"]
    elif isinstance(pulse_data.get("x_replies"), list):
        raw_list = pulse_data["x_replies"]
    else:
        outcomes = pulse_data.get("outcomes")
        if isinstance(outcomes, dict):
            x_sec = outcomes.get("x")
            if isinstance(x_sec, dict):
                rep_sec = x_sec.get("replies")
                if isinstance(rep_sec, list):
                    raw_list = rep_sec
                elif isinstance(rep_sec, dict):
                    for key in ("items", "rows", "list", "replies"):
                        if isinstance(rep_sec.get(key), list):
                            raw_list = rep_sec[key]
                            break

    out: list[dict] = []
    seen_ids: set[str] = set()
    for entry in raw_list:
        if not isinstance(entry, dict):
            continue
        if entry.get("source") == "reply-own-thread" or entry.get("own_thread") is True:
            continue
        parent_author = entry.get("parent_author") or entry.get("thread_author")
        if parent_author is not None and _is_me(parent_author):
            continue
        reply_id = entry.get("id") or entry.get("reply_id") or entry.get("post_id")
        if reply_id is None or isinstance(reply_id, bool) or not isinstance(reply_id, (str, int)):
            continue
        rid = str(reply_id).strip()
        if not rid or rid in seen_ids:
            continue
        posted_at = None
        for k in ("posted_at", "created_at", "at"):
            if k in entry and entry[k] is not None:
                posted_at = parse_time(entry[k])
                break
        if posted_at is None or posted_at < cutoff:
            continue
        seen_ids.add(rid)
        parent = None
        for pk in ("parent_id", "parent", "in_reply_to"):
            if pk in entry and entry[pk] is not None and not isinstance(entry[pk], bool):
                pval = str(entry[pk]).strip()
                if pval:
                    parent = pval
                    break
        my_text = entry.get("text") if isinstance(entry.get("text"), str) else ""
        out.append({
            "id": rid,
            "parent": parent,
            "posted_at": posted_at,
            "text": my_text,
            "parent_author": str(parent_author).strip() if isinstance(parent_author, (str, int)) and not isinstance(parent_author, bool) and str(parent_author).strip() else None,
        })
    return out


def _author_of_node(node: dict) -> str | None:
    for key in ("author_id", "user_id"):
        val = node.get(key)
        if isinstance(val, (str, int)) and not isinstance(val, bool) and str(val).strip():
            return str(val).strip()
    author = node.get("author")
    if isinstance(author, dict):
        for key in ("id", "name", "username", "handle"):
            val = author.get(key)
            if isinstance(val, (str, int)) and not isinstance(val, bool) and str(val).strip():
                return str(val).strip()
    elif isinstance(author, (str, int)) and not isinstance(author, bool) and str(author).strip():
        return str(author).strip()
    return None


def read_thread(parent_id: str) -> tuple[bool, str | None, list[dict]]:
    """Read parent thread via $TEENY_CLI call, following thread-walk's pattern.

    Returns (ok, parent_author, nodes_without_text). Never stores any text.
    """
    service = (os.environ.get("REPLY_ECHO_SERVICE") or "x").strip() or "x"
    nodes: list[dict] = []
    seen: set[str] = set()
    parent_author: str | None = None
    page = 1
    while page <= 20:
        resp = _invoke_cli([
            "call",
            json.dumps({
                "service": service,
                "method": "GET",
                "path": f"/posts/{parent_id}/comments",
                "query": {"sort": "new", "limit": 100, "page": page},
            }),
        ])
        if not isinstance(resp, dict) or resp.get("status") != "ok":
            return False, None, []
        result = resp.get("result")
        body = result.get("json") if isinstance(result, dict) else None
        if not isinstance(body, dict):
            return False, None, []

        if parent_author is None:
            if isinstance(body.get("parent"), dict):
                parent_author = _author_of_node(body["parent"])
            elif body.get("parent_author") is not None:
                parent_author = _author_of_node({"author": body.get("parent_author")})
            elif body.get("author") is not None or body.get("author_id") is not None:
                parent_author = _author_of_node(body)

        items = None
        for list_key in ("comments", "posts", "tweets", "replies", "items"):
            if isinstance(body.get(list_key), list):
                items = body[list_key]
                break
        if items is None:
            return False, None, []

        try:
            def flatten(entries: list[object], default_parent: str | None) -> bool:
                nonlocal parent_author
                for raw in entries:
                    if not isinstance(raw, dict):
                        return False
                    nid_raw = raw.get("id")
                    if not isinstance(nid_raw, (str, int)) or isinstance(nid_raw, bool) or not str(nid_raw).strip():
                        return False
                    nid = str(nid_raw).strip()
                    author = _author_of_node(raw)
                    par = None
                    for pk in ("parent_id", "in_reply_to", "parent"):
                        pval = raw.get(pk)
                        if isinstance(pval, (str, int)) and not isinstance(pval, bool) and str(pval).strip():
                            par = str(pval).strip()
                            break
                    if par is None:
                        par = default_parent
                    when = None
                    for tk in ("created_at", "posted_at", "at"):
                        if tk in raw and raw[tk] is not None:
                            when = parse_time(raw[tk])
                            break
                    if nid == parent_id and author is not None:
                        parent_author = author
                    if nid not in seen:
                        seen.add(nid)
                        nodes.append({"id": nid, "parent": par, "author": author, "when": when})
                    nested = raw.get("replies")
                    if nested is not None:
                        if not isinstance(nested, list) or not flatten(nested, nid):
                            return False
                return True

            if not flatten(items, parent_id):
                return False, None, []
        except RecursionError:
            return False, None, []

        if not body.get("has_more"):
            return True, parent_author, nodes
        page += 1
    return False, None, []


def load_existing_records(path: str, *, now: dt.datetime) -> dict[str, dict]:
    """Load non-expired valid records from replies.jsonl; skip corrupt lines."""
    cutoff = now - dt.timedelta(days=RETENTION_DAYS)
    kept: dict[str, dict] = {}
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.readlines()
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError):
        return {}

    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            continue
        try:
            row = json.loads(stripped)
        except (ValueError, RecursionError):
            continue
        if not isinstance(row, dict):
            continue
        rid = row.get("id")
        posted = parse_time(row.get("posted_at"))
        state = row.get("state")
        features = row.get("features")
        if (
            not isinstance(rid, str)
            or not rid
            or posted is None
            or state not in ("pending", "answered", "unanswered", "unknown")
            or not isinstance(features, dict)
        ):
            continue
        if posted < cutoff:
            continue
        # Scrub any unexpected keys so stranger text can never persist
        kept[rid] = {
            "id": rid,
            "parent": row.get("parent") if isinstance(row.get("parent"), str) else None,
            "posted_at": fmt_iso(posted),
            "state": state,
            "reads_failed": int(row.get("reads_failed") or 0) if isinstance(row.get("reads_failed"), int) and not isinstance(row.get("reads_failed"), bool) else 0,
            "features": {
                "len": int(features.get("len", 0)),
                "question": bool(features.get("question", False)),
                "hour_utc": int(features.get("hour_utc", posted.hour)),
                "own_chant": features.get("own_chant") if isinstance(features.get("own_chant"), bool) else None,
            },
        }
    return kept


def atomic_write_text(path: str, content: str) -> None:
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".reply-echo-", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _feature_key(value: object) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    return str(value)


def build_rollup(records: dict[str, dict], *, now: dt.datetime, days: int) -> dict:
    cutoff = now - dt.timedelta(days=days)
    in_window = [
        rec for rec in records.values()
        if (posted := parse_time(rec["posted_at"])) is not None and posted >= cutoff
    ]
    settled = 0
    answered = 0
    pending = 0
    unknown = 0
    by_feature: dict[str, dict[str, dict[str, int]]] = {
        "len": {},
        "question": {},
        "hour_utc": {},
        "own_chant": {},
    }

    for rec in in_window:
        st = rec["state"]
        if st in ("answered", "unanswered"):
            settled += 1
            is_ans = st == "answered"
            if is_ans:
                answered += 1
            feats = rec.get("features") or {}
            for fname in ("len", "question", "hour_utc", "own_chant"):
                fkey = _feature_key(feats.get(fname))
                bucket = by_feature[fname].setdefault(fkey, {"settled": 0, "answered": 0})
                bucket["settled"] += 1
                if is_ans:
                    bucket["answered"] += 1
        elif st == "pending":
            pending += 1
        elif st == "unknown":
            unknown += 1

    return {
        "checked_at": fmt_iso(now),
        "replies": len(in_window),
        "settled": settled,
        "answered": answered,
        "pending": pending,
        "unknown": unknown,
        "by_feature": by_feature,
    }


def main(argv: list[str] | None = None, *, now: dt.datetime | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    try:
        days = parse_args(argv)
    except UsageError as exc:
        print(f"reply-echo: {exc}\n{USAGE}", file=sys.stderr)
        return 2

    state_folder = box_dir()
    try:
        os.makedirs(state_folder, exist_ok=True)
        lock_fh = open(os.path.join(state_folder, "lock"), "a+", encoding="utf-8")
    except OSError as exc:
        print(f"reply-echo: could not open lock in {state_folder}: {exc}", file=sys.stderr)
        return 3

    with lock_fh:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0

        try:
            pulse_data = read_pulse(days)
        except PulseReadError as exc:
            print(f"reply-echo: {exc}", file=sys.stderr)
            return 2

        chants = load_chant_list()
        records = load_existing_records(records_path(), now=now)
        pulse_replies = extract_pulse_replies(pulse_data, now=now, days=days)
        pulse_by_id = {item["id"]: item for item in pulse_replies}

        for item in pulse_replies:
            rid = item["id"]
            if rid not in records:
                records[rid] = {
                    "id": rid,
                    "parent": item["parent"],
                    "posted_at": fmt_iso(item["posted_at"]),
                    "state": "unknown" if item["parent"] is None else "pending",
                    "reads_failed": 0,
                    "features": extract_features(item["text"], item["posted_at"], chants),
                }

        for rid, rec in list(records.items()):
            if rec["state"] != "pending":
                continue
            parent_id = rec.get("parent")
            if not parent_id:
                rec["state"] = "unknown"
                continue
            posted_at = parse_time(rec["posted_at"])
            if posted_at is None:
                rec["state"] = "unknown"
                continue
            age_hours = (now - posted_at).total_seconds() / 3600.0
            ok, thread_parent_author, nodes = read_thread(parent_id)
            if not ok:
                rec["reads_failed"] = int(rec.get("reads_failed") or 0) + 1
                if rec["reads_failed"] >= MAX_FAILED_READS and age_hours > GIVE_UP_HOURS:
                    rec["state"] = "unknown"
                continue

            hint_author = pulse_by_id.get(rid, {}).get("parent_author")
            parent_author = thread_parent_author or hint_author
            if parent_author is not None and _is_me(parent_author):
                del records[rid]
                continue

            if age_hours > SETTLE_HOURS:
                deadline = posted_at + dt.timedelta(hours=SETTLE_HOURS)
                got_answer = any(
                    node.get("parent") == rid
                    and parent_author is not None
                    and node.get("author") == parent_author
                    and node.get("when") is not None
                    and posted_at <= node["when"] <= deadline
                    for node in nodes
                )
                rec["state"] = "answered" if got_answer else "unanswered"

        ordered = sorted(records.values(), key=lambda r: (r["posted_at"], r["id"]))
        jsonl_text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in ordered)
        rollup = build_rollup(records, now=now, days=days)

        try:
            atomic_write_text(records_path(), jsonl_text)
            atomic_write_text(rollup_path(), json.dumps(rollup) + "\n")
        except OSError as exc:
            print(f"reply-echo: state write failed: {exc}", file=sys.stderr)
            return 3

        print(json.dumps(rollup))
        return 0


if __name__ == "__main__":
    sys.exit(main())
