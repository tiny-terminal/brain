"""Validator for hands/telegram verb kinds, mind job-fence guard, and send payloads."""

from __future__ import annotations

import re
import shlex
from typing import Any

TELEGRAM_STATUSES = ("offered", "held", "skipped", "seen", "replied")
MIN_INGEST_MAX = 1
MAX_INGEST_MAX = 100
MAX_TELEGRAM_TEXT_UTF16 = 4096

VERB_KINDS: dict[str, str] = {
    "whoami": "R",
    "chats": "R",
    "ingest": "J",
    "queue": "J",
    "send": "A",
}

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(
    r"^--(?:api[-_]?key|bot[-_]?token|secret|token|password|private[-_]?key)(?:=|$)",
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


def _parse_int_str(raw: str) -> int | None:
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 64:
        return None
    try:
        return int(raw.strip(), 10)
    except ValueError:
        return None


def _parse_body_int(value: Any, *, required: bool) -> tuple[bool, int | None]:
    if value in (None, "") and not required:
        return True, None
    if isinstance(value, bool):
        return False, None
    if isinstance(value, int):
        return True, value
    if isinstance(value, str) and value.lstrip("-").isdigit():
        return True, int(value, 10)
    return False, None


def classify_telegram_verb(verb: str) -> str:
    """Return the documented verb kind (R, J, A) for a hands/telegram verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    if verb not in VERB_KINDS:
        raise ValueError(f"unknown hands/telegram verb: {verb!r}")
    return VERB_KINDS[verb]


def validate_telegram_command(command: str, *, caller: str = "mind") -> dict[str, Any]:
    """Validate a shell invocation of hands/telegram from the repository root."""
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
    if tokens[0] != "hands/telegram":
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
    if kind == "J" and caller == "mind":
        return {"ok": False, "reason": "job_only_verb", "verb": verb}

    saw_help = False
    if verb in ("whoami", "chats", "send"):
        for tok in args:
            if tok in ("--help", "-h"):
                saw_help = True
                continue
            return {"ok": False, "reason": "body_must_use_stdin" if verb == "send" else "unexpected_argument"}
        return {
            "ok": True,
            "verb": verb,
            "args": args,
            "kind": "R" if saw_help else kind,
            "takes_body": False if saw_help else (verb == "send"),
        }

    if verb == "ingest":
        max_val = 100
        i = 0
        while i < len(args):
            tok = args[i]
            if tok in ("--help", "-h"):
                saw_help = True
                i += 1
                continue
            if tok == "--max" or tok.startswith("--max="):
                if "=" in tok:
                    raw_max = tok.split("=", 1)[1]
                    step = 1
                else:
                    if i + 1 >= len(args) or args[i + 1] in ("--help", "-h"):
                        return {"ok": False, "reason": "invalid_max"}
                    raw_max = args[i + 1]
                    step = 2
                parsed = _parse_int_str(raw_max)
                if parsed is None or not (MIN_INGEST_MAX <= parsed <= MAX_INGEST_MAX):
                    return {"ok": False, "reason": "invalid_max"}
                max_val = parsed
                i += step
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        return {
            "ok": True,
            "verb": verb,
            "args": args,
            "kind": "R" if saw_help else kind,
            "max": max_val,
            "takes_body": False,
        }

    # `queue [--status S]`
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
            if raw_status not in TELEGRAM_STATUSES:
                return {"ok": False, "reason": "invalid_status"}
            status_val = raw_status
            i += step
            continue
        return {"ok": False, "reason": "unexpected_argument"}
    return {
        "ok": True,
        "verb": verb,
        "args": args,
        "kind": "R" if saw_help else kind,
        "status": status_val,
        "takes_body": False,
    }


def validate_telegram_send_payload(payload: Any) -> dict[str, Any]:
    """Validate stdin JSON payload `{chat_id, text, reply_to?}` for `hands/telegram send`."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if set(payload) - {"chat_id", "text", "reply_to"}:
        errors.append("unknown_fields")
    ok_chat, _ = _parse_body_int(payload.get("chat_id"), required=True)
    if not ok_chat:
        errors.append("invalid_chat_id")
    ok_reply, _ = _parse_body_int(payload.get("reply_to"), required=False)
    if not ok_reply:
        errors.append("invalid_reply_to")
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        errors.append("invalid_text")
    elif len(text.encode("utf-16-le")) // 2 > MAX_TELEGRAM_TEXT_UTF16:
        errors.append("text_too_long")
    return {"ok": not errors, "errors": errors}


def interpret_telegram_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/telegram exit codes (0 success, 2 refusal, other error)."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise TypeError("exit_code must be an integer")
    body = stdout_obj if isinstance(stdout_obj, dict) else {}
    if exit_code == 0:
        return {
            "outcome": "ok",
            "retry_unchanged": False,
            "dry_run": bool(body.get("dry_run")),
            "rule": None,
            "reason": None,
        }
    if exit_code == 2:
        msg = body.get("refused") if isinstance(body.get("refused"), str) else body.get("reason")
        return {
            "outcome": "refused",
            "retry_unchanged": False,
            "dry_run": False,
            "rule": body.get("rule") if isinstance(body.get("rule"), str) else None,
            "reason": msg if isinstance(msg, str) else None,
        }
    return {
        "outcome": "error",
        "retry_unchanged": False,
        "dry_run": False,
        "rule": None,
        "reason": body.get("error") if isinstance(body.get("error"), str) else None,
    }
