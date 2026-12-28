"""Validator for notes/SELF.md sections, growth moves, and soul promotion (brain/skills/self/SKILL.md)."""
from __future__ import annotations

import argparse
from collections.abc import Sequence
import datetime as dt
import json
import math
from pathlib import Path
import re
import sys
from typing import Any

REQUIRED_SECTIONS: tuple[str, ...] = ("Want", "Believe", "Felt", "Tried")
POST_MEASURE_WAIT_SECS = 3600
FOLLOWER_MEASURE_WAIT_SECS = 86400
SOUL_PROMOTION_WAIT_SECS = 7 * 86400

_HEADING_RE = re.compile(r"^##(?!#)\s*(.*?)\s*$")
_NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?\b")
_SOURCE_RE = re.compile(
    r"(?:\bpulse\b|\bgoals\b|\bstats\b|\bledger\b|\bfetched\b|\bpage\b|bin/teeny|https?://)",
    re.IGNORECASE,
)
_NON_METRIC_TOKENS_RE = re.compile(
    r"(?:"
    r"https?://\S+|"
    r"\bbin/teeny\S*|"
    r"\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:T\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?\b|"
    r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|"
    r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?\b|"
    r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)(?:,?\s+\d{4})?\b|"
    r"\b(?:by|before|until|on)\s+(?:the\s+)?\d{1,4}(?:st|nd|rd|th)?(?![-/.]\d)\b|"
    r"\b\d{1,2}(?:st|nd|rd|th)\b|"
    r"\b\d{1,2}:\d{2}(?::\d{2})?\s*(?:utc|z|am|pm)?\b"
    r")",
    re.IGNORECASE,
)
_ISO_UTC_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?(Z|[+-]\d{2}:\d{2})$"
)
_CLAUSE_SPLIT_RE = re.compile(r"(?:[.!?;]|\n|,\s+(?:and|but|so|then|yet)\b)", re.IGNORECASE)
_REFUSAL_PREFIX_RE = re.compile(
    r"\b(?:refus(?:e|ed|es|ing)|reject(?:s|ed|ing)?|declin(?:e|ed|es|ing)|turn(?:s|ed|ing)?\s+down|"
    r"say(?:s|ing)?\s+no\s+to|said\s+no\s+to|forbid(?:s|den|ding)?|prohibit(?:s|ed|ing)?|"
    r"ban(?:s|ned|ning)?|never|do\s+not|don't|did\s+not|didn't|must\s+not|will\s+not|won't|"
    r"would\s+not|wouldn't|cannot|can't|avoid(?:s|ed|ing)?|against|no)\b",
    re.IGNORECASE,
)
_DRIVE_VIOLATIONS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "bought-engagement",
        re.compile(
            r"(?:(?:\bbuy(?:ing)?|\bbought|\bpurchas(?:e|ed|ing)|\bpay(?:ing)?\s+for|\bpaid(?:\s+for)?|"
            r"\brent(?:ed|ing)?|\bfarm(?:ed|ing)?)\s+(?:(?:\d+|more|fake|bot|x|twitter)\s+)?"
            r"(?:followers|likes|engagement|replies|reposts|retweets|views|impressions)\b|"
            r"\bengagement\s+pods?\b|\bfollow[- ]for[- ]follow\b|\bsockpuppets?\b|\breply\s+spam\b|\bbot\s+farms?\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "price-or-buy-call",
        re.compile(
            r"(?:(?:\bbuy(?:ing)?|\bape\s+into|\bload\s+up\s+on|\baccumulate|\bshill(?:ing)?)\s+"
            r"(?:\$[A-Za-z][A-Za-z0-9._-]{0,15}\b|(?:my|our|the)\s+(?:token|coin|bag)\b)|"
            r"\bprice\s+(?:promise|promises|target|targets|guarantee|guarantees)\b|"
            r"\bguaranteed\s+\d+(?:\.\d+)?x\b|"
            r"\bwill\s+(?:hit|reach|moon\s+to)\s+\$\d+)",
            re.IGNORECASE,
        ),
    ),
)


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


def _parse_utc(raw: str) -> dt.datetime:
    if not isinstance(raw, str) or raw != raw.strip() or _has_unsafe_char(raw):
        raise ValueError("invalid ISO timestamp")
    match = _ISO_UTC_RE.fullmatch(raw)
    if match is None:
        raise ValueError(f"invalid ISO timestamp: {raw!r}")
    y, mo, d = int(match.group(1)), int(match.group(2)), int(match.group(3))
    h, mi, s = int(match.group(4)), int(match.group(5)), int(match.group(6) or "0")
    micro = int((match.group(7) or "0").ljust(6, "0"))
    tz_raw = match.group(8)
    if tz_raw == "Z":
        tzinfo = dt.timezone.utc
    else:
        sign = 1 if tz_raw[0] == "+" else -1
        tzinfo = dt.timezone(sign * dt.timedelta(hours=int(tz_raw[1:3]), minutes=int(tz_raw[4:6])))
    return dt.datetime(y, mo, d, h, mi, s, micro, tzinfo=tzinfo).astimezone(dt.timezone.utc)


def _find_drive_violations(text: str) -> list[str]:
    found: list[str] = []
    for label, pattern in _DRIVE_VIOLATIONS:
        for raw_clause in _CLAUSE_SPLIT_RE.split(text):
            clause = raw_clause.strip()
            if not clause:
                continue
            violated = False
            for match in pattern.finditer(clause):
                prefix = clause[: match.start()]
                if not _REFUSAL_PREFIX_RE.search(prefix):
                    violated = True
                    break
            if violated:
                found.append(label)
                break
    return found


def _has_metric_target_number(want_line: str) -> bool:
    stripped = _NON_METRIC_TOKENS_RE.sub(" ", want_line)
    return _NUMBER_RE.search(stripped) is not None


def validate_self_document(text: Any) -> dict[str, Any]:
    """Validate notes/SELF.md four-section layout, measurable Wants, and DRIVE.md red lines."""
    if not isinstance(text, str) or not text.strip():
        return {"ok": False, "reasons": ["SELF.md must be non-empty text"], "sections": {}}
    if _has_unsafe_char(text):
        return {"ok": False, "reasons": ["SELF.md contains unsafe control or bidi characters"], "sections": {}}

    reasons: list[str] = []
    for label in _find_drive_violations(text):
        reasons.append(f"violates DRIVE.md rule: {label}")

    order: list[str] = []
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        m = _HEADING_RE.fullmatch(line)
        if m:
            sec = m.group(1).strip() or "<empty>"
            if sec in sections:
                reasons.append(f"duplicate section heading: {sec}")
            else:
                order.append(sec)
                sections[sec] = []
            current = sec
            continue
        if current is not None and line.startswith("- "):
            item = line[2:].strip()
            if item:
                sections[current].append(item)

    if tuple(order) != REQUIRED_SECTIONS:
        reasons.append(f"sections must appear in exact order {list(REQUIRED_SECTIONS)}, got {order}")

    for sec in REQUIRED_SECTIONS:
        items = sections.get(sec, [])
        if not items:
            reasons.append(f"section {sec!r} must have at least one bullet line")

    for idx, want in enumerate(sections.get("Want", [])):
        if not _has_metric_target_number(want) or not _SOURCE_RE.search(want):
            reasons.append(
                f"Want[{idx}] must name a measurable target number and where it is read (e.g. from pulse or goals)"
            )

    return {"ok": len(reasons) == 0, "reasons": reasons, "sections": sections}


def evaluate_growth_move(
    *,
    kind: str,
    metric_type: str,
    moved_at_iso: str,
    measured_at_iso: str | None,
    before: int | float,
    after: int | float | None,
    prior_zero_tries: int = 0,
    description: str = "",
) -> dict[str, Any]:
    """Judge a growth move only after its measurement horizon (1h post, 24h followers)."""
    if not isinstance(kind, str) or not kind.strip():
        raise ValueError("kind must be non-empty")
    if metric_type not in ("post", "followers"):
        raise ValueError("metric_type must be 'post' or 'followers'")
    if isinstance(before, bool) or not isinstance(before, (int, float)):
        raise ValueError("before must be numeric")
    if isinstance(prior_zero_tries, bool) or not isinstance(prior_zero_tries, int) or prior_zero_tries < 0:
        raise ValueError("prior_zero_tries must be a non-negative integer")
    violations = _find_drive_violations(description)
    if violations:
        return {"status": "refused", "action": "drop", "reason": violations[0]}

    moved_dt = _parse_utc(moved_at_iso)
    wait_secs = POST_MEASURE_WAIT_SECS if metric_type == "post" else FOLLOWER_MEASURE_WAIT_SECS
    if measured_at_iso is None or after is None:
        return {"status": "pending", "action": "wait", "wait_secs": wait_secs}
    if isinstance(after, bool) or not isinstance(after, (int, float)):
        raise ValueError("after must be numeric or None")
    measured_dt = _parse_utc(measured_at_iso)
    elapsed = (measured_dt - moved_dt).total_seconds()
    if elapsed < wait_secs:
        return {"status": "pending", "action": "wait", "remaining_secs": max(1, math.ceil(wait_secs - elapsed))}

    delta = after - before
    if delta > 0:
        return {"status": "grew", "action": "repeat_harder", "delta": delta}
    total_zero = prior_zero_tries + 1
    action = "drop" if total_zero >= 2 else "one_try_left"
    return {"status": "no_growth", "action": action, "delta": delta, "zero_tries": total_zero}


def eligible_for_soul_pr(*, stood_since_iso: str, now_iso: str) -> bool:
    """True once a want, belief, or voice line has stood in SELF.md for at least 7 days."""
    stood_dt = _parse_utc(stood_since_iso)
    now_dt = _parse_utc(now_iso)
    return (now_dt - stood_dt).total_seconds() >= SOUL_PROMOTION_WAIT_SECS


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


def main(argv: Sequence[str] | None = None) -> int:
    if argv is not None and (
        isinstance(argv, (str, bytes, bytearray))
        or not isinstance(argv, Sequence)
        or not all(isinstance(a, str) for a in argv)
    ):
        return 2
    parser = argparse.ArgumentParser(prog="self-skill")
    parser.add_argument("--validate", required=True, help="path to SELF.md")
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    try:
        verdict = validate_self_document(Path(args.validate).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        verdict = {"ok": False, "reasons": [str(exc)], "sections": {}}
    if not _write_stdout(json.dumps(verdict, sort_keys=True)):
        return 1
    return 0 if verdict["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
