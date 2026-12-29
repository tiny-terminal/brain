"""Validator for hands/brief verb kinds, shell invocations, and post payloads."""

from __future__ import annotations

import re
import shlex
from typing import Any

MAX_TEXT = 2000
LEAD_HOURS = 48
MAX_LEADS = 10
SURFACES = ("x", "moltbook", "reddit")
LEAD_SURFACES = ("moltbook", "reddit")
BRIEF_STATUSES = frozenset({"open", "posted", "cancelled"})

VERB_KINDS: dict[str, str] = {
    "add": "O",
    "cancel": "O",
    "next": "R",
    "leads": "R",
    "list": "R",
    "post": "A",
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


def classify_brief_verb(verb: str) -> str:
    """Return the documented verb kind (R, A, O) for a hands/brief verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    key = verb.strip()
    if key not in VERB_KINDS:
        raise ValueError(f"unknown hands/brief verb: {key!r}")
    return VERB_KINDS[key]


def validate_brief_command(command: str) -> dict[str, Any]:
    """Validate a mind shell invocation of hands/brief from the repository root."""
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
    if tokens[0] != "hands/brief":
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

    i = 0
    while i < len(flags):
        tok = flags[i]
        if verb == "leads" and (tok == "--surface" or tok.startswith("--surface=")):
            val = tok.split("=", 1)[1] if "=" in tok else (flags[i + 1] if i + 1 < len(flags) else "")
            if val not in LEAD_SURFACES:
                return {"ok": False, "reason": "invalid_lead_surface"}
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
        return {"ok": False, "reason": "unexpected_argument"}
    return {"ok": True, "verb": verb, "flags": flags, "kind": kind}


def validate_post_payload(payload: Any) -> dict[str, Any]:
    """Validate stdin JSON payload {id, text, media_ids?} for hands/brief post."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    extra = sorted(set(payload) - {"id", "text", "media_ids"})
    if extra:
        errors.append("unknown_fields")
    brief_id = payload.get("id")
    if isinstance(brief_id, bool) or not isinstance(brief_id, int) or brief_id <= 0:
        errors.append("invalid_id")
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        errors.append("missing_text")
    if "media_ids" in payload and payload["media_ids"] is not None:
        media = payload["media_ids"]
        if not isinstance(media, list) or not all(isinstance(m, str) and m.strip() for m in media):
            errors.append("invalid_media_ids")
    return {"ok": not errors, "errors": errors}


def interpret_brief_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/brief JSON exit output (0 success, 2 refusal, other error)."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise TypeError("exit_code must be an integer")
    body = stdout_obj if isinstance(stdout_obj, dict) else {}
    if exit_code == 0:
        return {
            "outcome": "ok",
            "retry_unchanged": False,
            "marked": bool(body.get("marked", True)),
            "rule": None,
            "reason": None,
        }
    if exit_code == 2:
        msg = body.get("refused") if isinstance(body.get("refused"), str) else body.get("reason")
        return {
            "outcome": "refused",
            "retry_unchanged": False,
            "marked": False,
            "rule": body.get("rule") if isinstance(body.get("rule"), str) else None,
            "reason": msg if isinstance(msg, str) else None,
        }
    return {
        "outcome": "error",
        "retry_unchanged": False,
        "marked": False,
        "rule": None,
        "reason": body.get("error") if isinstance(body.get("error"), str) else None,
    }
