"""Validator for hands/goals verbs, daily room calculation, and propose payloads."""

from __future__ import annotations

from typing import Any

DAILY_GOAL_TARGET = 3

VERB_KINDS: dict[str, str] = {
    "propose": "A",
    "check": "J",
    "list": "R",
    "rank": "R",
    "annecs": "R",
    "room": "R",
}

ALLOWED_FLAGS = frozenset({"--limit", "--source", "--status", "--help"})


def classify_goals_verb(verb: str) -> dict[str, Any]:
    """Classify a hands/goals verb and whether the mind may invoke it directly."""
    if not isinstance(verb, str) or verb.strip() not in VERB_KINDS:
        raise ValueError(f"unknown hands/goals verb: {verb!r}")
    clean = verb.strip()
    kind = VERB_KINDS[clean]
    return {"verb": clean, "kind": kind, "mind_callable": kind in ("R", "A")}


def evaluate_goal_room(open_count: int, income_open: int = 0, target: int = DAILY_GOAL_TARGET) -> dict[str, Any]:
    """Model hands/goals room response and bin/act skip behavior when open >= target."""
    for name, val in (("open_count", open_count), ("income_open", income_open), ("target", target)):
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    if target < 1:
        raise ValueError("target must be at least 1")
    if open_count >= target:
        return {"why": f"{open_count} goals already open (target {target})", "skip_turn": True}
    return {
        "open": open_count,
        "target": target,
        "room": target - open_count,
        "income_open": income_open,
        "skip_turn": False,
    }


def validate_propose_payload(payload: Any) -> dict[str, Any]:
    """Validate hands/goals propose stdin JSON object."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    for field in ("instruction", "component", "channel", "family"):
        val = payload.get(field)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"missing_{field}")
    days = payload.get("deadline_days")
    if isinstance(days, bool) or not isinstance(days, int) or days <= 0:
        errors.append("invalid_deadline_days")
    check = payload.get("check")
    if not isinstance(check, dict):
        errors.append("missing_check_object")
    else:
        kind = check.get("kind")
        params = check.get("params")
        if not isinstance(kind, str) or not kind.strip():
            errors.append("missing_check_kind")
        if not isinstance(params, dict):
            errors.append("invalid_check_params")
    for opt in ("step", "first", "why"):
        if opt in payload and payload[opt] is not None and not isinstance(payload[opt], str):
            errors.append(f"invalid_{opt}")
    return {"ok": not errors, "errors": errors}
