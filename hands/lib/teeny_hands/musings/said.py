"""What my raw voice said lately, word for word. hands/x asks `heard` before it
applies a style rule; it needs no Tinker for that, so this imports none."""

from __future__ import annotations

from collections.abc import Iterable

from .. import hand

SCHEMA = """
CREATE TABLE IF NOT EXISTS musings_said (
  text TEXT PRIMARY KEY,
  at REAL NOT NULL
);
"""
KEEP_DAYS = 3


def _clean_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    if any(0xD800 <= ord(ch) <= 0xDFFF or ch == "\x00" for ch in value):
        return None
    cleaned = value.strip()
    return cleaned or None


def heard(text: str) -> bool:
    """Whether my raw voice said exactly this in the last KEEP_DAYS."""
    cleaned = _clean_text(text)
    if cleaned is None:
        return False
    conn = hand.open_db(SCHEMA)
    try:
        since = hand.now() - KEEP_DAYS * 86_400
        return conn.execute("SELECT 1 FROM musings_said WHERE text = ? AND at >= ?", (cleaned, since)).fetchone() is not None
    finally:
        conn.close()


def keep(texts: Iterable[str]) -> None:
    if isinstance(texts, (str, bytes, bytearray)) or not isinstance(texts, Iterable):
        raise hand.HandError("texts must be a collection of strings")
    now = hand.now()
    rows: list[tuple[str, float]] = []
    seen: set[str] = set()
    for item in texts:
        cleaned = _clean_text(item)
        if cleaned is not None and cleaned not in seen:
            seen.add(cleaned)
            rows.append((cleaned, now))
    conn = hand.open_db(SCHEMA)
    try:
        with hand.transaction(conn):
            conn.execute("DELETE FROM musings_said WHERE at < ?", (now - KEEP_DAYS * 86_400,))
            if rows:
                conn.executemany("INSERT OR REPLACE INTO musings_said (text, at) VALUES (?, ?)", rows)
    finally:
        conn.close()
