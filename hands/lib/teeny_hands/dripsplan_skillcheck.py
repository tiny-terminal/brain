"""Validator for hands/dripsplan shell invocations, default-acting posture, and exit codes."""

from __future__ import annotations

import re
import shlex
from typing import Any

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(r"^--(?:api[-_]?key|secret|token|password|private[-_]?key)(?:=|$)", re.IGNORECASE)


def classify_dripsplan_invocation(verb: str, flags: list[str] | tuple[str, ...] = ()) -> str:
    """Classify a hands/dripsplan invocation; undocumented verbs default to acting ('A') unless --help."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    clean_verb = verb.strip()
    if clean_verb in ("--help", "-h") or any(f in ("--help", "-h") for f in flags if isinstance(f, str)):
        return "R"
    return "A"


def _scan_single_shell_command(command: str) -> str | None:
    """Validate that `command` contains no unquoted separators, substitutions, or redirections."""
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


def validate_dripsplan_command(command: str) -> dict[str, Any]:
    """Validate a shell command invoking hands/dripsplan from the repository root."""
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
    if tokens[0] != "hands/dripsplan":
        return {"ok": False, "reason": "must_run_from_repo_root"}
    if len(tokens) < 2:
        return {"ok": False, "reason": "missing_verb"}
    verb = tokens[1]
    if not verb.strip():
        return {"ok": False, "reason": "missing_verb"}
    flags = tokens[2:]
    for arg in tokens[1:]:
        if _SECRET_FLAG_RE.match(arg):
            return {"ok": False, "reason": "secret_argument_forbidden"}
    kind = classify_dripsplan_invocation(verb, flags)
    return {"ok": True, "verb": verb, "flags": flags, "kind": kind}


def interpret_dripsplan_exit(exit_code: int, payload: Any = None) -> dict[str, Any]:
    """Interpret hands/dripsplan JSON exit output according to skill rules."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise TypeError("exit_code must be an integer")
    body = payload if isinstance(payload, dict) else {}
    if exit_code == 0:
        return {"status": "success", "retry_unchanged": False, "rule": None, "reason": None}
    if exit_code == 2:
        refused_msg = body.get("refused") if isinstance(body.get("refused"), str) else body.get("reason")
        return {
            "status": "refused",
            "retry_unchanged": False,
            "rule": body.get("rule") if isinstance(body.get("rule"), str) else None,
            "reason": refused_msg if isinstance(refused_msg, str) else None,
        }
    return {"status": "error", "retry_unchanged": False, "rule": None, "reason": body.get("error") or body.get("reason")}
