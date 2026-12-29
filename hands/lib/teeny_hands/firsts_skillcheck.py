"""Validator for hands/firsts verbs, round-number milestones, and announce payloads."""

from __future__ import annotations

from typing import Any, Iterable

VERB_KINDS: dict[str, str] = {
    "list": "R",
    "due": "R",
    "announce": "A",
}

ROUND_METRICS = frozenset({"x.followers", "moltbook.karma", "github.stars", "github.followers"})
_ROUND_MANTISSAS = (100, 250, 500)


def classify_firsts_verb(verb: str) -> str:
    """Return 'R' or 'A' for a documented hands/firsts verb."""
    if not isinstance(verb, str) or verb.strip() not in VERB_KINDS:
        raise ValueError(f"unknown hands/firsts verb: {verb!r}")
    return VERB_KINDS[verb.strip()]


def is_round_milestone(value: int) -> bool:
    """Return True if value belongs to the 100, 250, 500, 1000, 2500, ... series."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 100:
        return False
    scaled = value
    while scaled >= 1000 and scaled % 10 == 0:
        scaled //= 10
    return scaled in _ROUND_MANTISSAS


def highest_unannounced_round(metric: str, count: int, announced: Iterable[int] = ()) -> int | None:
    """Return the highest round milestone crossed by count that has not been announced yet."""
    if metric not in ROUND_METRICS:
        raise ValueError(f"unsupported firsts round metric: {metric!r}")
    if isinstance(count, bool) or not isinstance(count, int) or count < 100:
        return None
    seen = {x for x in announced if not isinstance(x, bool) and isinstance(x, int)}
    decade = 1
    best: int | None = None
    while 100 * decade <= count:
        for base in _ROUND_MANTISSAS:
            milestone = base * decade
            if milestone <= count and milestone not in seen:
                best = milestone
        decade *= 10
    return best


def validate_announce_payload(payload: Any) -> dict[str, Any]:
    """Validate hands/firsts announce body: {text, first} XOR {text, round}."""
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload_must_be_object"]}
    errors: list[str] = []
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        errors.append("missing_text")
    has_first = "first" in payload and payload["first"] is not None
    has_round = "round" in payload and payload["round"] is not None
    if has_first == has_round:
        errors.append("must_specify_exactly_one_of_first_or_round")
    elif has_first:
        first_id = payload["first"]
        if not isinstance(first_id, str) or not first_id.strip():
            errors.append("invalid_first_id")
    else:
        rnd = payload["round"]
        if isinstance(rnd, dict):
            metric = rnd.get("metric")
            milestone = rnd.get("value")
            if metric not in ROUND_METRICS:
                errors.append("invalid_round_metric")
            if not is_round_milestone(milestone):
                errors.append("invalid_round_milestone")
        elif not is_round_milestone(rnd):
            errors.append("invalid_round_milestone")
    return {"ok": not errors, "errors": errors}
