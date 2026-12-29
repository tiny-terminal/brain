"""Verb-kind classifier, batch-claim CLI validator, and payload checkers for hands/stimuli."""

from __future__ import annotations

import json
import math
import re
import shlex
import time
from typing import Any

STIMULI_SURFACES = (
    "x",
    "moltbook",
    "reddit",
    "gh",
    "mail",
    "telegram",
    "builder",
    "operator",
    "nudge",
    "hand",
    "self",
    "world",
    "health",
    "wallet",
    "hn",
    "host",
    "studio",
    "rent",
)
STIMULI_STATUSES = ("pending", "taken", "done", "filed")
FILED_SURFACES = ("studio",)
REF_SURFACES = ("x", "moltbook", "reddit", "mail", "telegram", "gh", "hn")
MAX_TEXT_CHARS = 4000
NUDGE_TEXT_CHARS = 16_000
TAKEN_TIMEOUT_SECS = 3600
MAX_FOLLOW_UP_DAYS = 90
MAX_FOLLOW_UP_SECS = 90 * 86400

TAKE_MAX_RANGE = (1, 200)
TAKE_CHARS_RANGE = (500, 200_000)
RECENT_MAX_RANGE = (1, 500)
RECENT_CHARS_RANGE = (50, 16_000)

VERB_KINDS: dict[str, str] = {
    "add": "A",
    "take": "R",
    "settle": "A",
    "release": "A",
    "counts": "R",
    "recent": "R",
    "close": "A",
    "follow-up": "A",
    "drop-follow-up": "A",
    "due": "A",
    "follow-ups": "R",
}

_STDIN_BODY_VERBS = frozenset({"add", "close", "follow-up", "drop-follow-up"})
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


def _parse_bounded_int(raw: str, low: int, high: int) -> int | None:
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


def normalize_stimulus_bare_ref(ref: str) -> str:
    """Strip known `surface:` prefixes matching `teeny_hands.stimuli.bare_ref()`."""
    if not isinstance(ref, str):
        raise TypeError("ref must be a string")
    trimmed = ref.strip()
    head, sep, rest = trimmed.partition(":")
    if sep and head.strip().lower() in REF_SURFACES and rest.strip():
        return rest.strip()
    return trimmed


def classify_stimuli_verb(verb: str) -> str:
    """Return the documented verb kind (`A` or `R`) for a `hands/stimuli` verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    if verb not in VERB_KINDS:
        raise ValueError(f"unknown hands/stimuli verb: {verb!r}")
    return VERB_KINDS[verb]


def validate_stimuli_command(command: str) -> dict[str, Any]:
    """Validate a shell invocation of `hands/stimuli` from the repository root."""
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
    if tokens[0] != "hands/stimuli":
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
        return {"ok": True, "verb": verb, "args": args, "kind": "R", "takes_body": False}
    if verb not in VERB_KINDS:
        return {"ok": False, "reason": "unknown_verb"}
    kind = VERB_KINDS[verb]

    saw_help = False
    if verb in _STDIN_BODY_VERBS or verb in ("counts", "due", "follow-ups"):
        takes_body = verb in _STDIN_BODY_VERBS
        for tok in args:
            if tok in ("--help", "-h"):
                saw_help = True
                continue
            return {"ok": False, "reason": "body_must_use_stdin" if takes_body else "unexpected_argument"}
        return {
            "ok": True,
            "verb": verb,
            "args": args,
            "kind": "R" if saw_help else kind,
            "takes_body": False if saw_help else takes_body,
        }

    if verb in ("settle", "release"):
        tick_val: str | None = None
        for tok in args:
            if tok in ("--help", "-h"):
                saw_help = True
                continue
            if not tok.startswith("-") and tick_val is None:
                if not tok:
                    return {"ok": False, "reason": "invalid_tick"}
                tick_val = tok
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        if saw_help:
            return {"ok": True, "verb": verb, "args": args, "kind": "R", "takes_body": False}
        if tick_val is None:
            return {"ok": False, "reason": "missing_tick"}
        return {
            "ok": True,
            "verb": verb,
            "args": args,
            "kind": "A",
            "tick": tick_val,
            "takes_body": False,
        }

    # `take [--max N] [--chars N]` or `recent [--max N] [--chars N]`
    max_range = TAKE_MAX_RANGE if verb == "take" else RECENT_MAX_RANGE
    chars_range = TAKE_CHARS_RANGE if verb == "take" else RECENT_CHARS_RANGE
    max_val = 20 if verb == "take" else 50
    chars_val: int | None = 30_000 if verb == "take" else None
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in ("--help", "-h"):
            saw_help = True
            i += 1
            continue
        if tok == "--max" or tok.startswith("--max="):
            raw_m = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) else "")
            parsed_m = _parse_bounded_int(raw_m, *max_range)
            if parsed_m is None:
                return {"ok": False, "reason": "invalid_max"}
            max_val = parsed_m
            i += 1 if "=" in tok else 2
            continue
        if tok == "--chars" or tok.startswith("--chars="):
            raw_c = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) else "")
            parsed_c = _parse_bounded_int(raw_c, *chars_range)
            if parsed_c is None:
                return {"ok": False, "reason": "invalid_chars"}
            chars_val = parsed_c
            i += 1 if "=" in tok else 2
            continue
        return {"ok": False, "reason": "unexpected_argument"}
    return {
        "ok": True,
        "verb": verb,
        "args": args,
        "kind": "R",
        "max": max_val,
        "chars": chars_val,
        "claims_batch": False if saw_help else (verb == "take"),
        "takes_body": False,
    }


def validate_stimuli_add_payload(payload: Any) -> dict[str, Any]:
    """Validate `{surface, kind, ref, text, who?, payload?}` matching `stimuli_cli._add()` and `stimuli.add()`."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if set(payload) - {"surface", "kind", "ref", "text", "who", "payload"}:
        errors.append("unknown_fields")
    if payload.get("surface") not in STIMULI_SURFACES:
        errors.append("invalid_surface")
    if not isinstance(payload.get("kind"), str) or not payload["kind"].strip():
        errors.append("invalid_kind")
    if not isinstance(payload.get("ref"), str) or not payload["ref"].strip():
        errors.append("invalid_ref")
    if not isinstance(payload.get("text"), str) or not payload["text"].strip():
        errors.append("invalid_text")
    who = payload.get("who")
    if who is not None and not isinstance(who, str):
        errors.append("invalid_who")
    inner = payload.get("payload")
    if inner is not None:
        if not isinstance(inner, dict):
            errors.append("invalid_payload")
        else:
            try:
                json.dumps(inner, ensure_ascii=False).encode("utf-8")
            except (TypeError, ValueError, RecursionError, UnicodeEncodeError):
                errors.append("invalid_payload")
    return {"ok": not errors, "errors": errors}


def validate_stimuli_close_payload(payload: Any) -> dict[str, Any]:
    """Validate `{surface, ref}` stdin payload for `hands/stimuli close`."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if set(payload) - {"surface", "ref"}:
        errors.append("unknown_fields")
    if payload.get("surface") not in STIMULI_SURFACES:
        errors.append("invalid_surface")
    ref = payload.get("ref")
    if not isinstance(ref, str) or not ref:
        errors.append("invalid_ref")
    return {"ok": not errors, "errors": errors}


def validate_stimuli_follow_up_payload(payload: Any, *, now: float | None = None) -> dict[str, Any]:
    """Validate `{about, in_hours | due_at, ref?}` matching `stimuli_cli._follow_up()` and `stimuli.follow_up()`."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if set(payload) - {"about", "in_hours", "due_at", "ref"}:
        errors.append("unknown_fields")
    about = payload.get("about")
    if not isinstance(about, str) or not about.strip():
        errors.append("invalid_about")
    ref = payload.get("ref")
    if ref is not None and not isinstance(ref, str):
        errors.append("invalid_ref")

    ref_now = time.time() if now is None else float(now)
    if "due_at" in payload and payload["due_at"] is not None:
        due_at = payload["due_at"]
        if (
            isinstance(due_at, bool)
            or not isinstance(due_at, (int, float))
            or not math.isfinite(float(due_at))
            or not (0.0 < float(due_at) - ref_now <= MAX_FOLLOW_UP_SECS)
        ):
            errors.append("invalid_due")
    elif "in_hours" in payload and payload["in_hours"] is not None:
        hours = payload["in_hours"]
        if (
            isinstance(hours, bool)
            or not isinstance(hours, (int, float))
            or not math.isfinite(float(hours))
            or not (0.0 < float(hours) * 3600.0 <= MAX_FOLLOW_UP_SECS)
        ):
            errors.append("invalid_due")
    else:
        errors.append("missing_due")
    return {"ok": not errors, "errors": errors}


def validate_stimuli_drop_follow_up_payload(payload: Any) -> dict[str, Any]:
    """Validate `{id | ref}` stdin payload for `hands/stimuli drop-follow-up`."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if set(payload) - {"id", "ref"}:
        errors.append("unknown_fields")
    fid = payload.get("id")
    ref = payload.get("ref")
    has_valid_id = False
    if fid is not None:
        if isinstance(fid, bool) or not isinstance(fid, int) or fid < 1:
            errors.append("invalid_id")
        else:
            has_valid_id = True
    has_valid_ref = False
    if ref is not None:
        if not isinstance(ref, str):
            errors.append("invalid_ref")
        elif ref.strip():
            has_valid_ref = True
    if not has_valid_id and not has_valid_ref and "invalid_id" not in errors and "invalid_ref" not in errors:
        errors.append("missing_id_or_ref")
    return {"ok": not errors, "errors": errors}


def interpret_stimuli_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret `hands/stimuli` exit codes (0 success, 2 refusal, other error)."""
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
