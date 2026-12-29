"""Validator for hands/video flavor steps, CLI command fences, and stdin payloads."""

from __future__ import annotations

import math
import re
import shlex
from typing import Any

MAX_VIDEO_LIST = 100
MAX_VIDEO_ID = 2**62
MIN_SKIT_SHOTS = 1
MAX_SKIT_SHOTS = 4
MAX_SHOT_PROMPT_CHARS = 900
MIN_SHOT_SECONDS = 3
MAX_SHOT_SECONDS = 10
VALID_ASPECTS = frozenset({"16:9", "9:16", "1:1"})

FLAVOR_STEPS: dict[str, tuple[str, ...]] = {
    "clip": ("make",),
    "skit": ("make",),
    "remake": ("keys", "render", "drop"),
}

FLAVOR_DEFAULT_STEPS: dict[str, str | None] = {
    "clip": None,
    "skit": "make",
    "remake": "render",
}

FLAT_ALIASES: dict[str, tuple[str, str]] = {
    "generate": ("clip", "make"),
    "remake-keys": ("remake", "keys"),
    "remake-drop": ("remake", "drop"),
}

READ_VERBS = frozenset({"flavors", "list", "get"})
IMAGE_ONLY_VERBS = frozenset({"scenes"})

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(
    r"^--(?:api[-_]?key|secret|token|password|private[-_]?key)(?:=|$)",
    re.IGNORECASE,
)


def _strip_shell_continuations(command: str) -> str:
    """Strip unquoted and double-quoted backslash-newline continuations."""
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
    """Reject unquoted separators, comments, command substitutions, and redirections."""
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


def resolve_video_verb(verb: str, step: str | None = None) -> tuple[str, str | None, str]:
    """Resolve a hands/video verb (and optional flavor step) to (canonical_verb, step, kind)."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    v = verb.strip()
    s = step.strip() if isinstance(step, str) and step.strip() else None
    if v in IMAGE_ONLY_VERBS:
        raise ValueError(f"image-only verb not supported on hands/video: {v!r}")
    if v in READ_VERBS:
        if s is not None:
            raise ValueError(f"read verb {v!r} does not take a flavor step {s!r}")
        return (v, None, "R")
    if v in FLAT_ALIASES:
        if s is not None:
            raise ValueError(f"flat alias {v!r} does not take an explicit step {s!r}")
        flavor, resolved_step = FLAT_ALIASES[v]
        return (flavor, resolved_step, "A")
    if v in FLAVOR_STEPS:
        if s is None:
            default_step = FLAVOR_DEFAULT_STEPS[v]
            if default_step is None:
                raise ValueError(f"flavor {v!r} requires an explicit step ({', '.join(FLAVOR_STEPS[v])})")
            return (v, default_step, "A")
        if s not in FLAVOR_STEPS[v]:
            raise ValueError(f"unknown step {s!r} for video flavor {v!r}")
        return (v, s, "A")
    raise ValueError(f"unknown hands/video verb: {v!r}")


def classify_video_verb(verb: str, step: str | None = None) -> str:
    """Return 'R' or 'A' for a hands/video verb or two-word flavor command."""
    if step is None and isinstance(verb, str) and " " in verb.strip():
        parts = verb.strip().split()
        if len(parts) != 2:
            raise ValueError(f"expected single verb or '<flavor> <step>', got {verb!r}")
        return resolve_video_verb(parts[0], parts[1])[2]
    return resolve_video_verb(verb, step)[2]


def validate_video_command(command: str) -> dict[str, Any]:
    """Validate a shell invocation of hands/video from the repository root."""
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
    if tokens[0] != "hands/video":
        return {"ok": False, "reason": "must_run_from_repo_root"}
    if len(tokens) < 2 or not tokens[1].strip():
        return {"ok": False, "reason": "missing_verb"}
    for arg in tokens[1:]:
        if _SECRET_FLAG_RE.match(arg):
            return {"ok": False, "reason": "secret_argument_forbidden"}

    verb = tokens[1].strip()
    rest = tokens[2:]
    if verb in ("--help", "-h"):
        return {"ok": True, "verb": verb, "step": None, "kind": "R", "takes_body": False}
    if verb in IMAGE_ONLY_VERBS:
        return {"ok": False, "reason": "image_only_verb", "verb": verb}

    if verb in READ_VERBS:
        if any(a in ("--help", "-h") for a in rest):
            return {"ok": True, "verb": verb, "step": None, "kind": "R", "takes_body": False}
        if verb == "flavors":
            if rest:
                return {"ok": False, "reason": "unexpected_argument"}
            return {"ok": True, "verb": "flavors", "step": None, "kind": "R", "takes_body": False}
        if verb == "get":
            if len(rest) != 1 or rest[0].startswith("-"):
                return {"ok": False, "reason": "invalid_asset_id"}
            raw_id = rest[0]
            if not raw_id.isascii() or not raw_id.isdigit():
                return {"ok": False, "reason": "invalid_asset_id"}
            val = int(raw_id)
            if not (1 <= val <= MAX_VIDEO_ID):
                return {"ok": False, "reason": "invalid_asset_id"}
            return {"ok": True, "verb": "get", "step": None, "kind": "R", "id": val, "takes_body": False}
        if verb == "list":
            max_items = 20
            i = 0
            while i < len(rest):
                tok = rest[i]
                if tok == "--max" or tok.startswith("--max="):
                    raw = tok.split("=", 1)[1] if "=" in tok else (rest[i + 1] if i + 1 < len(rest) else "")
                    if not raw or not raw.isascii() or not raw.isdigit():
                        return {"ok": False, "reason": "invalid_max"}
                    max_items = int(raw)
                    if not (1 <= max_items <= MAX_VIDEO_LIST):
                        return {"ok": False, "reason": "invalid_max"}
                    i += 1 if "=" in tok else 2
                    continue
                return {"ok": False, "reason": "unexpected_argument"}
            return {"ok": True, "verb": "list", "step": None, "kind": "R", "max": max_items, "takes_body": False}

    if verb in FLAT_ALIASES:
        if any(a in ("--help", "-h") for a in rest):
            flavor, resolved_step = FLAT_ALIASES[verb]
            return {"ok": True, "verb": flavor, "step": resolved_step, "kind": "R", "takes_body": False}
        if rest:
            return {"ok": False, "reason": "body_must_use_stdin"}
        flavor, resolved_step = FLAT_ALIASES[verb]
        return {"ok": True, "verb": flavor, "step": resolved_step, "kind": "A", "takes_body": True}

    if verb in FLAVOR_STEPS:
        if rest and rest[0] in ("--help", "-h"):
            return {"ok": True, "verb": verb, "step": None, "kind": "R", "takes_body": False}
        step: str | None = None
        tail = rest
        if rest and not rest[0].startswith("-"):
            cand = rest[0]
            if cand not in FLAVOR_STEPS[verb]:
                return {"ok": False, "reason": "unknown_flavor_step", "verb": verb, "step": cand}
            step = cand
            tail = rest[1:]
        else:
            step = FLAVOR_DEFAULT_STEPS[verb]
            if step is None:
                return {"ok": False, "reason": "missing_flavor_step", "verb": verb}
        if any(a in ("--help", "-h") for a in tail):
            return {"ok": True, "verb": verb, "step": step, "kind": "R", "takes_body": False}
        if tail:
            return {"ok": False, "reason": "body_must_use_stdin"}
        return {"ok": True, "verb": verb, "step": step, "kind": "A", "takes_body": True}

    return {"ok": False, "reason": "unknown_verb"}


MAX_PROMPT_CHARS = 1500


def validate_clip_payload(payload: Any) -> dict[str, Any]:
    """Validate stdin JSON payload for `hands/video clip make` / `generate`."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_not_object"]}
    errors: list[str] = []
    allowed = {"prompt", "image_prompt"}
    extra = sorted(set(payload) - allowed)
    if extra:
        errors.append("unexpected_fields")
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_CHARS:
        errors.append("invalid_prompt")
    if "image_prompt" in payload and payload["image_prompt"] is not None:
        ip = payload["image_prompt"]
        if not isinstance(ip, str) or not ip.strip() or len(ip) > MAX_PROMPT_CHARS:
            errors.append("invalid_image_prompt")
    return {"ok": not errors, "errors": errors}


def validate_skit_payload(payload: Any) -> dict[str, Any]:
    """Validate stdin JSON payload for `hands/video skit make` (`SKILL.md` bounds)."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_not_object"]}
    errors: list[str] = []
    for req_str in ("story", "logline"):
        val = payload.get(req_str)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"invalid_{req_str}")
    if "aspect" in payload and payload["aspect"] is not None:
        if payload["aspect"] not in VALID_ASPECTS:
            errors.append("invalid_aspect")
    shots = payload.get("shots")
    if not isinstance(shots, list) or not (MIN_SKIT_SHOTS <= len(shots) <= MAX_SKIT_SHOTS):
        errors.append("invalid_shots_count")
    else:
        for shot in shots:
            if not isinstance(shot, dict):
                errors.append("invalid_shot_item")
                break
            sp = shot.get("prompt")
            if not isinstance(sp, str) or not sp.strip() or len(sp) > MAX_SHOT_PROMPT_CHARS:
                errors.append("invalid_shot_prompt")
                break
            if "seconds" in shot and shot["seconds"] is not None:
                sec = shot["seconds"]
                if (
                    isinstance(sec, bool)
                    or not isinstance(sec, (int, float))
                    or not math.isfinite(sec)
                    or not (MIN_SHOT_SECONDS <= sec <= MAX_SHOT_SECONDS)
                ):
                    errors.append("invalid_shot_seconds")
                    break
    if "look" in payload and payload["look"] is not None:
        look = payload["look"]
        if not isinstance(look, dict) or not all(
            isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip()
            for k, v in look.items()
        ):
            errors.append("invalid_look")
    return {"ok": not errors, "errors": errors}


def validate_remake_drop_payload(payload: Any) -> dict[str, Any]:
    """Validate stdin JSON payload for `hands/video remake drop`: `{remake_id}` (positive int) and nothing else."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_not_object"]}
    if set(payload) != {"remake_id"}:
        return {"ok": False, "errors": ["must_contain_only_remake_id"]}
    rid = payload["remake_id"]
    if isinstance(rid, bool) or not isinstance(rid, int) or rid < 1:
        return {"ok": False, "errors": ["invalid_remake_id"]}
    return {"ok": True, "errors": []}


def interpret_video_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/video exit status according to SKILL.md."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise ValueError("exit_code must be an integer")
    payload = stdout_obj if isinstance(stdout_obj, dict) else {}
    if exit_code == 0:
        return {"status": "ok", "retry_unchanged": False, "dry_run": bool(payload.get("dry_run"))}
    if exit_code == 2:
        return {
            "status": "refused",
            "retry_unchanged": False,
            "rule": payload.get("rule"),
            "reason": payload.get("reason"),
        }
    return {"status": "error", "retry_unchanged": False, "exit_code": exit_code}
