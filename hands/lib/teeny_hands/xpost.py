"""A post on X from a hand that holds no X key: through `hands/x post`, as a
separate process, so the guard, the posting rules and DRY_RUN that hand keeps
all apply, and the keys stay in the one hand that holds them. Used by
`hands/firsts announce` and `hands/requests vote-open`."""

from __future__ import annotations

import json
import subprocess
from typing import Any

from . import hand

Json = dict[str, Any]


def _clean_arg(value: object, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise hand.HandError(f"hands/x post needs a non-empty {what}")
    if any(ch == "\x00" or 0xD800 <= ord(ch) <= 0xDFFF for ch in value):
        raise hand.HandError(f"hands/x post {what} contains invalid characters")
    return value


def post(text: str, anchor: str) -> Json:
    """`hands/x post` with {text, anchor}: its answer, or Refused / HandError
    as it said. `anchor` names what the post is about (a first's key, the
    requests a vote is between); hands/x refuses a post without one. A dry
    run answers `dry_run` and no id."""
    clean_text = _clean_arg(text, "text")
    clean_anchor = _clean_arg(anchor, "anchor")
    exe = hand.root() / "hands" / "x"
    if not exe.is_file():
        raise hand.HandError("hands/x is not installed")
    try:
        done = subprocess.run([str(exe), "post"], input=json.dumps({"text": clean_text, "anchor": clean_anchor}),
                              capture_output=True, text=True, timeout=180, cwd=hand.root())
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise hand.HandError(f"hands/x post: {type(exc).__name__}") from None
    try:
        answer = json.loads((done.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise hand.HandError(f"hands/x post answered no JSON (exit {done.returncode})") from None
    if not isinstance(answer, dict):
        raise hand.HandError(f"hands/x post answered non-object JSON (exit {done.returncode})")
    if done.returncode == 2:
        detail = {k: v for k, v in answer.items() if k not in ("ok", "refused")}
        refused = hand.Refused(f"hands/x post refused it: {answer.get('refused')}")
        refused.detail.update(detail)
        raise refused
    if done.returncode != 0:
        raise hand.HandError(f"hands/x post: {answer.get('error', 'failed')}")
    return answer
