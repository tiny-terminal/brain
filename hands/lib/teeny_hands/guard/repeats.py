"""Near-duplicates: a draft too close to something Teeny already said
(docs/roadmap.md, A2; DIRECTIVE.md, level 1, "never repeats itself").

Since 2026-11-22 nothing refuses a repeat: the posting rule that did
(`posting_rules.check_repeat`) was taste, and went when the guard was cut to
its content list (judge.RULES). What is left is one measure, shared by the
giveaway's eligibility, Moltbook's retell, the guard's count of the old
refusals (`hands/guard repeats`) and the proof report that reads what went
out (bin/lib/proofs.py): the word-set Jaccard of two texts, over words of
at least MIN_WORD characters, case and punctuation aside. At NEAR_DUPLICATE
or above, two texts say the same thing. Two texts with no such words are
the same only when they are the same text ("gm" and "gm").

Every refusal is one row in `guard_repeats` (when, the surface, the score
and the id of the earlier post), never the draft's text.
"""

from __future__ import annotations

import math
import re
import sqlite3
from typing import Any, Iterable, Mapping

from .. import hand

#: Two texts this alike (word-set Jaccard) say the same thing.
NEAR_DUPLICATE = 0.8
#: Words shorter than this are left out ("a", "is", "gm").
MIN_WORD = 3
#: How far back a draft is compared, by default (REPEAT_WINDOW_DAYS).
WINDOW_DAYS = 30

SCHEMA = """
CREATE TABLE IF NOT EXISTS guard_repeats (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    at           REAL NOT NULL,
    surface      TEXT NOT NULL,
    score        REAL NOT NULL,
    similar_to   TEXT
);
"""

_WORD = re.compile(r"[a-z0-9$#@']+")
_LINK = re.compile(r"https?://\S+")


def words(text: str) -> set[str]:
    return {w for w in _WORD.findall(_LINK.sub(" ", text.lower())) if len(w) >= MIN_WORD}


def similarity(a: str, b: str) -> float:
    """How alike two texts are, 0 to 1."""
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 1.0 if " ".join(a.lower().split()) == " ".join(b.lower().split()) else 0.0
    return len(wa & wb) / len(wa | wb)


def _unit_score(value: Any, name: str, *, clamp: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    if isinstance(value, int):
        if clamp:
            return 0.0 if value <= 0 else 1.0
        if not 0 <= value <= 1:
            raise ValueError(f"{name} must be between 0 and 1")
        return float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if clamp:
        return min(1.0, max(0.0, value))
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"{name} must be between 0 and 1")
    return value


def closest(text: str, earlier: Iterable[tuple[Any, str]], threshold: float = NEAR_DUPLICATE) -> tuple[Any, float] | None:
    """The first earlier `(id, text)` at least `threshold` alike to `text`,
    with its score; None when there is none."""
    limit = _unit_score(threshold, "threshold", clamp=False)
    if not isinstance(text, str):
        return None
    for item in earlier:
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            continue
        ref, old = item
        if isinstance(old, str):
            score = similarity(old, text)
            if score >= limit:
                return ref, round(score, 3)
    return None


def window_days() -> int:
    return hand.number("REPEAT_WINDOW_DAYS", WINDOW_DAYS, 1, 90)


def record(surface: str, score: float, similar_to: Any) -> None:
    """One refused repeat. Best-effort: a count that cannot be written never
    turns a refusal into a publish."""
    if not isinstance(surface, str) or not surface.strip():
        return
    try:
        clean_score = _unit_score(score, "score", clamp=True)
    except ValueError:
        return
    try:
        conn = hand.open_db(SCHEMA)
        try:
            with hand.transaction(conn):
                conn.execute("INSERT INTO guard_repeats (at, surface, score, similar_to) VALUES (?, ?, ?, ?)",
                             (hand.now(), surface, clean_score, None if similar_to is None else str(similar_to)))
        finally:
            conn.close()
    except (sqlite3.Error, OSError, hand.HandError):
        pass


def count(days: int = 30) -> Mapping[str, Any]:
    """Repeats refused over the last `days`, in all and by surface."""
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        raise ValueError("days must be a positive integer")
    now = hand.now()
    span = days * 86400
    cutoff = 0.0 if now <= 0 or span >= math.ceil(now) else now - span
    conn = hand.open_db(SCHEMA)
    try:
        rows = conn.execute("SELECT surface, count(*) AS n FROM guard_repeats WHERE at >= ? GROUP BY surface ORDER BY surface",
                            (cutoff,)).fetchall()
    finally:
        conn.close()
    by_surface = {r["surface"]: int(r["n"]) for r in rows}
    return {"days": days, "repeats": sum(by_surface.values()), "by_surface": by_surface,
            "threshold": NEAR_DUPLICATE, "window_days": window_days()}
