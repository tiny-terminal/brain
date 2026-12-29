"""Reference validator for hands/giveaway metadata, mind exec fence, and round payloads."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import os
import re
import shlex
from typing import Any

TINY_DECIMALS = 6
MAX_WINNERS = 99
JUDGE_GRACE_HOURS = 24
COUNTDOWN_HOURS = 24
ROUND_FORMATS = frozenset({"drop", "milestone", "challenge"})
OPEN_FIELDS = frozenset(
    {"format", "pool_tiny", "winners", "best_reply_tiny", "prompt", "deadline", "deadline_hours", "threshold", "text"}
)

VERB_KINDS: dict[str, str] = {
    "open": "A",
    "judge": "A",
    "status": "R",
    "announcements": "R",
    "entries": "J",
    "draw": "J",
    "settle": "J",
    "clawback": "J",
    "due": "J",
}

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SHELL_NAMES = frozenset({"sh", "bash", "dash", "zsh", "ksh"})


def classify_giveaway_verb(verb: str) -> str:
    """Return the documented verb kind (R, A, J) for a hands/giveaway verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    key = verb.strip()
    if key not in VERB_KINDS:
        raise ValueError(f"unknown hands/giveaway verb: {key!r}")
    return VERB_KINDS[key]


def _normalize_prog(token: str) -> str:
    cleaned = token.strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if cleaned == "hands/giveaway" or cleaned.endswith("/hands/giveaway"):
        return "hands/giveaway"
    return cleaned


def _split_shell_segments(command: str) -> tuple[list[str], str | None]:
    segments, buf = [], []
    i, n, quote = 0, len(command), None
    while i < n:
        ch = command[i]
        if quote == "'":
            buf.append(ch)
            quote = None if ch == "'" else quote
            i += 1
            continue
        if ch == "\\":
            if i + 1 >= n:
                return [], "malformed_shell_quoting"
            buf.append(command[i : i + 2])
            i += 2
            continue
        if quote == '"':
            if ch == "`" or (ch == "$" and command[i : i + 2] == "$("):
                return [], "unsupported_shell_syntax"
            buf.append(ch)
            quote = None if ch == '"' else quote
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch in ("`", "(", ")", "{", "}", "<", ">") or (ch == "$" and command[i : i + 2] == "$("):
            return [], "unsupported_shell_syntax"
        if ch in (";", "\n", "|", "&"):
            segments.append("".join(buf))
            buf = []
            i += 2 if (ch in ("|", "&") and i + 1 < n and command[i + 1] in ("|", "&")) else 1
            continue
        buf.append(ch)
        i += 1
    if quote is not None:
        return [], "malformed_shell_quoting"
    segments.append("".join(buf))
    return segments, None


def _check_tokens(tokens: list[str], *, saw_env: bool = False, depth: int = 0) -> dict[str, Any] | None:
    if depth > 8:
        return {"allowed": False, "reason": "unsupported_shell_syntax"}
    idx = 0
    while idx < len(tokens) and _ENV_ASSIGN_RE.match(tokens[idx]):
        saw_env, idx = True, idx + 1
    if idx >= len(tokens):
        return None
    prog = _normalize_prog(tokens[idx])
    if prog == "hands/giveaway":
        return {"allowed": False, "reason": "env_prefix_forbidden" if saw_env else "exec_fence_blocked", "hand": "hands/giveaway"}
    base, rest = os.path.basename(prog), tokens[idx + 1 :]
    if base == "env":
        j, env_mod = 0, saw_env
        while j < len(rest):
            if rest[j] == "--":
                j += 1
                break
            if _ENV_ASSIGN_RE.match(rest[j]) or rest[j] in ("-i", "--ignore-environment"):
                env_mod, j = True, j + 1
                continue
            if rest[j].startswith("-"):
                return {"allowed": False, "reason": "unsupported_shell_syntax"}
            break
        return _check_tokens(rest[j:], saw_env=env_mod, depth=depth + 1)
    if base in ("command", "nice", "exec", "nohup", "time"):
        j = 0
        while j < len(rest):
            if rest[j] == "--":
                j += 1
                break
            if base == "nice" and rest[j] == "-n" and j + 1 < len(rest):
                j += 2
                continue
            if base == "command" and rest[j] == "-p":
                j += 1
                continue
            if rest[j].startswith("-"):
                return {"allowed": False, "reason": "unsupported_shell_syntax"}
            break
        return _check_tokens(rest[j:], saw_env=saw_env, depth=depth + 1)
    if base in _SHELL_NAMES:
        for j, tok in enumerate(rest):
            if tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:] and j + 1 < len(rest):
                res = _check_command(rest[j + 1], depth=depth + 1)
                return res if not res["allowed"] else None
        return {"allowed": False, "reason": "unsupported_shell_syntax"}
    return None


def _check_command(command: str, *, depth: int = 0) -> dict[str, Any]:
    if not isinstance(command, str) or not command.strip():
        return {"allowed": False, "reason": "empty_command"}
    segments, err = _split_shell_segments(command)
    if err is not None:
        return {"allowed": False, "reason": err}
    for seg in segments:
        if not seg.strip():
            continue
        try:
            tokens = shlex.split(seg.strip(), posix=True)
        except ValueError:
            return {"allowed": False, "reason": "malformed_shell_quoting"}
        verdict = _check_tokens(tokens, depth=depth)
        if verdict is not None:
            return verdict
    return {"allowed": True, "reason": "not_giveaway_hand"}


def check_mind_giveaway_command(command: str) -> dict[str, Any]:
    """Check a candidate shell command against the hands/giveaway mind exec fence."""
    return _check_command(command, depth=0)


def _to_atomic_tiny(value: Any, *, allow_zero: bool = False) -> int | None:
    if isinstance(value, (bool, float)) or value is None:
        return None
    raw = str(value).strip() if isinstance(value, (int, str)) else ""
    if not raw:
        return 0 if allow_zero else None
    try:
        dec = Decimal(raw)
    except InvalidOperation:
        return None
    if not dec.is_finite() or dec != dec.to_integral_value():
        return None
    atoms = int(dec) * (10**TINY_DECIMALS)
    if allow_zero and atoms == 0:
        return 0
    return atoms if atoms > 0 else None


def validate_open_round_payload(payload: Any) -> dict[str, Any]:
    """Validate a reference hands/giveaway open JSON payload against round split rules."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if set(payload) - OPEN_FIELDS:
        errors.append("unknown_fields")
    fmt = payload.get("format")
    if fmt not in ROUND_FORMATS:
        errors.append("invalid_format")
    pool = _to_atomic_tiny(payload.get("pool_tiny"), allow_zero=False)
    if pool is None:
        errors.append("invalid_pool_tiny")
    best = _to_atomic_tiny(payload.get("best_reply_tiny", "0"), allow_zero=True)
    if best is None:
        errors.append("invalid_best_reply_tiny")
    winners = payload.get("winners")
    valid_winners = not isinstance(winners, bool) and isinstance(winners, int) and 0 <= winners <= MAX_WINNERS
    if not valid_winners:
        errors.append("invalid_winners")
    if fmt in ROUND_FORMATS and pool is not None and best is not None and valid_winners:
        assert isinstance(winners, int)
        if fmt == "challenge":
            if winners != 0 or best != pool:
                errors.append("challenge_requires_zero_winners_and_full_best_reply")
        else:
            if winners < 1:
                errors.append("drop_requires_positive_winners")
            elif best >= pool:
                errors.append("best_reply_exhausts_pool")
            elif (pool - best) % winners != 0:
                errors.append("uneven_winner_split")
    for text_field in ("prompt", "text"):
        val = payload.get(text_field)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"missing_{text_field}")
    if ("deadline" in payload) == ("deadline_hours" in payload):
        errors.append("requires_exactly_one_deadline_field")
    return {"ok": not errors, "errors": errors}


def interpret_giveaway_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/giveaway exit codes (0 success, 2 refusal, other error)."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise TypeError("exit_code must be an integer")
    data = stdout_obj if isinstance(stdout_obj, dict) else {}
    if exit_code == 0:
        return {"outcome": "ok", "retry_unchanged": False, "rule": None, "reason": None}
    if exit_code == 2:
        msg = data.get("refused") if isinstance(data.get("refused"), str) else data.get("reason")
        return {
            "outcome": "refused",
            "retry_unchanged": False,
            "rule": data.get("rule") if isinstance(data.get("rule"), str) else None,
            "reason": msg if isinstance(msg, str) else None,
        }
    return {"outcome": "error", "retry_unchanged": False, "rule": None, "reason": data.get("error")}
