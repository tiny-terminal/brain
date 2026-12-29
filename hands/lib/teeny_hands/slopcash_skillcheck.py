"""Reference verb classifier and exec-fence helper for hands/slopcash (brain/skills/hands/slopcash/SKILL.md)."""
from __future__ import annotations

import argparse
from collections.abc import Sequence
import json
from pathlib import Path
import re
import sys
from typing import Any

VERB_KINDS: dict[str, str] = {
    "project": "R",
    "job": "R",
    "jobs": "R",
    "revisions": "R",
    "submissions": "R",
    "submission": "R",
    "post-job": "O",
    "check": "O",
    "setup": "O",
}
ALLOWED_FLAGS = frozenset({"--confirm", "--file", "--max", "--reason", "--repo", "--scan", "--state", "--steward", "--help"})
_ENV_PREFIX_RE = re.compile(r"^\s*[A-Za-z_][A-Za-z0-9_]*=")

def _has_unsafe_char(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if (
            (code <= 0x1F and ch not in ("\n", "\t"))
            or 0x7F <= code <= 0x9F
            or 0x200B <= code <= 0x200F
            or 0x202A <= code <= 0x202E
            or 0x2060 <= code <= 0x2069
            or code == 0xFEFF
            or 0xD800 <= code <= 0xDFFF
        ):
            return True
    return False


def _write_stdout(payload: str) -> bool:
    out = sys.stdout
    if out is None:
        return False
    try:
        if getattr(out, "closed", False):
            return False
        out.write(payload + "\n")
        out.flush()
    except (BrokenPipeError, OSError, ValueError):
        return False
    return True


def classify_slopcash_invocation(tokens: Sequence[str], *, caller: str = "mind") -> dict[str, Any]:
    """Validate a reference hands/slopcash invocation and enforce the mind exec fence."""
    if caller not in ("mind", "job", "operator"):
        raise ValueError("caller must be 'mind', 'job', or 'operator'")
    if isinstance(tokens, (str, bytes, bytearray)) or not isinstance(tokens, Sequence) or len(tokens) == 0:
        return {"ok": False, "kind": None, "reason": "tokens must be a non-empty argument list"}
    if any(not isinstance(t, str) or not t or _has_unsafe_char(t) for t in tokens):
        return {"ok": False, "kind": None, "reason": "tokens must be clean non-empty strings"}
    if _ENV_PREFIX_RE.match(tokens[0]):
        return {"ok": False, "kind": None, "reason": "never prefix commands with VAR= assignments"}

    start = 1 if tokens[0] == "hands/slopcash" else 0
    if start >= len(tokens):
        return {"ok": False, "kind": None, "reason": "missing hands/slopcash verb"}
    verb = tokens[start]
    kind = VERB_KINDS.get(verb)
    if kind is None:
        return {"ok": False, "kind": None, "reason": f"unknown hands/slopcash verb: {verb!r}"}

    for arg in tokens[start + 1 :]:
        if arg.startswith("--"):
            flag_name = arg.split("=", 1)[0]
            if flag_name not in ALLOWED_FLAGS:
                return {"ok": False, "kind": kind, "reason": f"unknown flag {flag_name!r} for {verb}"}

    if caller == "mind":
        return {"ok": False, "kind": kind, "reason": "exec fence refuses hands/slopcash to the mind shell"}
    if kind == "O" and caller != "operator":
        return {"ok": False, "kind": kind, "reason": f"verb {verb!r} is operator-only"}
    return {"ok": True, "kind": kind, "verb": verb, "reason": None}


def interpret_slopcash_exit(exit_code: int) -> str:
    """Explain a hands/slopcash exit status per the reference guide."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise ValueError("exit_code must be an integer")
    if exit_code == 0:
        return "success"
    if exit_code == 2:
        return "refused_do_not_retry_unchanged"
    return "error"


def main(argv: Sequence[str] | None = None) -> int:
    if argv is not None and (
        isinstance(argv, (str, bytes, bytearray))
        or not isinstance(argv, Sequence)
        or not all(isinstance(a, str) for a in argv)
    ):
        return 2
    parser = argparse.ArgumentParser(prog="slopcash-skill")
    parser.add_argument("--check-invocation", required=True, help="JSON file with caller and tokens")
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    try:
        spec = json.loads(Path(args.check_invocation).read_text(encoding="utf-8"))
        if not isinstance(spec, dict):
            raise ValueError("invocation spec must be a JSON object")
        verdict = classify_slopcash_invocation(spec.get("tokens", ()), caller=str(spec.get("caller", "mind")))
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
        verdict = {"ok": False, "kind": None, "reason": str(exc)}
    if not _write_stdout(json.dumps(verdict, sort_keys=True)):
        return 1
    return 0 if verdict["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
