"""Validator for hands/lore read-only invocations, --days bounds, and proof events."""

from __future__ import annotations

import re
import shlex
from typing import Any

MIN_DAYS = 1
MAX_DAYS = 14
DEFAULT_DAYS = 1
CHRONICLE_CHARS = 1500
EVENT_KINDS = frozenset({"generation", "merged_pr", "bounty_paid"})
VERB_KINDS: dict[str, str] = {"events": "R"}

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


def classify_lore_verb(verb: str) -> str:
    """Return the documented verb kind ('R') for hands/lore."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    key = verb.strip()
    if key not in VERB_KINDS:
        raise ValueError(f"unknown hands/lore verb: {key!r}")
    return VERB_KINDS[key]


def format_generation_story_citation(archive_id: str) -> str:
    """Format an evolve archive entry id as the story citation `evolve:<id>`."""
    if not isinstance(archive_id, str) or not archive_id.strip():
        raise ValueError("archive_id must be a non-empty string")
    clean = archive_id.strip()
    if any(ch.isspace() for ch in clean):
        raise ValueError("archive_id must not contain whitespace")
    return f"evolve:{clean}"


def validate_lore_command(command: str) -> dict[str, Any]:
    """Validate a shell command invoking `hands/lore events [--days N]`."""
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
    if tokens[0] != "hands/lore":
        return {"ok": False, "reason": "must_run_from_repo_root"}
    if len(tokens) < 2 or not tokens[1].strip():
        return {"ok": False, "reason": "missing_verb"}
    verb = tokens[1].strip()
    flags = tokens[2:]
    for arg in tokens[1:]:
        if _SECRET_FLAG_RE.match(arg):
            return {"ok": False, "reason": "secret_argument_forbidden"}
    if verb in ("--help", "-h"):
        return {"ok": True, "verb": verb, "days": None, "kind": "R"}
    if verb != "events":
        return {"ok": False, "reason": "unknown_verb"}
    if any(f in ("--help", "-h") for f in flags):
        return {"ok": True, "verb": verb, "days": None, "kind": "R"}

    days = DEFAULT_DAYS
    i = 0
    while i < len(flags):
        tok = flags[i]
        if tok == "--days" or tok.startswith("--days="):
            if "=" in tok:
                raw = tok.split("=", 1)[1]
                i += 1
            else:
                if i + 1 >= len(flags):
                    return {"ok": False, "reason": "invalid_days_window"}
                raw = flags[i + 1]
                i += 2
            try:
                parsed = int(raw, 10)
            except ValueError:
                return {"ok": False, "reason": "invalid_days_window"}
            if not MIN_DAYS <= parsed <= MAX_DAYS:
                return {"ok": False, "reason": "invalid_days_window"}
            days = parsed
            continue
        return {"ok": False, "reason": "unexpected_argument"}

    return {"ok": True, "verb": "events", "days": days, "kind": "R"}


def validate_lore_events_response(payload: Any) -> dict[str, Any]:
    """Validate a `hands/lore events` JSON response and its proof-event items."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    events = payload.get("events")
    if not isinstance(events, list):
        return {"ok": False, "errors": ["missing_events_list"]}
    for item in events:
        if not isinstance(item, dict):
            errors.append("event_must_be_object")
            continue
        kind = item.get("kind")
        if kind not in EVENT_KINDS:
            errors.append("invalid_event_kind")
        if kind == "generation":
            if not isinstance(item.get("id"), str) or not item["id"].strip():
                errors.append("missing_generation_id")
            chronicle = item.get("chronicle")
            if chronicle is not None and (not isinstance(chronicle, str) or len(chronicle) > CHRONICLE_CHARS):
                errors.append("invalid_chronicle_excerpt")
    if "unavailable" in payload:
        unavail = payload["unavailable"]
        if not isinstance(unavail, list) or not all(isinstance(s, str) and s.strip() for s in unavail):
            errors.append("invalid_unavailable_list")
    return {"ok": not errors, "errors": errors, "should_skip_episode": len(events) == 0 and not errors}


def interpret_lore_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/lore exit codes (0 success, 2 refusal, other error)."""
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
