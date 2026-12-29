"""Validator for hands/lab verb kinds, mind command fences, and experiment payloads."""

from __future__ import annotations

from datetime import datetime, timezone
import re
import shlex
import time
from typing import Any

DAY = 86400.0
MAX_HYPOTHESIS_CHARS = 300
MAX_LESSON_CHARS = 200
MAX_LESSONS_LIMIT = 20
MAX_LIST_LIMIT = 100
MAX_POSTS = 20
MAX_DAYS = 30
MAX_EXPERIMENT_ID = 10**9
LAB_SURFACES = ("x", "moltbook")
LAB_METRICS: dict[str, tuple[str, ...]] = {
    "x": ("result", "views"),
    "moltbook": ("result",),
}
LAB_STATUSES = ("open", "concluded", "all")
LAB_VERDICTS = ("works", "fails", "unclear")

VERB_KINDS: dict[str, str] = {
    "propose": "A",
    "score": "J",
    "conclude": "A",
    "list": "R",
    "lessons": "R",
}

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(r"^--(?:api[-_]?key|secret|token|password|private[-_]?key)(?:=|$)", re.IGNORECASE)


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


def _parse_int(raw: str) -> int | None:
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 4000:
        return None
    try:
        return int(raw.strip(), 10)
    except ValueError:
        return None


def classify_lab_verb(verb: str) -> str:
    """Return the documented verb kind (A, J, R) for a hands/lab verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    key = verb.strip()
    if key not in VERB_KINDS:
        raise ValueError(f"unknown hands/lab verb: {key!r}")
    return VERB_KINDS[key]


def validate_lab_command(command: str) -> dict[str, Any]:
    """Validate a mind shell invocation of hands/lab from the repository root."""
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
    if tokens[0] != "hands/lab":
        return {"ok": False, "reason": "must_run_from_repo_root"}
    if len(tokens) < 2 or not tokens[1].strip():
        return {"ok": False, "reason": "missing_verb"}
    verb = tokens[1].strip()
    flags = tokens[2:]
    for arg in tokens[1:]:
        if _SECRET_FLAG_RE.match(arg):
            return {"ok": False, "reason": "secret_argument_forbidden"}
    if verb in ("--help", "-h"):
        return {"ok": True, "verb": verb, "flags": flags, "kind": "R"}
    if verb not in VERB_KINDS:
        return {"ok": False, "reason": "unknown_verb"}
    kind = VERB_KINDS[verb]
    if kind == "J":
        return {"ok": False, "reason": "job_only_verb", "verb": verb}

    i = 0
    while i < len(flags):
        tok = flags[i]
        if tok in ("--help", "-h"):
            return {"ok": True, "verb": verb, "flags": flags, "kind": "R"}
        if verb == "conclude":
            return {"ok": False, "reason": "unexpected_argument"}
        if verb == "propose" and (tok == "--source" or tok.startswith("--source=")):
            if "=" in tok:
                val = tok.split("=", 1)[1]
                step = 1
            else:
                if i + 1 >= len(flags) or flags[i + 1].startswith("-"):
                    return {"ok": False, "reason": "invalid_source"}
                val = flags[i + 1]
                step = 2
            if not val.strip():
                return {"ok": False, "reason": "invalid_source"}
            i += step
            continue
        if verb == "list" and (tok == "--status" or tok.startswith("--status=")):
            val = tok.split("=", 1)[1] if "=" in tok else (flags[i + 1] if i + 1 < len(flags) else "")
            if val not in LAB_STATUSES:
                return {"ok": False, "reason": "invalid_status"}
            i += 1 if "=" in tok else 2
            continue
        if verb == "list" and (tok == "--limit" or tok.startswith("--limit=")):
            raw = tok.split("=", 1)[1] if "=" in tok else (flags[i + 1] if i + 1 < len(flags) else "")
            limit = _parse_int(raw)
            if limit is None or not 1 <= limit <= MAX_LIST_LIMIT:
                return {"ok": False, "reason": "invalid_limit"}
            i += 1 if "=" in tok else 2
            continue
        if verb == "lessons" and (tok == "--max" or tok.startswith("--max=")):
            raw = tok.split("=", 1)[1] if "=" in tok else (flags[i + 1] if i + 1 < len(flags) else "")
            mx = _parse_int(raw)
            if mx is None or not 1 <= mx <= MAX_LESSONS_LIMIT:
                return {"ok": False, "reason": "invalid_max_lessons"}
            i += 1 if "=" in tok else 2
            continue
        return {"ok": False, "reason": "unexpected_argument"}
    return {"ok": True, "verb": verb, "flags": flags, "kind": kind}


def validate_propose_payload(payload: Any, *, now: float | None = None) -> dict[str, Any]:
    """Validate stdin JSON payload for hands/lab propose."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    allowed = {"surface", "hypothesis", "format", "metric", "posts", "deadline_days", "deadline"}
    errors: list[str] = []
    if set(payload) - allowed:
        errors.append("unknown_fields")
    surface = payload.get("surface")
    if surface not in LAB_SURFACES:
        errors.append("invalid_surface")

    hyp = payload.get("hypothesis")
    norm_hyp = " ".join(hyp.split()) if isinstance(hyp, str) else ""
    if not norm_hyp:
        errors.append("missing_hypothesis")
    elif len(norm_hyp) > MAX_HYPOTHESIS_CHARS:
        errors.append("hypothesis_too_long")

    fmt = payload.get("format")
    norm_fmt = " ".join(fmt.split()) if isinstance(fmt, str) else ""
    if not norm_fmt:
        errors.append("missing_format")

    raw_metric = payload.get("metric")
    if raw_metric is not None and (not isinstance(raw_metric, str) or not raw_metric.strip()):
        errors.append("invalid_metric")
    else:
        eff_metric = raw_metric.strip() if isinstance(raw_metric, str) and raw_metric.strip() else "result"
        if surface in LAB_METRICS and eff_metric not in LAB_METRICS[surface]:
            errors.append("invalid_metric")

    posts = payload.get("posts")
    if isinstance(posts, bool) or not isinstance(posts, int) or not (1 <= posts <= MAX_POSTS):
        errors.append("invalid_posts")

    has_days = "deadline_days" in payload and payload["deadline_days"] is not None
    has_date = "deadline" in payload and payload["deadline"] is not None
    if has_days == has_date:
        errors.append("ambiguous_or_missing_deadline")
    elif has_days:
        dd = payload["deadline_days"]
        if isinstance(dd, bool) or not isinstance(dd, int) or not (1 <= dd <= MAX_DAYS):
            errors.append("invalid_deadline_days")
    else:
        dl = payload["deadline"]
        if not isinstance(dl, str) or not _ISO_DATE_RE.match(dl.strip()):
            errors.append("invalid_deadline_date")
        else:
            try:
                day = datetime.strptime(dl.strip(), "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except ValueError:
                errors.append("invalid_deadline_date")
            else:
                clock = time.time() if now is None else float(now)
                at = day.timestamp() + DAY
                if not (clock + DAY / 2 <= at <= clock + (MAX_DAYS + 1) * DAY):
                    errors.append("invalid_deadline_date")
    return {"ok": not errors, "errors": errors}


def validate_conclude_payload(payload: Any) -> dict[str, Any]:
    """Validate stdin JSON payload {id, verdict, lesson} for hands/lab conclude."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    if set(payload) - {"id", "verdict", "lesson"}:
        errors.append("unknown_fields")
    exp_id = payload.get("id")
    if isinstance(exp_id, bool) or not isinstance(exp_id, int) or not (1 <= exp_id <= MAX_EXPERIMENT_ID):
        errors.append("invalid_id")
    if payload.get("verdict") not in LAB_VERDICTS:
        errors.append("invalid_verdict")
    lesson = payload.get("lesson")
    if not isinstance(lesson, str) or not lesson.strip() or "\n" in lesson or "\r" in lesson or len(lesson) > MAX_LESSON_CHARS:
        errors.append("invalid_lesson")
    return {"ok": not errors, "errors": errors}


def interpret_lab_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/lab exit output (0 success, 2 refusal, other error)."""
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
