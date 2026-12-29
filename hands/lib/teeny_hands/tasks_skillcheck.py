"""Verb classifier, operator/job command fence, and completion payload validator for hands/tasks."""

from __future__ import annotations

import re
import shlex
from typing import Any

MAX_TASKS_LIMIT = 500
TASK_STATUSES = frozenset({"pending", "claimed", "ok", "failed", "needs_human"})
TASK_OUTCOMES = frozenset({"ok", "failed", "needs_human", "needs_code"})

VERB_KINDS: dict[str, str] = {
    "add": "A",
    "next": "A",
    "done": "A",
    "resolve": "O",
    "desk": "J",
    "list": "R",
    "accounts": "R",
}

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(r"^--(?:api[-_]?key|secret|token|password|private[-_]?key)(?:=|$)", re.IGNORECASE)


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


def _parse_bounded_int(raw: str, lo: int, hi: int) -> int | None:
    if not isinstance(raw, str) or not raw.strip() or len(raw.strip()) > 12:
        return None
    try:
        val = int(raw.strip(), 10)
    except ValueError:
        return None
    return val if lo <= val <= hi else None


def classify_tasks_verb(verb: str) -> str:
    """Return the documented verb kind (R, A, J, O) for a hands/tasks verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    key = verb.strip()
    if key not in VERB_KINDS:
        raise ValueError(f"unknown hands/tasks verb: {key!r}")
    return VERB_KINDS[key]


def validate_tasks_command(command: str) -> dict[str, Any]:
    """Validate a mind shell invocation of hands/tasks from the repository root."""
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
    if tokens[0] != "hands/tasks":
        return {"ok": False, "reason": "must_run_from_repo_root"}
    if len(tokens) < 2 or not tokens[1].strip():
        return {"ok": False, "reason": "missing_verb"}
    verb = tokens[1].strip()
    args = tokens[2:]
    for arg in tokens[1:]:
        if _SECRET_FLAG_RE.match(arg):
            return {"ok": False, "reason": "secret_argument_forbidden"}
    if verb in ("--help", "-h"):
        return {"ok": True, "verb": verb, "args": args, "kind": "R"}
    if verb not in VERB_KINDS:
        return {"ok": False, "reason": "unknown_verb"}
    kind = VERB_KINDS[verb]
    if kind == "O":
        return {"ok": False, "reason": "operator_only_verb", "verb": verb}
    if kind == "J":
        return {"ok": False, "reason": "job_only_verb", "verb": verb}
    if any(a in ("--help", "-h") for a in args):
        return {"ok": True, "verb": verb, "args": args, "kind": "R"}

    if verb in ("next", "done", "accounts"):
        if args:
            return {"ok": False, "reason": "unexpected_argument"}
        return {"ok": True, "verb": verb, "args": args, "kind": kind}

    if verb == "add":
        if not args:
            return {"ok": True, "verb": verb, "args": args, "kind": kind}
        if len(args) == 2 and args[0] == "--source" and args[1].strip():
            return {"ok": True, "verb": verb, "args": args, "kind": kind}
        if len(args) == 1 and args[0].startswith("--source=") and args[0].split("=", 1)[1].strip():
            return {"ok": True, "verb": verb, "args": args, "kind": kind}
        return {"ok": False, "reason": "invalid_add_arguments"}

    i = 0
    while i < len(args):
        tok = args[i]
        if tok == "--status" or tok.startswith("--status="):
            val = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) else "")
            if val not in TASK_STATUSES:
                return {"ok": False, "reason": "invalid_task_status"}
            i += 1 if "=" in tok else 2
            continue
        if tok == "--limit" or tok.startswith("--limit="):
            val = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) else "")
            if _parse_bounded_int(val, 1, MAX_TASKS_LIMIT) is None:
                return {"ok": False, "reason": "invalid_limit"}
            i += 1 if "=" in tok else 2
            continue
        return {"ok": False, "reason": "unexpected_argument"}
    return {"ok": True, "verb": verb, "args": args, "kind": kind}


def validate_tasks_done_payload(payload: Any) -> dict[str, Any]:
    """Validate stdin JSON payload for hands/tasks done (enforcing handle-only account objects)."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    allowed = {"task_id", "outcome", "notes", "code_from", "screenshots", "account", "reddit"}
    errors: list[str] = []
    if set(payload) - allowed:
        errors.append("unknown_fields")
    tid = payload.get("task_id")
    if isinstance(tid, bool) or not isinstance(tid, int) or tid < 1:
        errors.append("invalid_task_id")
    if payload.get("outcome") not in TASK_OUTCOMES:
        errors.append("invalid_outcome")
    notes = payload.get("notes")
    if not isinstance(notes, str) or not notes.strip():
        errors.append("invalid_notes")
    if "account" in payload and payload["account"] is not None:
        acc = payload["account"]
        if not isinstance(acc, dict) or set(acc) != {"handle"} or not isinstance(acc.get("handle"), str) or not acc["handle"].strip():
            errors.append("invalid_account_object")
    if "screenshots" in payload and payload["screenshots"] is not None:
        shots = payload["screenshots"]
        if not isinstance(shots, list) or not all(isinstance(s, str) and s.strip() for s in shots):
            errors.append("invalid_screenshots")
    return {"ok": not errors, "errors": errors}
