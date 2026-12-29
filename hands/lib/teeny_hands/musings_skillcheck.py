"""Verb-kind classifier, Tinker muser checkpoint guard, and CLI validator for hands/musings."""

from __future__ import annotations

import math
import re
import shlex
from typing import Any

MOST_ANSWERS = 32
DEFAULT_ANSWERS = 5
DEFAULT_TEMPERATURE = 0.9
MIN_TEMPERATURE = 0.0
MAX_TEMPERATURE = 2.0
DEFAULT_TOKENS = 400
MIN_TOKENS = 1
MAX_TOKENS = 2000
DEFAULT_MUSINGS_PER_DAY = 500
MAX_MUSINGS_PER_DAY = 20_000
TIMEOUT_SECS = 60
KEEP_DAYS = 3

TINKER_MUSER_RE = re.compile(r"tinker://[\w:.-]+/sampler_weights/[\w.-]+")

VERB_KINDS: dict[str, str] = {
    "INSTRUCTIONS": "R",
}

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(
    r"^--(?:api[-_]?key|tinker[-_]?api[-_]?key|tinker[-_]?muser|secret|token|password|private[-_]?key)(?:=|$)",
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


def _parse_whole(raw: str, low: int, high: int) -> int | None:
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


def _parse_heat(raw: str) -> float | None:
    if not isinstance(raw, str):
        return None
    trimmed = raw.strip()
    if not trimmed or len(trimmed) > 32 or not trimmed.isascii():
        return None
    try:
        heat = float(trimmed)
    except ValueError:
        return None
    if not math.isfinite(heat) or not (MIN_TEMPERATURE <= heat <= MAX_TEMPERATURE):
        return None
    return heat


def validate_tinker_muser_checkpoint(model: Any) -> bool:
    """Validate a `TINKER_MUSER` checkpoint URI matching `musings.cli` (`tinker://<run>/sampler_weights/<name>`)."""
    if not isinstance(model, str):
        return False
    trimmed = model.strip()
    return bool(trimmed and TINKER_MUSER_RE.fullmatch(trimmed))


def classify_musings_verb(verb: str = "INSTRUCTIONS") -> str:
    """Return the documented verb kind (`R`) for `hands/musings`."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    if verb not in VERB_KINDS:
        raise ValueError(f"unknown hands/musings verb: {verb!r}")
    return VERB_KINDS[verb]


def validate_musings_command(command: str) -> dict[str, Any]:
    """Validate a shell invocation of `hands/musings "INSTRUCTIONS" [--n N] [--temperature T] [--tokens N]`."""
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
    if tokens[0] != "hands/musings":
        return {"ok": False, "reason": "must_run_from_repo_root"}

    args = tokens[1:]
    for arg in args:
        if arg == "--":
            break
        if _SECRET_FLAG_RE.match(arg):
            return {"ok": False, "reason": "secret_argument_forbidden"}

    n_val = DEFAULT_ANSWERS
    temp_val = DEFAULT_TEMPERATURE
    tokens_val = DEFAULT_TOKENS
    instructions: str | None = None
    saw_help = False
    after_double_dash = False
    i = 0
    while i < len(args):
        tok = args[i]
        if not after_double_dash and tok == "--":
            after_double_dash = True
            i += 1
            continue
        if not after_double_dash and tok in ("--help", "-h"):
            saw_help = True
            i += 1
            continue
        if not after_double_dash and (tok == "--n" or tok.startswith("--n=")):
            if "=" in tok:
                raw_n = tok.split("=", 1)[1]
                step = 1
            else:
                if i + 1 >= len(args):
                    return {"ok": False, "reason": "invalid_n"}
                raw_n = args[i + 1]
                step = 2
            parsed_n = _parse_whole(raw_n, 1, MOST_ANSWERS)
            if parsed_n is None:
                return {"ok": False, "reason": "invalid_n"}
            n_val = parsed_n
            i += step
            continue
        if not after_double_dash and (tok == "--temperature" or tok.startswith("--temperature=")):
            if "=" in tok:
                raw_t = tok.split("=", 1)[1]
                step = 1
            else:
                if i + 1 >= len(args):
                    return {"ok": False, "reason": "invalid_temperature"}
                raw_t = args[i + 1]
                step = 2
            parsed_t = _parse_heat(raw_t)
            if parsed_t is None:
                return {"ok": False, "reason": "invalid_temperature"}
            temp_val = parsed_t
            i += step
            continue
        if not after_double_dash and (tok == "--tokens" or tok.startswith("--tokens=")):
            if "=" in tok:
                raw_tok = tok.split("=", 1)[1]
                step = 1
            else:
                if i + 1 >= len(args):
                    return {"ok": False, "reason": "invalid_tokens"}
                raw_tok = args[i + 1]
                step = 2
            parsed_tok = _parse_whole(raw_tok, MIN_TOKENS, MAX_TOKENS)
            if parsed_tok is None:
                return {"ok": False, "reason": "invalid_tokens"}
            tokens_val = parsed_tok
            i += step
            continue
        if not after_double_dash and tok.startswith("-"):
            return {"ok": False, "reason": "unexpected_argument"}
        if instructions is None:
            instructions = tok
            i += 1
            continue
        return {"ok": False, "reason": "unexpected_argument"}

    if saw_help:
        return {"ok": True, "verb": "--help", "args": args, "kind": "R", "takes_body": False}
    if instructions is None:
        return {"ok": False, "reason": "missing_instructions"}
    if not instructions.strip():
        return {"ok": False, "reason": "empty_instructions"}
    return {
        "ok": True,
        "verb": "INSTRUCTIONS",
        "instructions": instructions,
        "args": args,
        "kind": "R",
        "n": n_val,
        "temperature": temp_val,
        "tokens": tokens_val,
        "takes_body": False,
    }


def interpret_musings_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret `hands/musings` exit codes (0 success/off, 2 refusal, other error)."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise TypeError("exit_code must be an integer")
    body = stdout_obj if isinstance(stdout_obj, dict) else {}
    if exit_code == 0:
        status = body.get("status") if isinstance(body.get("status"), str) else "ok"
        return {
            "outcome": "off" if status == "off" else "ok",
            "retry_unchanged": False,
            "rule": None,
            "reason": body.get("note") if isinstance(body.get("note"), str) else None,
        }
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
