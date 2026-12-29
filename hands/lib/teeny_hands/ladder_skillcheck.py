"""Validator for hands/ladder verbs, shell commands, and fence-proposal payloads."""

from __future__ import annotations

import re
import shlex
from typing import Any, Collection

LABEL = "fence-proposal"
PROPOSAL_DAYS = 7
DEFAULT_REPO = "tiny-terminal/brain"

PROPOSAL_FIELD_LIMITS: dict[str, int] = {
    "fence": 60,
    "title": 120,
    "ask": 1500,
    "evidence": 3000,
    "would_do": 1500,
    "risk": 1500,
}

VERB_KINDS: dict[str, str] = {
    "report": "R",
    "fences": "R",
    "propose": "A",
}

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(r"^--(?:api[-_]?key|secret|token|password|private[-_]?key)(?:=|$)", re.IGNORECASE)
_FENCE_ID_RE = re.compile(r"^(?:ladder:)?[a-z][a-z0-9-]*$")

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


def classify_ladder_verb(verb: str) -> str:
    """Return the documented verb kind (R, A) for a hands/ladder verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    key = verb.strip()
    if key not in VERB_KINDS:
        raise ValueError(f"unknown hands/ladder verb: {key!r}")
    return VERB_KINDS[key]


def validate_ladder_command(command: str) -> dict[str, Any]:
    """Validate a shell command invoking hands/ladder from the repository root."""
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
    if tokens[0] != "hands/ladder":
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
    if any(f not in ("--help", "-h") for f in flags):
        return {"ok": False, "reason": "unexpected_argument"}
    kind = "R" if flags else VERB_KINDS[verb]
    return {"ok": True, "verb": verb, "flags": flags, "kind": kind}


def validate_propose_payload(
    payload: Any,
    *,
    known_fences: Collection[str] | None = None,
    known_capabilities: Collection[str] | None = None,
) -> dict[str, Any]:
    """Validate stdin JSON payload for `hands/ladder propose` matching cli._clean."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    extra = set(payload) - set(PROPOSAL_FIELD_LIMITS)
    if extra:
        errors.append("unknown_fields")

    cleaned: dict[str, str] = {}
    for name, limit in PROPOSAL_FIELD_LIMITS.items():
        value = payload.get(name)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"missing_{name}")
        elif len(value) > limit:
            errors.append(f"over_limit_{name}")
        else:
            cleaned[name] = value.strip()

    fence = cleaned.get("fence")
    if fence is not None:
        if not _FENCE_ID_RE.fullmatch(fence):
            errors.append("invalid_fence_id")
        elif fence.startswith("ladder:"):
            cap = fence.split(":", 1)[1]
            if known_capabilities is not None and cap not in known_capabilities:
                errors.append("unknown_ladder_capability")
        elif known_fences is not None and fence not in known_fences:
            errors.append("unknown_fence")

    return {"ok": not errors, "errors": errors}


def interpret_ladder_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/ladder exit output (0 success, 2 refusal, other error)."""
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
