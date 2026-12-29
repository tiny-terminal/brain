"""Reference verb classifier, mind exec-fence guard, and payload validators for hands/deliveries."""

from __future__ import annotations

import re
import shlex
from typing import Any

DELIVERY_STATUSES = ("asking", "sealed", "cancelled", "purged")
MAX_FOR_CHARS = 200
ASK_HOURS = 72
DELIVERY_PLACEHOLDER_RE = re.compile(r"\{\{delivery:(\d{1,9})\}\}")

VERB_KINDS: dict[str, str] = {
    "open": "A",
    "link": "A",
    "cancel": "A",
    "list": "R",
    "purge": "J",
}

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(
    r"^--(?:api[-_]?key|deliveries[-_]?key|secret|token|password|private[-_]?key)(?:=|$)",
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


def _parse_positive_id(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 1 else None
    if isinstance(value, str):
        text = value.strip()
        if not text or len(text) > 32 or not text.isascii() or not text.isdigit():
            return None
        parsed = int(text, 10)
        return parsed if parsed >= 1 else None
    return None


def classify_deliveries_verb(verb: str) -> str:
    """Return the documented verb kind (A, R, J) for a hands/deliveries verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    if verb not in VERB_KINDS:
        raise ValueError(f"unknown hands/deliveries verb: {verb!r}")
    return VERB_KINDS[verb]


def validate_deliveries_command(command: str, *, caller: str = "mind") -> dict[str, Any]:
    """Validate a shell invocation of hands/deliveries against the mind exec fence and CLI flags."""
    if caller not in ("mind", "job", "operator"):
        raise ValueError(f"unknown caller: {caller!r}")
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
    if tokens[0] != "hands/deliveries":
        return {"ok": False, "reason": "must_run_from_repo_root"}
    for arg in tokens[1:]:
        if _SECRET_FLAG_RE.match(arg):
            return {"ok": False, "reason": "secret_argument_forbidden"}
    if caller == "mind":
        return {"ok": False, "reason": "exec_denied_hand"}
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
    if verb in ("open", "link", "cancel", "purge"):
        for tok in args:
            if tok in ("--help", "-h"):
                saw_help = True
                continue
            return {
                "ok": False,
                "reason": "body_must_use_stdin" if verb in ("open", "link", "cancel") else "unexpected_argument",
            }
        return {
            "ok": True,
            "verb": verb,
            "args": args,
            "kind": "R" if saw_help else kind,
            "takes_body": False if saw_help else (verb in ("open", "link", "cancel")),
        }

    # `list [--status S]`
    status_val: str | None = None
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in ("--help", "-h"):
            saw_help = True
            i += 1
            continue
        if tok == "--status" or tok.startswith("--status="):
            if "=" in tok:
                raw_status = tok.split("=", 1)[1]
                step = 1
            else:
                if i + 1 >= len(args) or args[i + 1].startswith("-"):
                    return {"ok": False, "reason": "invalid_status"}
                raw_status = args[i + 1]
                step = 2
            if raw_status not in DELIVERY_STATUSES:
                return {"ok": False, "reason": "invalid_status"}
            status_val = raw_status
            i += step
            continue
        return {"ok": False, "reason": "unexpected_argument"}
    return {
        "ok": True,
        "verb": verb,
        "args": args,
        "kind": "R",
        "status": status_val,
        "takes_body": False,
    }


def validate_delivery_open_payload(payload: Any) -> dict[str, Any]:
    """Validate `{conversation_id, for}` stdin payload for `hands/deliveries open`."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if set(payload) - {"conversation_id", "for"}:
        errors.append("unknown_fields")
    raw_cid = payload.get("conversation_id")
    if not isinstance(raw_cid, str) or not raw_cid.strip().replace(":", "-"):
        errors.append("invalid_conversation_id")
    raw_for = payload.get("for")
    if not isinstance(raw_for, str) or not raw_for.strip():
        errors.append("invalid_for")
    elif len(raw_for.strip()) > MAX_FOR_CHARS:
        errors.append("for_too_long")
    return {"ok": not errors, "errors": errors}


def validate_delivery_link_payload(payload: Any) -> dict[str, Any]:
    """Validate `{delivery, job}` stdin payload for `hands/deliveries link`."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if set(payload) - {"delivery", "job"}:
        errors.append("unknown_fields")
    if _parse_positive_id(payload.get("delivery")) is None:
        errors.append("invalid_delivery_id")
    if _parse_positive_id(payload.get("job")) is None:
        errors.append("invalid_job_id")
    return {"ok": not errors, "errors": errors}


def validate_delivery_cancel_payload(payload: Any) -> dict[str, Any]:
    """Validate `{delivery}` stdin payload for `hands/deliveries cancel`."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if set(payload) - {"delivery"}:
        errors.append("unknown_fields")
    if _parse_positive_id(payload.get("delivery")) is None:
        errors.append("invalid_delivery_id")
    return {"ok": not errors, "errors": errors}


def interpret_deliveries_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/deliveries exit codes (0 success, 2 refusal, other error)."""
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
