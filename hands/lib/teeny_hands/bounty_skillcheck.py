"""Reference validator for hands/bounty skill metadata and mind exec-fence rules."""

from __future__ import annotations

import math
import os
import re
import shlex
from typing import Any

BOUNTY_CHALLENGE_HOURS = 12

VERB_KINDS: dict[str, str] = {
    "open": "O",
    "link": "O",
    "list": "R",
    "get": "R",
    "announcements": "R",
    "entries": "J",
    "claim": "J",
    "pay": "J",
    "pay-due": "J",
    "pick": "A",
}

ALLOWED_FLAGS = frozenset({"--moltbook", "--status", "--x", "--help"})
BOUNTY_STATUSES = frozenset({"open", "picked", "claimed", "paid", "in_doubt"})
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SHELL_NAMES = frozenset({"sh", "bash", "dash", "zsh", "ksh"})


def classify_bounty_verb(verb: str) -> str:
    """Return the documented verb kind (R, A, J, O) for a hands/bounty verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    key = verb.strip()
    if key not in VERB_KINDS:
        raise ValueError(f"unknown hands/bounty verb: {key!r}")
    return VERB_KINDS[key]


def _normalize_prog(token: str) -> str:
    cleaned = token.strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if cleaned == "hands/bounty" or cleaned.endswith("/hands/bounty"):
        return "hands/bounty"
    return cleaned


def _extract_balanced_parens(text: str, start: int) -> tuple[str, int] | None:
    """Extract inner text of (...) starting right after '(' at `start`."""
    depth = 1
    i = start
    quote: str | None = None
    while i < len(text):
        ch = text[i]
        if quote == "'":
            if ch == "'":
                quote = None
            i += 1
            continue
        if quote == '"':
            if ch == "\\" and i + 1 < len(text):
                i += 2
                continue
            if ch == '"':
                quote = None
            i += 1
            continue
        if ch == "\\":
            if i + 1 >= len(text):
                return None
            i += 2
            continue
        if ch in ("'", '"'):
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return text[start:i], i + 1
        i += 1
    return None


def _split_shell_commands(command: str) -> tuple[list[str], list[str], str | None]:
    """Split top-level shell segments and extract nested subshells/substitutions."""
    segments: list[str] = []
    nested: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(command)
    quote: str | None = None

    while i < n:
        ch = command[i]
        if quote == "'":
            buf.append(ch)
            if ch == "'":
                quote = None
            i += 1
            continue

        if quote == '"':
            if ch == "\\":
                if i + 1 >= n:
                    return [], [], "malformed_shell_quoting"
                buf.append(command[i : i + 2])
                i += 2
                continue
            if ch == "$" and i + 1 < n and command[i + 1] == "(":
                if i + 2 < n and command[i + 2] == "(":
                    return [], [], "unsupported_shell_syntax"
                extracted = _extract_balanced_parens(command, i + 2)
                if extracted is None:
                    return [], [], "malformed_shell_quoting"
                inner, next_i = extracted
                nested.append(inner)
                buf.append("__SUB__")
                i = next_i
                continue
            if ch == "`":
                end = command.find("`", i + 1)
                if end == -1:
                    return [], [], "malformed_shell_quoting"
                nested.append(command[i + 1 : end])
                buf.append("__SUB__")
                i = end + 1
                continue
            buf.append(ch)
            if ch == '"':
                quote = None
            i += 1
            continue

        if ch == "\\":
            if i + 1 >= n:
                return [], [], "malformed_shell_quoting"
            buf.append(command[i : i + 2])
            i += 2
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "#":
            if not buf or buf[-1].isspace():
                while i < n and command[i] != "\n":
                    i += 1
                continue
        if ch == "$" and i + 1 < n and command[i + 1] == "(":
            if i + 2 < n and command[i + 2] == "(":
                return [], [], "unsupported_shell_syntax"
            extracted = _extract_balanced_parens(command, i + 2)
            if extracted is None:
                return [], [], "malformed_shell_quoting"
            inner, next_i = extracted
            nested.append(inner)
            buf.append(" __SUB__ ")
            i = next_i
            continue
        if ch in ("<", ">") and i + 1 < n and command[i + 1] == "(":
            extracted = _extract_balanced_parens(command, i + 2)
            if extracted is None:
                return [], [], "malformed_shell_quoting"
            inner, next_i = extracted
            nested.append(inner)
            buf.append(" __SUB__ ")
            i = next_i
            continue
        if ch == "`":
            end = command.find("`", i + 1)
            if end == -1:
                return [], [], "malformed_shell_quoting"
            nested.append(command[i + 1 : end])
            buf.append(" __SUB__ ")
            i = end + 1
            continue
        if ch == "(":
            extracted = _extract_balanced_parens(command, i + 1)
            if extracted is None:
                return [], [], "malformed_shell_quoting"
            inner, next_i = extracted
            nested.append(inner)
            i = next_i
            continue
        if ch in (")", "{", "}"):
            return [], [], "unsupported_shell_syntax"
        if ch in ("<", ">"):
            if command[i : i + 2] in ("<<", "<>", ">|", ">>", ">&", "<&"):
                if command[i : i + 2] == "<<":
                    return [], [], "unsupported_shell_syntax"
                i += 2
                continue
            i += 1
            continue
        if ch in (";", "\n"):
            segments.append("".join(buf))
            buf = []
            i += 1
            continue
        if ch == "|":
            segments.append("".join(buf))
            buf = []
            i += 2 if (i + 1 < n and command[i + 1] in ("|", "&")) else 1
            continue
        if ch == "&":
            if i + 1 < n and command[i + 1] == ">":
                i += 2
                continue
            segments.append("".join(buf))
            buf = []
            i += 2 if (i + 1 < n and command[i + 1] == "&") else 1
            continue

        buf.append(ch)
        i += 1

    if quote is not None:
        return [], [], "malformed_shell_quoting"
    segments.append("".join(buf))
    return segments, nested, None


def _check_tokens(tokens: list[str], *, saw_env: bool = False, depth: int = 0) -> dict[str, Any] | None:
    if depth > 8:
        return {"allowed": False, "reason": "unsupported_shell_syntax"}
    idx = 0
    while idx < len(tokens) and _ENV_ASSIGN_RE.match(tokens[idx]):
        saw_env = True
        idx += 1
    if idx >= len(tokens):
        return None

    prog = _normalize_prog(tokens[idx])
    if prog == "hands/bounty":
        return {
            "allowed": False,
            "reason": "env_prefix_forbidden" if saw_env else "exec_fence_blocked",
            "hand": "hands/bounty",
        }

    base = os.path.basename(prog)
    rest = tokens[idx + 1 :]

    if base == "env":
        j = 0
        env_modified = saw_env
        while j < len(rest):
            tok = rest[j]
            if tok == "--":
                j += 1
                break
            if _ENV_ASSIGN_RE.match(tok):
                env_modified = True
                j += 1
                continue
            if tok in ("-i", "-0", "--ignore-environment", "--null"):
                env_modified = env_modified or tok in ("-i", "--ignore-environment")
                j += 1
                continue
            if tok in ("-u", "--unset", "-C", "--chdir"):
                if j + 1 >= len(rest):
                    return {"allowed": False, "reason": "unsupported_shell_syntax"}
                env_modified = env_modified or tok in ("-u", "--unset")
                j += 2
                continue
            if tok.startswith(("--unset=", "--chdir=")):
                env_modified = env_modified or tok.startswith("--unset=")
                j += 1
                continue
            if tok == "-S" or tok.startswith("--split-string"):
                return {"allowed": False, "reason": "unsupported_shell_syntax"}
            if tok.startswith("-"):
                return {"allowed": False, "reason": "unsupported_shell_syntax"}
            break
        return _check_tokens(rest[j:], saw_env=env_modified, depth=depth + 1)

    if base == "command":
        j = 0
        lookup_only = False
        while j < len(rest):
            tok = rest[j]
            if tok == "--":
                j += 1
                break
            if tok.startswith("-") and len(tok) > 1:
                flags = tok[1:]
                if any(c not in "pvV" for c in flags):
                    return {"allowed": False, "reason": "unsupported_shell_syntax"}
                if "v" in flags or "V" in flags:
                    lookup_only = True
                j += 1
                continue
            break
        return None if lookup_only else _check_tokens(rest[j:], saw_env=saw_env, depth=depth + 1)

    if base == "nice":
        j = 0
        while j < len(rest):
            tok = rest[j]
            if tok == "--":
                j += 1
                break
            if tok in ("-n", "--adjustment"):
                if j + 1 >= len(rest):
                    return {"allowed": False, "reason": "unsupported_shell_syntax"}
                j += 2
                continue
            if tok.startswith("--adjustment=") or re.fullmatch(r"-[+-]?\d+", tok):
                j += 1
                continue
            if tok.startswith("-"):
                return {"allowed": False, "reason": "unsupported_shell_syntax"}
            break
        return _check_tokens(rest[j:], saw_env=saw_env, depth=depth + 1)

    if base == "exec":
        j = 0
        while j < len(rest):
            tok = rest[j]
            if tok == "--":
                j += 1
                break
            if tok in ("-c", "-l"):
                j += 1
                continue
            if tok == "-a":
                if j + 1 >= len(rest):
                    return {"allowed": False, "reason": "unsupported_shell_syntax"}
                j += 2
                continue
            if tok.startswith("-"):
                return {"allowed": False, "reason": "unsupported_shell_syntax"}
            break
        return _check_tokens(rest[j:], saw_env=saw_env, depth=depth + 1)

    if base in ("nohup", "time"):
        j = 0
        while j < len(rest) and rest[j] == "-p" and base == "time":
            j += 1
        if j < len(rest) and rest[j] == "--":
            j += 1
        elif j < len(rest) and rest[j].startswith("-"):
            return {"allowed": False, "reason": "unsupported_shell_syntax"}
        return _check_tokens(rest[j:], saw_env=saw_env, depth=depth + 1)

    if base == "stdbuf":
        j = 0
        while j < len(rest):
            tok = rest[j]
            if tok == "--":
                j += 1
                break
            if tok in ("-i", "-o", "-e"):
                if j + 1 >= len(rest):
                    return {"allowed": False, "reason": "unsupported_shell_syntax"}
                j += 2
                continue
            if re.match(r"^-[ioe].+", tok) or tok.startswith(("--input=", "--output=", "--error=")):
                j += 1
                continue
            if tok.startswith("-"):
                return {"allowed": False, "reason": "unsupported_shell_syntax"}
            break
        return _check_tokens(rest[j:], saw_env=saw_env, depth=depth + 1)

    if base == "eval":
        inner = " ".join(rest)
        if not inner.strip():
            return None
        res = _check_command(inner, depth=depth + 1)
        return res if not res["allowed"] else None

    if base in _SHELL_NAMES:
        j = 0
        while j < len(rest):
            tok = rest[j]
            if tok == "--":
                j += 1
                break
            if tok in ("-o", "+o"):
                if j + 1 >= len(rest):
                    return {"allowed": False, "reason": "unsupported_shell_syntax"}
                j += 2
                continue
            if tok.startswith("-") and len(tok) > 1 and not tok.startswith("--"):
                flags = tok[1:]
                if "c" in flags:
                    if j + 1 >= len(rest):
                        return {"allowed": False, "reason": "unsupported_shell_syntax"}
                    res = _check_command(rest[j + 1], depth=depth + 1)
                    return res if not res["allowed"] else None
                j += 1
                continue
            if tok.startswith("+") and len(tok) > 1:
                j += 1
                continue
            if tok.startswith("--"):
                return {"allowed": False, "reason": "unsupported_shell_syntax"}
            break
        if j < len(rest) and _normalize_prog(rest[j]) == "hands/bounty":
            return {
                "allowed": False,
                "reason": "env_prefix_forbidden" if saw_env else "exec_fence_blocked",
                "hand": "hands/bounty",
            }
        return {"allowed": False, "reason": "unsupported_shell_syntax"}

    if base in ("xargs", "find", "parallel", "sudo", "timeout"):
        for arg in rest:
            if _normalize_prog(arg) == "hands/bounty":
                return {
                    "allowed": False,
                    "reason": "env_prefix_forbidden" if saw_env else "exec_fence_blocked",
                    "hand": "hands/bounty",
                }
        return {"allowed": False, "reason": "unsupported_shell_syntax"}

    return None


def _check_command(command: str, *, depth: int = 0) -> dict[str, Any]:
    if depth > 8:
        return {"allowed": False, "reason": "unsupported_shell_syntax"}
    if not isinstance(command, str) or not command.strip():
        return {"allowed": False, "reason": "empty_command"}

    segments, nested, err = _split_shell_commands(command)
    if err is not None:
        return {"allowed": False, "reason": err}

    for sub in nested:
        if not sub.strip():
            continue
        res = _check_command(sub, depth=depth + 1)
        if not res["allowed"]:
            return res

    for segment in segments:
        seg = segment.strip()
        if not seg:
            continue
        try:
            tokens = shlex.split(seg, posix=True)
        except ValueError:
            return {"allowed": False, "reason": "malformed_shell_quoting"}
        verdict = _check_tokens(tokens, depth=depth)
        if verdict is not None:
            return verdict

    return {"allowed": True, "reason": "not_bounty_hand"}


def check_mind_bounty_command(command: str) -> dict[str, Any]:
    """Check a candidate shell command against the hands/bounty mind exec fence."""
    return _check_command(command, depth=0)


def _parse_numeric_id(value: Any) -> tuple[int | None, str | None]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, "missing"
    if isinstance(value, (bool, float)) or not isinstance(value, (int, str)):
        return None, "invalid"
    try:
        parsed = int(value.strip(), 10) if isinstance(value, str) else int(value)
    except ValueError:
        return None, "invalid"
    if parsed <= 0:
        return None, "invalid"
    return parsed, None


def _tag_pattern(bounty_id: int) -> re.Pattern[str]:
    return re.compile(r"\bbounty\s*#" + str(int(bounty_id)) + r"(?!\d)", re.IGNORECASE)


def validate_pick_payload(
    payload: Any,
    *,
    past_deadline: bool = True,
    entry_late: bool = False,
    entry_held: bool = False,
    entry_is_teeny: bool = False,
) -> dict[str, Any]:
    """Validate a reference hands/bounty pick JSON payload and eligibility flags."""
    errors: list[str] = []
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}

    bounty_id, bounty_err = _parse_numeric_id(payload.get("bounty_id"))
    if bounty_err == "missing":
        errors.append("missing_bounty_id")
    elif bounty_err == "invalid":
        errors.append("invalid_bounty_id")

    _, entry_err = _parse_numeric_id(payload.get("entry_id"))
    if entry_err == "missing":
        errors.append("missing_entry_id")
    elif entry_err == "invalid":
        errors.append("invalid_entry_id")

    reasons = payload.get("reasons")
    if reasons is None:
        errors.append("missing_reasons")
    else:
        if isinstance(reasons, list):
            reasons_text: Any = "; ".join(str(r) for r in reasons)
        else:
            reasons_text = reasons
        if not isinstance(reasons_text, str):
            errors.append("invalid_reasons")
        elif not reasons_text.strip():
            errors.append("missing_reasons")
        elif len(reasons_text.strip()) > 1000:
            errors.append("invalid_reasons")

    text = payload.get("text")
    if text is None or (isinstance(text, str) and not text.strip()):
        errors.append("missing_text")
    elif not isinstance(text, str):
        errors.append("invalid_text")
    elif bounty_id is not None and not _tag_pattern(bounty_id).search(text):
        errors.append("missing_bounty_tag")

    if not past_deadline:
        errors.append("before_deadline")
    if entry_late:
        errors.append("entry_late")
    if entry_held:
        errors.append("entry_held")
    if entry_is_teeny:
        errors.append("entry_belongs_to_teeny")

    if "prize_usdc" in payload:
        prize = payload["prize_usdc"]
        if isinstance(prize, bool) or not isinstance(prize, (int, float)):
            errors.append("invalid_prize_usdc")
        elif isinstance(prize, float) and (not math.isfinite(prize) or prize <= 0):
            errors.append("invalid_prize_usdc")
        elif isinstance(prize, int) and prize <= 0:
            errors.append("invalid_prize_usdc")

    return {"ok": not errors, "errors": errors}


def interpret_bounty_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/bounty exit codes (0 success, 2 refusal, other error)."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise TypeError("exit_code must be an integer")
    data = stdout_obj if isinstance(stdout_obj, dict) else {}
    if exit_code == 0:
        return {"outcome": "ok", "retry_unchanged": False, "rule": None, "reason": None}
    if exit_code == 2:
        refused_text = data.get("refused") if isinstance(data.get("refused"), str) else data.get("reason")
        return {
            "outcome": "refused",
            "retry_unchanged": False,
            "rule": data.get("rule") if isinstance(data.get("rule"), str) else None,
            "reason": refused_text if isinstance(refused_text, str) else None,
        }
    return {"outcome": "error", "retry_unchanged": False, "rule": None, "reason": data.get("error")}
