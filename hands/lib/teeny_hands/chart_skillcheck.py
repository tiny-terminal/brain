"""Validator for hands/chart candle queries, shell invocations, and JSON exits."""

from __future__ import annotations

import re
import shlex
from typing import Any

MAX_CANDLE_DAYS = 365
SOURCE_VERBS = ("read",)
SOURCE_FLAGS = ("--coin", "--days")

_COIN_SYMBOL_RE = re.compile(r"^[A-Za-z0-9_.-]{1,24}$")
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


def classify_chart_verb(verb: str, *, verified_read_only: bool = False) -> str:
    """Classify a hands/chart verb under the SKILL.md default-acting rule."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    key = verb.strip()
    if key not in SOURCE_VERBS:
        raise ValueError(f"unknown hands/chart verb: {key!r}")
    return "R" if verified_read_only else "A"


def validate_chart_command(command: str) -> dict[str, Any]:
    """Validate a mind shell invocation of hands/chart from the repository root."""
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
    if tokens[0] != "hands/chart":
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
    if verb not in SOURCE_VERBS:
        return {"ok": False, "reason": "unknown_verb"}
    if any(f in ("--help", "-h") for f in flags):
        return {"ok": True, "verb": verb, "flags": flags, "kind": "R"}

    coin: str | None = None
    days: int | None = None
    i = 0
    while i < len(flags):
        tok = flags[i]
        if tok == "--coin" or tok.startswith("--coin="):
            val = tok.split("=", 1)[1] if "=" in tok else (flags[i + 1] if i + 1 < len(flags) else "")
            if not _COIN_SYMBOL_RE.match(val):
                return {"ok": False, "reason": "invalid_coin_symbol"}
            coin = val
            i += 1 if "=" in tok else 2
            continue
        if tok == "--days" or tok.startswith("--days="):
            raw = tok.split("=", 1)[1] if "=" in tok else (flags[i + 1] if i + 1 < len(flags) else "")
            if not raw or len(raw) > 6:
                return {"ok": False, "reason": "invalid_days_window"}
            try:
                parsed = int(raw, 10)
            except ValueError:
                return {"ok": False, "reason": "invalid_days_window"}
            if not 1 <= parsed <= MAX_CANDLE_DAYS:
                return {"ok": False, "reason": "invalid_days_window"}
            days = parsed
            i += 1 if "=" in tok else 2
            continue
        return {"ok": False, "reason": "unexpected_argument"}
    return {"ok": True, "verb": verb, "flags": flags, "kind": "R", "coin": coin, "days": days}


def interpret_chart_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/chart JSON exit status and candle list metadata."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise TypeError("exit_code must be an integer")
    body = stdout_obj if isinstance(stdout_obj, dict) else {}
    if exit_code == 0:
        candles = body.get("candles")
        count = len(candles) if isinstance(candles, list) else 0
        return {"outcome": "ok", "retry_unchanged": False, "candle_count": count, "rule": None, "reason": None}
    if exit_code == 2:
        msg = body.get("refused") if isinstance(body.get("refused"), str) else body.get("reason")
        return {
            "outcome": "refused",
            "retry_unchanged": False,
            "candle_count": 0,
            "rule": body.get("rule") if isinstance(body.get("rule"), str) else None,
            "reason": msg if isinstance(msg, str) else None,
        }
    return {
        "outcome": "error",
        "retry_unchanged": False,
        "candle_count": 0,
        "rule": None,
        "reason": body.get("error") if isinstance(body.get("error"), str) else None,
    }
