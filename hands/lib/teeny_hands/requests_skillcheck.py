"""Validator for hands/requests verbs, shell invocations, and action payloads."""

from __future__ import annotations

import re
import shlex
from typing import Any

MAX_REQUEST_ID = 2**62
REQUEST_STATUSES = (
    "pending",
    "picked",
    "skipped",
    "shipped",
    "failed",
    "declined",
    "needs_person",
    "in_pr",
    "merged",
    "closed",
)

VERB_KINDS: dict[str, str] = {
    "list": "R",
    "get": "R",
    "waiting": "R",
    "prices": "R",
    "vote": "R",
    "pick": "A",
    "skip": "A",
    "self": "A",
    "vote-open": "A",
    "outcome": "O",
    "sweep": "O",
    "tell-owed": "O",
    "reset": "O",
}

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(r"^--(?:api[-_]?key|secret|token|password|private[-_]?key)(?:=|$)", re.IGNORECASE)

def _scan_single_shell_command(command: str) -> str | None:
    """Reject unquoted separators, active substitutions, subshells, and redirections."""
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
        if ch in (";", "|", "&", "\n"):
            return "chained_command_forbidden"
        if ch in ("`", "(", ")", "<", ">", "{", "}") or (ch == "$" and i + 1 < n and command[i + 1] == "("):
            return "unsupported_shell_syntax"
        i += 1
    if quote is not None:
        return "malformed_shell_quoting"
    return None


def classify_requests_verb(verb: str) -> str:
    """Return the documented verb kind (R, A, O) for a hands/requests verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    key = verb.strip()
    if key not in VERB_KINDS:
        raise ValueError(f"unknown hands/requests verb: {key!r}")
    return VERB_KINDS[key]


def validate_requests_command(command: str) -> dict[str, Any]:
    """Validate a mind shell invocation of hands/requests from the repository root."""
    if not isinstance(command, str) or not command.strip():
        return {"ok": False, "reason": "empty_command"}
    syntax_err = _scan_single_shell_command(command.strip())
    if syntax_err is not None:
        return {"ok": False, "reason": syntax_err}
    try:
        tokens = shlex.split(command.strip(), posix=True)
    except ValueError:
        return {"ok": False, "reason": "malformed_shell_quoting"}
    if not tokens:
        return {"ok": False, "reason": "empty_command"}
    if _ENV_ASSIGN_RE.match(tokens[0]):
        return {"ok": False, "reason": "env_override_forbidden"}
    if tokens[0] != "hands/requests":
        return {"ok": False, "reason": "must_run_from_repo_root"}
    if len(tokens) < 2 or not tokens[1].strip():
        return {"ok": False, "reason": "missing_verb"}
    verb = tokens[1].strip()
    flags = tokens[2:]
    for arg in tokens[1:]:
        if _SECRET_FLAG_RE.match(arg):
            return {"ok": False, "reason": "secret_argument_forbidden"}
    if verb in ("--help", "-h"):
        return {"ok": True, "verb": verb, "flags": flags, "kind": "R"}
    if verb not in VERB_KINDS:
        return {"ok": False, "reason": "unknown_verb"}
    kind = VERB_KINDS[verb]
    if kind == "O":
        return {"ok": False, "reason": "operator_only_verb", "verb": verb}
    if any(f in ("--help", "-h") for f in flags):
        return {"ok": True, "verb": verb, "flags": flags, "kind": "R"}

    if verb == "get":
        if len(flags) != 1:
            return {"ok": False, "reason": "invalid_request_id"}
        try:
            req_id = int(flags[0], 10)
        except ValueError:
            return {"ok": False, "reason": "invalid_request_id"}
        if not 1 <= req_id <= MAX_REQUEST_ID:
            return {"ok": False, "reason": "invalid_request_id"}
        return {"ok": True, "verb": verb, "flags": flags, "kind": "R"}

    i = 0
    while i < len(flags):
        tok = flags[i]
        if verb == "list" and (tok == "--status" or tok.startswith("--status=")):
            val = tok.split("=", 1)[1] if "=" in tok else (flags[i + 1] if i + 1 < len(flags) else "")
            if val not in REQUEST_STATUSES:
                return {"ok": False, "reason": "invalid_status_filter"}
            i += 1 if "=" in tok else 2
            continue
        if verb == "list" and (tok == "--max" or tok.startswith("--max=")):
            raw = tok.split("=", 1)[1] if "=" in tok else (flags[i + 1] if i + 1 < len(flags) else "")
            try:
                limit = int(raw, 10)
            except ValueError:
                return {"ok": False, "reason": "invalid_max_limit"}
            if not 1 <= limit <= 100:
                return {"ok": False, "reason": "invalid_max_limit"}
            i += 1 if "=" in tok else 2
            continue
        if verb == "waiting" and (tok == "--days" or tok.startswith("--days=")):
            raw = tok.split("=", 1)[1] if "=" in tok else (flags[i + 1] if i + 1 < len(flags) else "")
            try:
                days = int(raw, 10)
            except ValueError:
                return {"ok": False, "reason": "invalid_days_window"}
            if not 0 <= days <= 3650:
                return {"ok": False, "reason": "invalid_days_window"}
            i += 1 if "=" in tok else 2
            continue
        return {"ok": False, "reason": "unexpected_argument"}
    return {"ok": True, "verb": verb, "flags": flags, "kind": kind}


def _valid_positive_id(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and 1 <= value <= MAX_REQUEST_ID


def validate_request_action_payload(verb: str, payload: Any) -> dict[str, Any]:
    """Validate stdin JSON body for acting verbs (`pick`, `skip`, `self`, `vote-open`)."""
    if verb not in ("pick", "skip", "self", "vote-open"):
        raise ValueError(f"unsupported acting verb: {verb!r}")
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if verb in ("pick", "skip"):
        if set(payload) - {"id", "reason"}:
            errors.append("unknown_fields")
        if not _valid_positive_id(payload.get("id")):
            errors.append("invalid_id")
        reason = payload.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            errors.append("missing_reason")
    elif verb == "self":
        if set(payload) - {"text"}:
            errors.append("unknown_fields")
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip():
            errors.append("missing_text")
    else:
        if set(payload) - {"text", "options"}:
            errors.append("unknown_fields")
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip():
            errors.append("missing_text")
        opts = payload.get("options")
        if not isinstance(opts, list) or not 2 <= len(opts) <= 4 or not all(_valid_positive_id(o) for o in opts):
            errors.append("invalid_vote_options")
        elif len(set(opts)) != len(opts):
            errors.append("duplicate_vote_options")
    return {"ok": not errors, "errors": errors}


def interpret_requests_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/requests exit codes (0 success, 2 refusal, other error)."""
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
    return {"outcome": "error", "retry_unchanged": False, "rule": None, "reason": body.get("error")}
