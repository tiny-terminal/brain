"""Verb-kind classifier, operator-verb fence, and promise payload validators for hands/people."""

from __future__ import annotations

import math
import re
import shlex
import time
from typing import Any

PEOPLE_SURFACES = ("x", "moltbook", "reddit", "mail", "telegram", "gh")
PROMISE_STATUSES = ("open", "kept", "dropped")
REGULAR_DAYS = 2
LAST_MESSAGES = 3
MESSAGE_CHARS = 200
REQUEST_CHARS = 200
WHAT_CHARS = 300
MAX_WHO_CHARS = 200
MAX_IN_PROMPT = 8
MAX_PROMISE_DAYS = 90

VERB_KINDS: dict[str, str] = {
    "list": "R",
    "get": "R",
    "promise": "A",
    "kept": "A",
    "drop": "A",
    "forget": "O",
}

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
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


def normalize_person_key(who: Any) -> str | None:
    """Normalize a handle or sender address matching `people.records._who()` and `key()`."""
    if not isinstance(who, str) or len(who) > MAX_WHO_CHARS:
        return None
    found = _EMAIL_RE.search(who)
    normalized = found.group(0).lower() if found else who.strip().lstrip("@").strip().lower()
    return normalized if normalized else None


def classify_people_verb(verb: str) -> str:
    """Return the documented verb kind (`R`, `A`, `O`) for a `hands/people` verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    if verb not in VERB_KINDS:
        raise ValueError(f"unknown hands/people verb: {verb!r}")
    return VERB_KINDS[verb]


def validate_people_command(command: str, *, caller: str = "mind") -> dict[str, Any]:
    """Validate a shell invocation of `hands/people` against operator-verb fences and CLI flags."""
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
    if tokens[0] != "hands/people":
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
    kind = VERB_KINDS[verb]
    if kind == "O" and caller != "operator":
        return {"ok": False, "reason": "operator_only_verb"}

    saw_help = False
    if verb == "list":
        saw_all = False
        for tok in args:
            if tok in ("--help", "-h"):
                saw_help = True
                continue
            if tok == "--all":
                saw_all = True
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        return {
            "ok": True,
            "verb": verb,
            "args": args,
            "kind": "R",
            "regulars_only": not saw_all,
            "takes_body": False,
        }

    if verb in ("promise", "kept", "drop"):
        for tok in args:
            if tok in ("--help", "-h"):
                saw_help = True
                continue
            return {"ok": False, "reason": "body_must_use_stdin"}
        return {
            "ok": True,
            "verb": verb,
            "args": args,
            "kind": "R" if saw_help else kind,
            "takes_body": not saw_help,
        }

    # `get SURFACE WHO` or `forget SURFACE WHO`
    positionals: list[str] = []
    for tok in args:
        if tok in ("--help", "-h"):
            saw_help = True
            continue
        if tok.startswith("-"):
            return {"ok": False, "reason": "unexpected_argument"}
        positionals.append(tok)
    if saw_help:
        return {"ok": True, "verb": verb, "args": args, "kind": "R", "takes_body": False}
    if len(positionals) < 1:
        return {"ok": False, "reason": "missing_surface"}
    if len(positionals) < 2:
        return {"ok": False, "reason": "missing_who"}
    if len(positionals) > 2:
        return {"ok": False, "reason": "unexpected_argument"}
    surface, raw_who = positionals
    if surface not in PEOPLE_SURFACES:
        return {"ok": False, "reason": "invalid_surface"}
    who_key = normalize_person_key(raw_who)
    if who_key is None:
        return {"ok": False, "reason": "invalid_who"}
    return {
        "ok": True,
        "verb": verb,
        "args": args,
        "kind": kind,
        "surface": surface,
        "who": who_key,
        "takes_body": False,
    }


def validate_people_promise_payload(payload: Any, *, now: float | None = None) -> dict[str, Any]:
    """Validate `{surface, who, what, due_in_hours | due_at, ref?}` matching `people.records.promise()`."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if set(payload) - {"surface", "who", "what", "due_in_hours", "due_at", "ref"}:
        errors.append("unknown_fields")
    if payload.get("surface") not in PEOPLE_SURFACES:
        errors.append("invalid_surface")
    if normalize_person_key(payload.get("who")) is None:
        errors.append("invalid_who")
    what = payload.get("what")
    if not isinstance(what, str) or not what.strip():
        errors.append("invalid_what")

    ref_val = payload.get("ref")
    if ref_val is not None and not isinstance(ref_val, str):
        errors.append("invalid_ref")

    ref_now = time.time() if now is None else float(now)
    max_window_secs = MAX_PROMISE_DAYS * 86400
    if payload.get("due_at") is not None:
        due_at = payload["due_at"]
        if (
            isinstance(due_at, bool)
            or not isinstance(due_at, (int, float))
            or not math.isfinite(float(due_at))
            or not (ref_now < float(due_at) <= ref_now + max_window_secs)
        ):
            errors.append("invalid_due")
    elif payload.get("due_in_hours") is not None:
        hours = payload["due_in_hours"]
        if (
            isinstance(hours, bool)
            or not isinstance(hours, (int, float))
            or not math.isfinite(float(hours))
            or not (0.0 < float(hours) * 3600.0 <= max_window_secs)
        ):
            errors.append("invalid_due")
    else:
        errors.append("missing_due")

    return {"ok": not errors, "errors": errors}


def validate_people_close_payload(payload: Any) -> dict[str, Any]:
    """Validate `{id, note?}` stdin payload for `hands/people kept` and `hands/people drop`."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if set(payload) - {"id", "note"}:
        errors.append("unknown_fields")
    pid = payload.get("id")
    if isinstance(pid, bool) or not isinstance(pid, int) or pid < 1:
        errors.append("invalid_id")
    note = payload.get("note")
    if note is not None and not isinstance(note, str):
        errors.append("invalid_note")
    return {"ok": not errors, "errors": errors}


def interpret_people_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret `hands/people` exit codes (0 success, 2 refusal, other error)."""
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
