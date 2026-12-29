"""Validator for hands/deploy verb kinds, operator command fences, and static site folders."""

from __future__ import annotations

import re
import shlex
from typing import Any, Iterable

MAX_DEPLOY_LIST = 500
MAX_PUBLISH_JOB = 2**62
SITE_FOLDERS = ("site", "public", "dist", "docs")
DEFAULT_DEPLOY_ROOT = "state/sites/"

VERB_KINDS: dict[str, str] = {
    "publish": "A",
    "list": "R",
    "unpublish": "O",
}

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(r"^--(?:api[-_]?key|secret|token|password|private[-_]?key)(?:=|$)", re.IGNORECASE)


def _parse_bounded_int(raw: str, low: int, high: int) -> int | None:
    """Parse a base-10 integer within [low, high], matching CLI _bounded() int() semantics."""
    if not isinstance(raw, str):
        return None
    stripped = raw.strip()
    if not stripped or len(stripped) > 64:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    if not low <= value <= high:
        return None
    return value


def _is_help_option(token: str) -> bool:
    """Match -h and unambiguous argparse prefixes of --help (--h, --he, --hel, --help)."""
    return token == "-h" or (token.startswith("--h") and "--help".startswith(token))


def _is_max_option(token: str) -> bool:
    """Match --max and unambiguous argparse prefixes (--m, --ma, --max), with or without =value."""
    opt = token.split("=", 1)[0] if "=" in token else token
    return opt.startswith("--m") and "--max".startswith(opt)


def _scan_single_shell_command(command: str) -> str | None:
    """Reject unquoted separators, comments, active substitutions, subshells, and redirections."""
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


def classify_deploy_verb(verb: str) -> str:
    """Return the documented verb kind (A, R, O) for a hands/deploy verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    key = verb.strip()
    if key not in VERB_KINDS:
        raise ValueError(f"unknown hands/deploy verb: {key!r}")
    return VERB_KINDS[key]


def validate_deploy_command(command: str) -> dict[str, Any]:
    """Validate a mind shell invocation of hands/deploy from the repository root."""
    if not isinstance(command, str) or not command.strip():
        return {"ok": False, "reason": "empty_command"}
    syntax_err = _scan_single_shell_command(command.strip())
    if syntax_err is not None:
        return {"ok": False, "reason": syntax_err}
    try:
        tokens = shlex.split(command.strip(), posix=True)
    except ValueError:
        return {"ok": False, "reason": "malformed_shell_quoting"}
    if not tokens:
        return {"ok": False, "reason": "empty_command"}
    if _ENV_ASSIGN_RE.match(tokens[0]):
        return {"ok": False, "reason": "env_override_forbidden"}
    if tokens[0] != "hands/deploy":
        return {"ok": False, "reason": "must_run_from_repo_root"}
    if len(tokens) < 2 or tokens[1] == "":
        return {"ok": False, "reason": "missing_verb"}
    verb = tokens[1]
    args = tokens[2:]
    for arg in tokens[1:]:
        if _SECRET_FLAG_RE.match(arg):
            return {"ok": False, "reason": "secret_argument_forbidden"}
    if _is_help_option(verb):
        return {"ok": True, "verb": verb, "args": args, "kind": "R"}
    if verb not in VERB_KINDS:
        return {"ok": False, "reason": "unknown_verb"}
    kind = VERB_KINDS[verb]
    if kind == "O":
        return {"ok": False, "reason": "operator_only_verb", "verb": verb}

    if verb == "publish":
        positionals: list[str] = []
        deferred_err: str | None = None
        end_opts = False
        for tok in args:
            if not end_opts and _is_help_option(tok):
                return {"ok": True, "verb": verb, "args": args, "kind": "R"}
            if not end_opts and tok == "--":
                end_opts = True
                continue
            if not end_opts and tok.startswith("-") and tok != "-":
                if deferred_err is None:
                    deferred_err = "unexpected_argument"
                continue
            if not positionals:
                if _parse_bounded_int(tok, 1, MAX_PUBLISH_JOB) is None:
                    return {"ok": False, "reason": "invalid_publish_job"}
                positionals.append(tok)
            else:
                positionals.append(tok)
                if deferred_err is None:
                    deferred_err = "invalid_publish_job"
        if not positionals:
            return {"ok": False, "reason": "invalid_publish_job"}
        if deferred_err is not None:
            return {"ok": False, "reason": deferred_err}
        return {"ok": True, "verb": verb, "args": args, "kind": kind, "job": positionals[0]}

    i = 0
    end_opts = False
    deferred_err = None
    while i < len(args):
        tok = args[i]
        if not end_opts and _is_help_option(tok):
            return {"ok": True, "verb": verb, "args": args, "kind": "R"}
        if not end_opts and tok == "--":
            end_opts = True
            if deferred_err is None:
                deferred_err = "unexpected_argument"
            i += 1
            continue
        if not end_opts and _is_max_option(tok):
            if "=" in tok:
                raw = tok.split("=", 1)[1]
                step = 1
            else:
                if i + 1 >= len(args):
                    return {"ok": False, "reason": "invalid_max_limit"}
                raw = args[i + 1]
                step = 2
            if _parse_bounded_int(raw, 1, MAX_DEPLOY_LIST) is None:
                return {"ok": False, "reason": "invalid_max_limit"}
            i += step
            continue
        if deferred_err is None:
            deferred_err = "unexpected_argument"
        i += 1
    if deferred_err is not None:
        return {"ok": False, "reason": deferred_err}
    return {"ok": True, "verb": verb, "args": args, "kind": kind}


def resolve_publish_folder(present_entries: Iterable[str]) -> str | None:
    """Return the first static folder hands/deploy publish selects: site, public, dist, or docs.

    Callers should pass real non-symlink directory names; exact names are matched without stripping whitespace.
    """
    normalized = {
        entry.rstrip("/")
        for entry in present_entries
        if isinstance(entry, str) and entry.rstrip("/")
    }
    for candidate in SITE_FOLDERS:
        if candidate in normalized:
            return candidate
    return None


def interpret_deploy_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/deploy JSON exit codes (0 success, 2 refusal, other error)."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise TypeError("exit_code must be an integer")
    body = stdout_obj if isinstance(stdout_obj, dict) else {}
    if exit_code == 0:
        published = body.get("published")
        if isinstance(published, dict) and isinstance(published.get("url"), str):
            url: str | None = published["url"]
        elif isinstance(body.get("url"), str):
            url = body["url"]
        else:
            url = None
        return {"outcome": "ok", "retry_unchanged": False, "url": url, "rule": None, "reason": None}
    if exit_code == 2:
        msg = body.get("refused") if isinstance(body.get("refused"), str) else body.get("reason")
        return {
            "outcome": "refused",
            "retry_unchanged": False,
            "url": None,
            "rule": body.get("rule") if isinstance(body.get("rule"), str) else None,
            "reason": msg if isinstance(msg, str) else None,
        }
    return {
        "outcome": "error",
        "retry_unchanged": False,
        "url": None,
        "rule": None,
        "reason": body.get("error") if isinstance(body.get("error"), str) else None,
    }
