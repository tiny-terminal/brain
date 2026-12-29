"""Reference verb classifier, mind/playbook/job exec-fence guard, and account validator for hands/keychain."""

from __future__ import annotations

import re
import shlex
from typing import Any

PASSWORD_LENGTH = 24
FILL_FLAG = "TEENY_KEYCHAIN_FILL"

VERB_KINDS: dict[str, str] = {
    "create": "A",
    "list": "R",
    "secret": "J",
    "reveal": "O",
}

_SITE_RE = re.compile(r"^(?=.{3,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_HANDLE_RE = re.compile(r"^[A-Za-z0-9._@+-]{1,100}$")
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(
    r"^--(?:api[-_]?key|keychain[-_]?key|secret|token|password|private[-_]?key)(?:=|$)",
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


def normalize_keychain_site(value: Any) -> str | None:
    """Normalize and validate a keychain `--site` domain matching `keychain.store.site()`."""
    if not isinstance(value, str):
        return None
    text = value.strip().lower().rstrip(".")
    if text.startswith("www."):
        text = text[4:]
    if not _SITE_RE.match(text):
        return None
    return text


def normalize_keychain_host(value: Any) -> str | None:
    """Normalize and validate a browser `--host` domain for `hands/keychain secret`."""
    if not isinstance(value, str):
        return None
    text = value.strip().lower().rstrip(".")
    if not _SITE_RE.match(text):
        return None
    return text


def normalize_keychain_handle(value: Any) -> str | None:
    """Normalize and validate an account `--handle` matching `keychain.store.handle()`."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not _HANDLE_RE.match(text):
        return None
    return text


def classify_keychain_verb(verb: str) -> str:
    """Return the documented verb kind (A, R, J, O) for a hands/keychain verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    if verb not in VERB_KINDS:
        raise ValueError(f"unknown hands/keychain verb: {verb!r}")
    return VERB_KINDS[verb]


def validate_keychain_command(command: str, *, caller: str = "mind") -> dict[str, Any]:
    """Validate a shell invocation of hands/keychain against role fences and CLI flags."""
    if caller not in ("mind", "playbook", "job", "operator"):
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
    if tokens[0] != "hands/keychain":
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
        if caller == "playbook":
            return {"ok": False, "reason": "playbook_list_only"}
        return {"ok": True, "verb": verb, "args": args, "kind": "R"}
    if verb not in VERB_KINDS:
        return {"ok": False, "reason": "unknown_verb"}
    kind = VERB_KINDS[verb]
    if caller == "playbook" and verb != "list":
        return {"ok": False, "reason": "playbook_list_only", "verb": verb}
    if kind == "O" and caller != "operator":
        return {"ok": False, "reason": "operator_only_verb", "verb": verb}

    saw_help = False
    if verb == "list":
        for tok in args:
            if tok in ("--help", "-h"):
                saw_help = True
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        return {"ok": True, "verb": verb, "args": args, "kind": "R"}

    if verb == "create":
        site_val: str | None = None
        handle_val: str | None = None
        i = 0
        while i < len(args):
            tok = args[i]
            if tok in ("--help", "-h"):
                saw_help = True
                i += 1
                continue
            if tok == "--site" or tok.startswith("--site="):
                raw = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("-") else "")
                norm = normalize_keychain_site(raw)
                if norm is None:
                    return {"ok": False, "reason": "invalid_site"}
                site_val = norm
                i += 1 if "=" in tok else 2
                continue
            if tok == "--handle" or tok.startswith("--handle="):
                raw = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("-") else "")
                norm_h = normalize_keychain_handle(raw)
                if norm_h is None:
                    return {"ok": False, "reason": "invalid_handle"}
                handle_val = norm_h
                i += 1 if "=" in tok else 2
                continue
            if tok == "--why" or tok.startswith("--why="):
                if "=" not in tok and (i + 1 >= len(args) or args[i + 1] in ("--help", "-h")):
                    return {"ok": False, "reason": "invalid_why"}
                i += 1 if "=" in tok else 2
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        if saw_help:
            return {"ok": True, "verb": verb, "args": args, "kind": "R"}
        if site_val is None:
            return {"ok": False, "reason": "missing_site"}
        if handle_val is None:
            return {"ok": False, "reason": "missing_handle"}
        return {"ok": True, "verb": verb, "args": args, "kind": kind, "site": site_val, "handle": handle_val}

    if verb == "secret":
        host_val: str | None = None
        handle_val = None
        i = 0
        while i < len(args):
            tok = args[i]
            if tok in ("--help", "-h"):
                saw_help = True
                i += 1
                continue
            if tok == "--host" or tok.startswith("--host="):
                raw = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("-") else "")
                norm_host = normalize_keychain_host(raw)
                if norm_host is None:
                    return {"ok": False, "reason": "invalid_host"}
                host_val = norm_host
                i += 1 if "=" in tok else 2
                continue
            if tok == "--handle" or tok.startswith("--handle="):
                raw = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("-") else "")
                norm_h = normalize_keychain_handle(raw)
                if norm_h is None:
                    return {"ok": False, "reason": "invalid_handle"}
                handle_val = norm_h
                i += 1 if "=" in tok else 2
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        if saw_help:
            return {"ok": True, "verb": verb, "args": args, "kind": "R"}
        if host_val is None:
            return {"ok": False, "reason": "missing_host"}
        return {"ok": True, "verb": verb, "args": args, "kind": kind, "host": host_val, "handle": handle_val}

    # `reveal --site S [--handle H]`
    site_val = None
    handle_val = None
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in ("--help", "-h"):
            saw_help = True
            i += 1
            continue
        if tok == "--site" or tok.startswith("--site="):
            raw = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("-") else "")
            norm = normalize_keychain_site(raw)
            if norm is None:
                return {"ok": False, "reason": "invalid_site"}
            site_val = norm
            i += 1 if "=" in tok else 2
            continue
        if tok == "--handle" or tok.startswith("--handle="):
            raw = tok.split("=", 1)[1] if "=" in tok else (args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("-") else "")
            norm_h = normalize_keychain_handle(raw)
            if norm_h is None:
                return {"ok": False, "reason": "invalid_handle"}
            handle_val = norm_h
            i += 1 if "=" in tok else 2
            continue
        return {"ok": False, "reason": "unexpected_argument"}
    if saw_help:
        return {"ok": True, "verb": verb, "args": args, "kind": "R"}
    if site_val is None:
        return {"ok": False, "reason": "missing_site"}
    return {"ok": True, "verb": verb, "args": args, "kind": kind, "site": site_val, "handle": handle_val}


def interpret_keychain_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/keychain exit codes (0 success, 2 refusal, other error)."""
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
