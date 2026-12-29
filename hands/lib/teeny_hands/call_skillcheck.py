"""Verb-kind classifier, CLI command guard, and proxy request validator for hands/call."""

from __future__ import annotations

import json
import math
import re
import shlex
from typing import Any

CALL_FIELDS = ("service", "method", "path", "query", "body")
CALL_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
MAX_PATH = 300
MAX_PAIRS = 30
MAX_VALUE = 500
MAX_BODY = 32 * 1024
MAX_STRING = 20_000
MAX_ANSWER = 256 * 1024
MAX_READS_PER_DAY = 5000
MAX_WRITES_PER_DAY = 500

FIELD_NAME_RE = re.compile(r"[A-Za-z0-9_.\[\]-]{1,64}")
SERVICE_NAME_RE = re.compile(r"[a-z][a-z0-9-]{0,30}")
PATH_FORBIDDEN = ("..", "//", "\\", "@", "?", "#", "%")

VERB_KINDS: dict[str, str] = {
    "send": "A",
}

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(
    r"^--(?:api[-_]?key|bearer|secret|token|password|private[-_]?key)(?:=|$)",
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


def is_valid_service_name(name: Any) -> bool:
    """Check whether `name` matches `evals/services.toml` service key syntax (`[a-z][a-z0-9-]{0,30}`)."""
    return isinstance(name, str) and bool(SERVICE_NAME_RE.fullmatch(name))


def classify_call_verb(verb: str) -> str:
    """Return the documented verb kind (`A`) for a `hands/call` verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    if verb not in VERB_KINDS:
        raise ValueError(f"unknown hands/call verb: {verb!r}")
    return VERB_KINDS[verb]


def validate_call_command(command: str) -> dict[str, Any]:
    """Validate a shell invocation of `hands/call` from the repository root."""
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
    if tokens[0] != "hands/call":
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

    saw_help = False
    for tok in args:
        if tok in ("--help", "-h"):
            saw_help = True
            continue
        return {"ok": False, "reason": "body_must_use_stdin"}
    return {
        "ok": True,
        "verb": verb,
        "args": args,
        "kind": "R" if saw_help else "A",
        "takes_body": not saw_help,
    }


def _valid_call_path(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    if not value.startswith("/") or len(value) > MAX_PATH:
        return False
    if not all("\x21" <= ch <= "\x7e" for ch in value):
        return False
    if any(bad in value for bad in PATH_FORBIDDEN):
        return False
    if "." in value.split("/"):
        return False
    return True


def _valid_query_scalar(value: Any) -> bool:
    if isinstance(value, (bool, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, str):
        return len(value) <= MAX_VALUE
    return False


def _inspect_body_tree(value: Any, strings_out: list[str], depth: int = 0) -> str | None:
    if depth > 64:
        return "invalid_body"
    if isinstance(value, str):
        strings_out.append(value)
        return None
    if isinstance(value, (bool, int)) or value is None:
        return None
    if isinstance(value, float):
        return None if math.isfinite(value) else "invalid_body"
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or not FIELD_NAME_RE.fullmatch(key):
                return "invalid_body"
            err = _inspect_body_tree(item, strings_out, depth + 1)
            if err is not None:
                return err
        return None
    if isinstance(value, list):
        for item in value:
            err = _inspect_body_tree(item, strings_out, depth + 1)
            if err is not None:
                return err
        return None
    return "invalid_body"


def validate_call_send_payload(payload: Any) -> dict[str, Any]:
    """Validate `{service, method, path, query?, body?}` stdin payload matching `call.request.parse()`."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if set(payload) - set(CALL_FIELDS):
        errors.append("unknown_fields")

    service = payload.get("service")
    if not isinstance(service, str) or not service:
        errors.append("invalid_service")

    method = payload.get("method")
    if method not in CALL_METHODS:
        errors.append("invalid_method")

    if not _valid_call_path(payload.get("path")):
        errors.append("invalid_path")

    query = payload.get("query")
    if query is not None:
        if not isinstance(query, dict) or len(query) > MAX_PAIRS:
            errors.append("invalid_query")
        else:
            for k, v in query.items():
                if not isinstance(k, str) or not FIELD_NAME_RE.fullmatch(k) or not _valid_query_scalar(v):
                    errors.append("invalid_query")
                    break

    if "body" in payload:
        body_val = payload.get("body")
        if method == "GET":
            errors.append("get_forbids_body")
        elif not isinstance(body_val, dict):
            errors.append("invalid_body")
        else:
            leaves: list[str] = []
            tree_err = _inspect_body_tree(body_val, leaves)
            if tree_err is not None:
                errors.append(tree_err)
            else:
                if any(len(s) > MAX_STRING for s in leaves):
                    errors.append("body_string_too_long")
                try:
                    encoded_body = json.dumps(body_val).encode("utf-8")
                except (TypeError, ValueError, RecursionError, UnicodeEncodeError):
                    errors.append("invalid_body")
                else:
                    if len(encoded_body) > MAX_BODY:
                        errors.append("body_too_large")

    try:
        json.dumps(payload, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        errors.append("invalid_unicode")
    except (TypeError, ValueError, RecursionError):
        if "invalid_body" not in errors:
            errors.append("invalid_payload")

    if errors:
        return {"ok": False, "errors": errors}
    return {"ok": True, "errors": [], "is_read": method == "GET"}


def interpret_call_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret `hands/call` exit codes (0 success/dry_run, 2 refusal, other error)."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise TypeError("exit_code must be an integer")
    body = stdout_obj if isinstance(stdout_obj, dict) else {}
    if exit_code == 0:
        return {
            "outcome": "dry_run" if body.get("dry_run") is True else "ok",
            "retry_unchanged": False,
            "rule": None,
            "reason": None,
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
