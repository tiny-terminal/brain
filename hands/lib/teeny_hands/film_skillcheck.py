"""Validator for hands/film verb kinds, mind command fences, and make/status payloads."""

from __future__ import annotations

import re
import shlex
from typing import Any

FILM_STEPS = ("narration", "score", "effects", "plates", "clips", "cut")
FILM_STATUSES = frozenset({"claimed", *FILM_STEPS, "done", "failed"})
MIN_FILM_BEATS = 3
MAX_FILM_BEATS = 8

VERB_KINDS: dict[str, str] = {
    "due": "R",
    "status": "R",
    "make": "A",
    "run": "A",
}

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(
    r"^--(?:api[-_]?key|secret|token|password|private[-_]?key|surplus[-_]?key)(?:=|$)",
    re.IGNORECASE,
)
_ASCII_POSITIVE_INT_RE = re.compile(r"^[1-9][0-9]{0,11}$")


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


def classify_film_verb(verb: str) -> str:
    """Return the verb kind (R or A) for a hands/film verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    key = verb.strip()
    if key not in VERB_KINDS:
        raise ValueError(f"unknown hands/film verb: {key!r}")
    return VERB_KINDS[key]


def validate_film_command(command: str) -> dict[str, Any]:
    """Validate a shell invocation of hands/film from the repository root."""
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
    if tokens[0] != "hands/film":
        return {"ok": False, "reason": "must_run_from_repo_root"}
    for arg in tokens[1:]:
        if _SECRET_FLAG_RE.match(arg):
            return {"ok": False, "reason": "secret_argument_forbidden"}
    if len(tokens) < 2 or not tokens[1].strip():
        return {"ok": False, "reason": "missing_verb"}
    verb = tokens[1].strip()
    args = tokens[2:]
    if verb in ("--help", "-h"):
        return {"ok": True, "verb": verb, "args": args, "kind": "R"}
    if verb not in VERB_KINDS:
        return {"ok": False, "reason": "unknown_verb"}
    kind = VERB_KINDS[verb]
    if any(a in ("--help", "-h") for a in args):
        return {"ok": True, "verb": verb, "args": args, "kind": "R"}

    if verb in ("due", "make"):
        if args:
            return {"ok": False, "reason": "unexpected_argument"}
        return {"ok": True, "verb": verb, "args": args, "kind": kind, "takes_body": verb == "make"}

    # `run ID` and `status ID` take exactly one positive integer film id
    if len(args) != 1 or not _ASCII_POSITIVE_INT_RE.match(args[0]):
        return {"ok": False, "reason": "invalid_film_id"}
    film_id = int(args[0], 10)
    if film_id > 10**9:
        return {"ok": False, "reason": "invalid_film_id"}
    return {"ok": True, "verb": verb, "args": args, "kind": kind, "film_id": film_id, "takes_body": False}


def validate_film_make_payload(payload: Any) -> dict[str, Any]:
    """Validate the stdin JSON payload `{film, story}` accepted by `hands/film make`."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if set(payload) - {"film", "story"}:
        errors.append("unknown_fields")
    film = payload.get("film")
    if not isinstance(film, dict):
        errors.append("invalid_film_object")
    else:
        beats = film.get("beats")
        if (
            not isinstance(beats, list)
            or not (MIN_FILM_BEATS <= len(beats) <= MAX_FILM_BEATS)
            or not all(isinstance(b, dict) for b in beats)
        ):
            errors.append("invalid_film_beats")
    story = payload.get("story")
    if story is not None and not isinstance(story, (dict, str)):
        errors.append("invalid_story")
    elif isinstance(story, str) and not story.strip():
        errors.append("invalid_story")
    return {"ok": not errors, "errors": errors}


def interpret_film_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/film exit codes (0 success, 2 rule/cap/guard refusal, other error)."""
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
    return {
        "outcome": "error",
        "retry_unchanged": False,
        "rule": None,
        "reason": body.get("error") if isinstance(body.get("error"), str) else None,
    }
