"""Validator for hands/chan read-only verb kinds, SAFE_BOARDS, and CLI invocations."""

from __future__ import annotations

import re
import shlex
from typing import Any

SAFE_BOARDS = frozenset(
    {"x", "lit", "sci", "his", "tv", "g", "biz", "ck", "diy", "out", "an", "mu", "tg", "co", "v"}
)
DEFAULT_BOARDS = ("x", "lit", "sci", "tv", "g", "diy")
MAX_CATALOG_THREADS = 50
MAX_THREAD_POSTS = 100
MAX_SPARKS = 20
MAX_SEED_LEN = 128
MAX_THREAD_NO = 10**12 - 1

VERB_KINDS: dict[str, str] = {
    "boards": "R",
    "catalog": "R",
    "thread": "R",
    "sparks": "R",
}

_BOARD_RE = re.compile(r"\A[a-z0-9]{1,6}\Z")
_ASCII_POS_DIGITS_RE = re.compile(r"\A[1-9][0-9]*\Z")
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


def _has_control_or_surrogate(value: str) -> bool:
    return any(
        ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F or 0xD800 <= ord(ch) <= 0xDFFF or ch == "\ufeff"
        for ch in value
    )


def _strict_bounded_int(raw: str, low: int, high: int) -> int | None:
    """Match `chan/cli.py:_bounded` (ASCII digits, no leading zeros, <=16 digits)."""
    if not isinstance(raw, str) or not raw or len(raw) > 16 or not raw.isascii() or not raw.isdigit():
        return None
    if len(raw) > 1 and raw.startswith("0"):
        return None
    val = int(raw, 10)
    if not (low <= val <= high):
        return None
    return val


def normalize_chan_board(raw: Any) -> str | None:
    """Normalize and validate a worksafe 4chan board matching `chan.client.board()`."""
    if not isinstance(raw, str) or not raw.strip() or _has_control_or_surrogate(raw) or not raw.isprintable():
        return None
    name = raw.strip(" \t").removeprefix("/").removesuffix("/").lower()
    if not _BOARD_RE.fullmatch(name) or name not in SAFE_BOARDS:
        return None
    return name


def parse_chan_thread_no(raw: Any) -> int | None:
    """Validate a 4chan thread number matching `chan.client.thread_no()` (`1 <= no < 10**12`)."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if 1 <= raw <= MAX_THREAD_NO else None
    if not isinstance(raw, str) or not raw.strip() or _has_control_or_surrogate(raw) or not raw.isprintable():
        return None
    trimmed = raw.strip(" \t")
    if not _ASCII_POS_DIGITS_RE.fullmatch(trimmed) or len(trimmed) > 12:
        return None
    val = int(trimmed, 10)
    return val if 1 <= val <= MAX_THREAD_NO else None


def classify_chan_verb(verb: str) -> str:
    """Return the documented verb kind (`R`) for a hands/chan verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    if verb not in VERB_KINDS:
        raise ValueError(f"unknown hands/chan verb: {verb!r}")
    return VERB_KINDS[verb]


def validate_chan_command(command: str) -> dict[str, Any]:
    """Validate a shell invocation of hands/chan from the repository root."""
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
    if tokens[0] != "hands/chan":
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
        return {"ok": True, "verb": verb, "args": args, "kind": "R"}
    if verb not in VERB_KINDS:
        return {"ok": False, "reason": "unknown_verb"}

    saw_help = False
    if verb == "boards":
        for tok in args:
            if tok in ("--help", "-h"):
                saw_help = True
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        return {"ok": True, "verb": verb, "args": args, "kind": "R"}

    if verb == "catalog":
        board_val: str | None = None
        max_val = 15
        i = 0
        while i < len(args):
            tok = args[i]
            if tok in ("--help", "-h"):
                saw_help = True
                i += 1
                continue
            if tok == "--max" or tok.startswith("--max="):
                raw_max = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("-") else "")
                parsed_max = _strict_bounded_int(raw_max, 1, MAX_CATALOG_THREADS)
                if parsed_max is None:
                    return {"ok": False, "reason": "invalid_max"}
                max_val = parsed_max
                i += 1 if "=" in tok else 2
                continue
            if not tok.startswith("-") and board_val is None:
                norm_b = normalize_chan_board(tok)
                if norm_b is None:
                    return {"ok": False, "reason": "invalid_board"}
                board_val = norm_b
                i += 1
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        if saw_help:
            return {"ok": True, "verb": verb, "args": args, "kind": "R"}
        if board_val is None:
            return {"ok": False, "reason": "missing_board"}
        return {"ok": True, "verb": verb, "args": args, "kind": "R", "board": board_val, "max": max_val}

    if verb == "thread":
        board_val = None
        no_val: int | None = None
        max_val = 20
        i = 0
        while i < len(args):
            tok = args[i]
            if tok in ("--help", "-h"):
                saw_help = True
                i += 1
                continue
            if tok == "--max" or tok.startswith("--max="):
                raw_max = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("-") else "")
                parsed_max = _strict_bounded_int(raw_max, 1, MAX_THREAD_POSTS)
                if parsed_max is None:
                    return {"ok": False, "reason": "invalid_max"}
                max_val = parsed_max
                i += 1 if "=" in tok else 2
                continue
            if not tok.startswith("-") and board_val is None:
                norm_b = normalize_chan_board(tok)
                if norm_b is None:
                    return {"ok": False, "reason": "invalid_board"}
                board_val = norm_b
                i += 1
                continue
            if not tok.startswith("-") and no_val is None:
                parsed_no = parse_chan_thread_no(tok)
                if parsed_no is None:
                    return {"ok": False, "reason": "invalid_thread_no"}
                no_val = parsed_no
                i += 1
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        if saw_help:
            return {"ok": True, "verb": verb, "args": args, "kind": "R"}
        if board_val is None:
            return {"ok": False, "reason": "missing_board"}
        if no_val is None:
            return {"ok": False, "reason": "missing_thread_no"}
        return {
            "ok": True,
            "verb": verb,
            "args": args,
            "kind": "R",
            "board": board_val,
            "no": no_val,
            "max": max_val,
        }

    # `sparks [--boards a,b] [--max N] [--seed S]`
    boards_list: list[str] | None = None
    max_val = 3
    seed_val: str | None = None
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in ("--help", "-h"):
            saw_help = True
            i += 1
            continue
        if tok == "--boards" or tok.startswith("--boards="):
            raw_boards = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("-") else "")
            if not raw_boards or not raw_boards.strip() or _has_control_or_surrogate(raw_boards) or not raw_boards.isprintable():
                return {"ok": False, "reason": "invalid_boards"}
            parts = [p.strip() for p in raw_boards.split(",")]
            if any(not p for p in parts):
                return {"ok": False, "reason": "invalid_boards"}
            norm_parts: list[str] = []
            for p in parts:
                nb = normalize_chan_board(p)
                if nb is None:
                    return {"ok": False, "reason": "invalid_boards"}
                if nb not in norm_parts:
                    norm_parts.append(nb)
            boards_list = norm_parts
            i += 1 if "=" in tok else 2
            continue
        if tok == "--max" or tok.startswith("--max="):
            raw_max = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("-") else "")
            parsed_max = _strict_bounded_int(raw_max, 1, MAX_SPARKS)
            if parsed_max is None:
                return {"ok": False, "reason": "invalid_max"}
            max_val = parsed_max
            i += 1 if "=" in tok else 2
            continue
        if tok == "--seed" or tok.startswith("--seed="):
            raw_seed = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) and args[i + 1] not in ("--help", "-h") else "")
            if (
                not raw_seed
                or not raw_seed.strip()
                or len(raw_seed) > MAX_SEED_LEN
                or _has_control_or_surrogate(raw_seed)
                or not raw_seed.isprintable()
            ):
                return {"ok": False, "reason": "invalid_seed"}
            seed_val = raw_seed
            i += 1 if "=" in tok else 2
            continue
        return {"ok": False, "reason": "unexpected_argument"}
    return {
        "ok": True,
        "verb": verb,
        "args": args,
        "kind": "R",
        "boards": boards_list,
        "max": max_val,
        "seed": seed_val,
    }


def interpret_chan_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/chan exit codes (0 success, 2 refusal, other error)."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise TypeError("exit_code must be an integer")
    body = stdout_obj if isinstance(stdout_obj, dict) else {}
    if exit_code == 0:
        return {"outcome": "ok", "retry_unchanged": False, "untrusted": bool(body.get("untrusted", True))}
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
