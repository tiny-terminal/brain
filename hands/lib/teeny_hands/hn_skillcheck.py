"""Verb-kind classifier, operator watch-remove fence, and CLI validator for hands/hn."""

from __future__ import annotations

import re
import shlex
from typing import Any

HN_FEEDS = ("top", "new", "best", "ask", "show")
SEARCH_TAGS = ("story", "comment")
SEARCH_MAX_DAYS = 30
SEARCH_MAX_QUERY_CHARS = 500
SEARCH_MAX_RESULTS = 50
FEED_MAX_RESULTS = 30
THREAD_MAX_DEPTH = 10
THREAD_MAX_COMMENTS = 100
INBOX_MAX_DAYS = 30
INBOX_MAX_RESULTS = 50
WATCH_DAYS = 14
MAX_WATCHES = 10
MAX_ITEM_ID = 10**10 - 1

VERB_KINDS: dict[str, str] = {
    "top": "R",
    "new": "R",
    "best": "R",
    "ask": "R",
    "show": "R",
    "item": "R",
    "thread": "R",
    "user": "R",
    "search": "R",
    "inbox": "R",
    "watch": "A",
}

WATCH_ACTION_KINDS: dict[str, str] = {
    "add": "A",
    "list": "R",
    "remove": "O",
}

_HN_USER_RE = re.compile(r"\A[A-Za-z0-9_-]{2,15}\Z")
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(
    r"^--(?:api[-_]?key|secret|token|password|private[-_]?key)(?:=|$)",
    re.IGNORECASE,
)


def _strip_shell_continuations(command: str) -> str:
    """Remove unquoted and double-quoted backslash-newline continuations, preserving single quotes."""
    out: list[str] = []
    quote: str | None = None
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if quote == "'":
            out.append(ch)
            if ch == "'":
                quote = None
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            if command[i + 1] == "\n":
                i += 2
                continue
            out.append(command[i : i + 2])
            i += 2
            continue
        if quote is None and ch in ("'", '"'):
            quote = ch
        elif quote == '"' and ch == '"':
            quote = None
        out.append(ch)
        i += 1
    return "".join(out)


def _scan_single_shell_command(command: str) -> str | None:
    """Reject unquoted separators, shell comments, active substitutions, subshells, and redirections."""
    quote: str | None = None
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if quote == "'":
            if ch == "'":
                quote = None
            i += 1
            continue
        if quote == '"':
            if ch == "\\":
                if i + 1 >= n:
                    return "malformed_shell_quoting"
                i += 2
                continue
            if ch == "`" or (ch == "$" and i + 1 < n and command[i + 1] == "("):
                return "unsupported_shell_syntax"
            if ch == '"':
                quote = None
            i += 1
            continue
        if ch == "\\":
            if i + 1 >= n:
                return "malformed_shell_quoting"
            i += 2
            continue
        if ch in ("'", '"'):
            quote = ch
            i += 1
            continue
        if ch == "#" and (i == 0 or command[i - 1].isspace()):
            return "unsupported_shell_syntax"
        if ch in (";", "|", "&", "\n"):
            return "chained_command_forbidden"
        if ch in ("`", "(", ")", "<", ">", "{", "}") or (ch == "$" and i + 1 < n and command[i + 1] == "("):
            return "unsupported_shell_syntax"
        i += 1
    if quote is not None:
        return "malformed_shell_quoting"
    return None


def _parse_bounded_int(raw: str, low: int, high: int) -> int | None:
    if not isinstance(raw, str):
        return None
    trimmed = raw.strip()
    if not trimmed or len(trimmed) > 16 or not trimmed.isascii():
        return None
    try:
        val = int(trimmed, 10)
    except ValueError:
        return None
    return val if low <= val <= high else None


def parse_hn_item_id(value: Any) -> int | None:
    """Validate a Hacker News item ID matching `hn.client.item_id()` (`1 <= id < 10**10`)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 1 <= value <= MAX_ITEM_ID else None
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    if not trimmed or len(trimmed) > 16 or not trimmed.isascii():
        return None
    try:
        number = int(trimmed, 10)
    except ValueError:
        return None
    return number if 1 <= number <= MAX_ITEM_ID else None


def normalize_hn_username(value: Any) -> str | None:
    """Validate and trim an HN username matching `hn.client.user_name()` (`2..15` `[A-Za-z0-9_-]`)."""
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    if not _HN_USER_RE.fullmatch(trimmed):
        return None
    return trimmed


def classify_hn_verb(verb: str, action: str | None = None) -> str:
    """Return the documented verb kind (`R`, `A`, `O`) for a `hands/hn` verb (and optional `watch` action)."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    if verb not in VERB_KINDS:
        raise ValueError(f"unknown hands/hn verb: {verb!r}")
    if verb == "watch":
        if action is None:
            return VERB_KINDS["watch"]
        if action not in WATCH_ACTION_KINDS:
            raise ValueError(f"unknown hands/hn watch action: {action!r}")
        return WATCH_ACTION_KINDS[action]
    if action is not None:
        raise ValueError(f"hands/hn verb {verb!r} takes no sub-action")
    return VERB_KINDS[verb]


def validate_hn_command(command: str, *, caller: str = "mind") -> dict[str, Any]:
    """Validate a shell invocation of `hands/hn` against CLI bounds and the operator `watch remove` fence."""
    if caller not in ("mind", "job", "operator"):
        raise ValueError(f"unknown caller: {caller!r}")
    if not isinstance(command, str) or not command.strip():
        return {"ok": False, "reason": "empty_command"}
    normalized = _strip_shell_continuations(command).strip()
    if not normalized:
        return {"ok": False, "reason": "empty_command"}
    syntax_err = _scan_single_shell_command(normalized)
    if syntax_err is not None:
        return {"ok": False, "reason": syntax_err}
    try:
        tokens = shlex.split(normalized, posix=True)
    except ValueError:
        return {"ok": False, "reason": "malformed_shell_quoting"}
    if not tokens:
        return {"ok": False, "reason": "empty_command"}
    if _ENV_ASSIGN_RE.match(tokens[0]):
        return {"ok": False, "reason": "env_override_forbidden"}
    if tokens[0] != "hands/hn":
        return {"ok": False, "reason": "must_run_from_repo_root"}
    for arg in tokens[1:]:
        if _SECRET_FLAG_RE.match(arg):
            return {"ok": False, "reason": "secret_argument_forbidden"}
    if len(tokens) < 2 or not tokens[1].strip():
        return {"ok": False, "reason": "missing_verb"}
    verb = tokens[1]
    args = tokens[2:]
    if verb in ("--help", "-h"):
        if args:
            return {"ok": False, "reason": "unexpected_argument"}
        return {"ok": True, "verb": verb, "args": args, "kind": "R", "takes_body": False}
    if verb not in VERB_KINDS:
        return {"ok": False, "reason": "unknown_verb"}

    saw_help = False
    if verb in HN_FEEDS:
        max_val = 10
        i = 0
        while i < len(args):
            tok = args[i]
            if tok in ("--help", "-h"):
                saw_help = True
                i += 1
                continue
            if tok == "--max" or tok.startswith("--max="):
                raw_m = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) else "")
                parsed_m = _parse_bounded_int(raw_m, 1, FEED_MAX_RESULTS)
                if parsed_m is None:
                    return {"ok": False, "reason": "invalid_max"}
                max_val = parsed_m
                i += 1 if "=" in tok else 2
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        return {"ok": True, "verb": verb, "args": args, "kind": "R", "max": max_val, "takes_body": False}

    if verb == "item":
        item_val: int | None = None
        for tok in args:
            if tok in ("--help", "-h"):
                saw_help = True
                continue
            if not tok.startswith("-") and item_val is None:
                parsed_id = parse_hn_item_id(tok)
                if parsed_id is None:
                    return {"ok": False, "reason": "invalid_item_id"}
                item_val = parsed_id
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        if saw_help:
            return {"ok": True, "verb": verb, "args": args, "kind": "R", "takes_body": False}
        if item_val is None:
            return {"ok": False, "reason": "missing_item_id"}
        return {"ok": True, "verb": verb, "args": args, "kind": "R", "id": item_val, "takes_body": False}

    if verb == "thread":
        item_val = None
        depth_val = 3
        max_val = 30
        i = 0
        while i < len(args):
            tok = args[i]
            if tok in ("--help", "-h"):
                saw_help = True
                i += 1
                continue
            if tok == "--depth" or tok.startswith("--depth="):
                raw_d = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) else "")
                parsed_d = _parse_bounded_int(raw_d, 1, THREAD_MAX_DEPTH)
                if parsed_d is None:
                    return {"ok": False, "reason": "invalid_depth"}
                depth_val = parsed_d
                i += 1 if "=" in tok else 2
                continue
            if tok == "--max" or tok.startswith("--max="):
                raw_m = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) else "")
                parsed_m = _parse_bounded_int(raw_m, 1, THREAD_MAX_COMMENTS)
                if parsed_m is None:
                    return {"ok": False, "reason": "invalid_max"}
                max_val = parsed_m
                i += 1 if "=" in tok else 2
                continue
            if not tok.startswith("-") and item_val is None:
                parsed_id = parse_hn_item_id(tok)
                if parsed_id is None:
                    return {"ok": False, "reason": "invalid_item_id"}
                item_val = parsed_id
                i += 1
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        if saw_help:
            return {"ok": True, "verb": verb, "args": args, "kind": "R", "takes_body": False}
        if item_val is None:
            return {"ok": False, "reason": "missing_item_id"}
        return {
            "ok": True,
            "verb": verb,
            "args": args,
            "kind": "R",
            "id": item_val,
            "depth": depth_val,
            "max": max_val,
            "takes_body": False,
        }

    if verb == "user":
        user_val: str | None = None
        for tok in args:
            if tok in ("--help", "-h"):
                saw_help = True
                continue
            if not tok.startswith("-") and user_val is None:
                norm_u = normalize_hn_username(tok)
                if norm_u is None:
                    return {"ok": False, "reason": "invalid_username"}
                user_val = norm_u
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        if saw_help:
            return {"ok": True, "verb": verb, "args": args, "kind": "R", "takes_body": False}
        if user_val is None:
            return {"ok": False, "reason": "missing_username"}
        return {"ok": True, "verb": verb, "args": args, "kind": "R", "name": user_val, "takes_body": False}

    if verb == "search":
        query_val: str | None = None
        tags_val: str | None = None
        max_val = 10
        days_val: int | None = None
        i = 0
        while i < len(args):
            tok = args[i]
            if tok in ("--help", "-h"):
                saw_help = True
                i += 1
                continue
            if tok == "--tags" or tok.startswith("--tags="):
                raw_tags = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) else "")
                if raw_tags not in SEARCH_TAGS:
                    return {"ok": False, "reason": "invalid_tags"}
                tags_val = raw_tags
                i += 1 if "=" in tok else 2
                continue
            if tok == "--max" or tok.startswith("--max="):
                raw_m = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) else "")
                parsed_m = _parse_bounded_int(raw_m, 1, SEARCH_MAX_RESULTS)
                if parsed_m is None:
                    return {"ok": False, "reason": "invalid_max"}
                max_val = parsed_m
                i += 1 if "=" in tok else 2
                continue
            if tok == "--days" or tok.startswith("--days="):
                raw_d = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) else "")
                parsed_d = _parse_bounded_int(raw_d, 1, SEARCH_MAX_DAYS)
                if parsed_d is None:
                    return {"ok": False, "reason": "invalid_days"}
                days_val = parsed_d
                i += 1 if "=" in tok else 2
                continue
            if not tok.startswith("-") and query_val is None:
                if not tok.strip() or len(tok) > SEARCH_MAX_QUERY_CHARS:
                    return {"ok": False, "reason": "invalid_query"}
                query_val = tok
                i += 1
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        if saw_help:
            return {"ok": True, "verb": verb, "args": args, "kind": "R", "takes_body": False}
        if query_val is None:
            return {"ok": False, "reason": "missing_query"}
        return {
            "ok": True,
            "verb": verb,
            "args": args,
            "kind": "R",
            "query": query_val,
            "tags": tags_val,
            "max": max_val,
            "days": days_val,
            "takes_body": False,
        }

    if verb == "inbox":
        days_val = 7
        max_val = 10
        i = 0
        while i < len(args):
            tok = args[i]
            if tok in ("--help", "-h"):
                saw_help = True
                i += 1
                continue
            if tok == "--days" or tok.startswith("--days="):
                raw_d = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) else "")
                parsed_d = _parse_bounded_int(raw_d, 1, INBOX_MAX_DAYS)
                if parsed_d is None:
                    return {"ok": False, "reason": "invalid_days"}
                days_val = parsed_d
                i += 1 if "=" in tok else 2
                continue
            if tok == "--max" or tok.startswith("--max="):
                raw_m = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) else "")
                parsed_m = _parse_bounded_int(raw_m, 1, INBOX_MAX_RESULTS)
                if parsed_m is None:
                    return {"ok": False, "reason": "invalid_max"}
                max_val = parsed_m
                i += 1 if "=" in tok else 2
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        return {
            "ok": True,
            "verb": verb,
            "args": args,
            "kind": "R",
            "days": days_val,
            "max": max_val,
            "takes_body": False,
        }

    # `watch add|list|remove [ID] [--note T]`
    action_val: str | None = None
    id_val: int | None = None
    note_val: str | None = None
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in ("--help", "-h"):
            saw_help = True
            i += 1
            continue
        if tok == "--note" or tok.startswith("--note="):
            if "=" in tok:
                note_val = tok.split("=", 1)[1]
                step = 1
            else:
                if i + 1 >= len(args):
                    return {"ok": False, "reason": "invalid_note"}
                note_val = args[i + 1]
                step = 2
            i += step
            continue
        if not tok.startswith("-") and action_val is None:
            if tok not in WATCH_ACTION_KINDS:
                return {"ok": False, "reason": "invalid_watch_action"}
            action_val = tok
            i += 1
            continue
        if not tok.startswith("-") and id_val is None:
            parsed_id = parse_hn_item_id(tok)
            if parsed_id is None:
                return {"ok": False, "reason": "invalid_item_id"}
            id_val = parsed_id
            i += 1
            continue
        return {"ok": False, "reason": "unexpected_argument"}

    if saw_help:
        return {"ok": True, "verb": verb, "args": args, "kind": "R", "takes_body": False}
    if action_val is None:
        return {"ok": False, "reason": "missing_watch_action"}
    w_kind = WATCH_ACTION_KINDS[action_val]
    if w_kind == "O" and caller != "operator":
        return {"ok": False, "reason": "operator_only_verb"}
    if action_val == "list":
        if id_val is not None or note_val is not None:
            return {"ok": False, "reason": "unexpected_argument"}
        return {"ok": True, "verb": verb, "action": action_val, "args": args, "kind": "R", "takes_body": False}
    if id_val is None:
        return {"ok": False, "reason": "missing_item_id"}
    if action_val == "remove" and note_val is not None:
        return {"ok": False, "reason": "unexpected_argument"}
    return {
        "ok": True,
        "verb": verb,
        "action": action_val,
        "id": id_val,
        "note": note_val,
        "args": args,
        "kind": w_kind,
        "takes_body": False,
    }


def interpret_hn_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret `hands/hn` exit codes (0 success, 2 refusal, other error)."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise TypeError("exit_code must be an integer")
    body = stdout_obj if isinstance(stdout_obj, dict) else {}
    if exit_code == 0:
        return {"outcome": "ok", "retry_unchanged": False, "rule": None, "reason": None}
    if exit_code == 2:
        msg = body.get("refused") if isinstance(body.get("refused"), str) else body.get("reason")
        return {
            "outcome": "refused",
            "retry_unchanged": False,
            "rule": body.get("rule") if isinstance(body.get("rule"), str) else None,
            "reason": msg if isinstance(msg, str) else None,
        }
    return {
        "outcome": "error",
        "retry_unchanged": False,
        "rule": None,
        "reason": body.get("error") if isinstance(body.get("error"), str) else None,
    }
