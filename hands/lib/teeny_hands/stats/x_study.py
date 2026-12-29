"""What worked and what flopped on X, for the dream (bin/lib/scoreboard.py,
"x: what worked and what flopped"): the Moltbook study's counterpart.

Teeny's own X writes over 7 and 14 days, each with its latest measured row
(`board.x_writes`), grouped by kind and producer and, for originals, by
format: how many were measured, the average impressions and the average
engagements (likes + replies + reposts + quotes). Then the best and worst
originals of the 14 days with their words clipped, and who the replies
reached: how many accounts, and the regulars (answered on two days or more).

Counted in code from the ledger; nothing here is a model's number. Until
2026-11-23 the dream saw Moltbook's results by format but nothing of X's,
where most of Teeny's writing now goes.
"""

from __future__ import annotations

from datetime import datetime, timezone
import math
import sqlite3
from typing import Any, Iterable

from .. import hand
from . import board

DAY = 86400.0
WINDOWS = (7, 14)
#: The best and worst originals shown.
TOP = 3
#: Originals: what a stranger sees in a feed (a thread's later posts are not).
ORIGINALS = ("post", "quote")
TEXT_CHARS = 90
REGULARS_SHOWN = 8
#: Groups shown per table: the best and the worst, so a losing format is never cut.
GROUPS_SHOWN = 6

Json = dict[str, Any]


def _scrub(value: Any) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\x00", "")
    return text.encode("utf-8", "replace").decode("utf-8")


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return num if math.isfinite(num) else None


def _date_part(at: Any, fmt: str) -> str | None:
    ts = _finite(at)
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(ts, timezone.utc).strftime(fmt)
    except (OSError, OverflowError, ValueError):
        return None


def _clip(text: Any, most: int = TEXT_CHARS) -> str:
    if isinstance(most, bool) or not isinstance(most, int) or most <= 0:
        return ""
    cleaned = " ".join(_scrub(text).split())
    if len(cleaned) <= most:
        return cleaned
    if most <= 3:
        return cleaned[:most]
    return cleaned[: most - 3].rstrip() + "..."


def _avg(values: list[float]) -> int | float:
    finite = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)]
    value = round(sum(finite) / len(finite), 1) if finite else 0
    return int(value) if float(value).is_integer() else value


def _metric(w: Json, field: str, default: float = 0.0) -> float:
    got = _finite(w.get(field))
    return got if got is not None else default


def _finite_int(value: Any) -> int | None:
    got = _finite(value)
    return int(got) if got is not None else None


def _safe_board_writes(conn: sqlite3.Connection, since: float, until: float) -> list[Json]:
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if not {"x_posts", "x_post_metrics"} <= tables:
        return []
    cols = {r[1] for r in conn.execute("PRAGMA table_info(x_posts)")}
    fmt_col = "p.format" if "format" in cols else "NULL"
    exp_col = "p.experiment" if "experiment" in cols else "NULL"
    rows = conn.execute(
        "SELECT p.id, p.kind, p.text, p.created_at,"
        f" {fmt_col} AS format, {exp_col} AS experiment,"
        " m.checkpoint, m.likes, m.replies, m.reposts, m.quotes, m.impressions"
        " FROM x_posts p JOIN x_post_metrics m ON m.post_id = p.id"
        " JOIN (SELECT post_id, max(checkpoint) AS checkpoint FROM x_post_metrics WHERE likes IS NOT NULL"
        "       GROUP BY post_id) newest ON newest.post_id = m.post_id AND newest.checkpoint = m.checkpoint"
        " WHERE p.created_at >= ? AND p.created_at < ? ORDER BY p.created_at DESC",
        (since, until),
    ).fetchall()
    out: list[Json] = []
    for r in rows:
        counters = [_finite_int(r[k]) for k in ("likes", "replies", "reposts", "quotes")]
        result = sum(c or 0 for c in counters)
        scrubbed_text = _scrub(r["text"])
        item: Json = {
            "id": _scrub(r["id"]),
            "kind": _scrub(r["kind"]),
            "format": _scrub(r["format"]).strip() or None if r["format"] is not None else None,
            "experiment": _scrub(r["experiment"]).strip() or None if r["experiment"] is not None else None,
            "text": board._cut(scrubbed_text),
            "result": result,
            "checkpoint": _finite_int(r["checkpoint"]),
            "at": _finite(r["created_at"]),
        }
        views = _finite_int(r["impressions"])
        if views is not None:
            item["views"] = views
        out.append(item)
    return out


def _writes(conn: sqlite3.Connection, since: float, until: float) -> list[Json]:
    """Measured X writes in [since, until) with each write's producer and, for a
    reply, the account it answered (from x_mentions), when the ledger has them."""
    writes = _safe_board_writes(conn, since, until)
    if not writes:
        return []
    cols = {r[1] for r in conn.execute("PRAGMA table_info(x_posts)")}
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    mention_cols = {r[1] for r in conn.execute("PRAGMA table_info(x_mentions)")} if "x_mentions" in tables else set()
    can_join = "in_reply_to" in cols and {"id", "author_username"} <= mention_cols
    producer = "p.producer" if "producer" in cols else "NULL"
    who = "m.author_username" if can_join else "NULL"
    join = " LEFT JOIN x_mentions m ON m.id = p.in_reply_to" if can_join else ""
    extra = {
        _scrub(r[0]): (
            _scrub(r[1]).strip() or None if r[1] is not None else None,
            _scrub(r[2]).strip().lstrip("@") or None if r[2] is not None else None,
        )
        for r in conn.execute(f"SELECT p.id, {producer}, {who} FROM x_posts p{join} WHERE p.created_at >= ?", (since,))
    }
    for w in writes:
        w["producer"], w["to"] = extra.get(w["id"], (None, None))
    return writes


def _group_line(label: str, writes: list[Json]) -> str:
    views = [v for w in writes if (v := _finite(w.get("views"))) is not None]
    results = [_metric(w, "result") for w in writes]
    return f"{_scrub(label)} n={len(writes)} avg views {_avg(views) if views else '-'} eng {_avg(results)}"


def _groups(writes: Iterable[Json], key) -> list[tuple[str, list[Json]]]:
    out: dict[str, list[Json]] = {}
    for w in writes:
        out.setdefault(_scrub(key(w)), []).append(w)
    return sorted(out.items(), key=lambda kv: -_avg([_metric(w, "result") for w in kv[1]]))


def _spread(groups: list, most: int = GROUPS_SHOWN) -> list:
    """A best-first list, cut to `most` by keeping its head and its tail."""
    if isinstance(most, bool) or not isinstance(most, int) or most <= 0:
        return []
    if len(groups) <= most:
        return list(groups)
    head = (most + 1) // 2
    tail = most - head
    return groups[:head] + (groups[-tail:] if tail > 0 else [])


def _post_line(w: Json) -> str:
    when = _date_part(w.get("at"), "%m-%d") or "??-??"
    view_num = _finite(w.get("views"))
    views = f", {int(view_num) if view_num.is_integer() else view_num} views" if view_num is not None else ""
    eng_num = _metric(w, "result")
    eng = int(eng_num) if float(eng_num).is_integer() else eng_num
    producer = _scrub(w.get("producer") or "").strip() or "legacy"
    fmt = _scrub(w.get("format") or "").strip() or "-"
    return f"{eng} eng{views} ({when}, {producer}, {fmt}): \"{_clip(w.get('text'))}\""


def summary(now: float | None = None) -> Json:
    if now is None:
        ts = hand.now()
    else:
        checked = _finite(now)
        if checked is None:
            raise ValueError("now must be a finite number")
        ts = checked
    conn = hand.db()
    try:
        by_window = {days: _writes(conn, ts - days * DAY, ts) for days in WINDOWS}
    finally:
        conn.close()
    return {"windows": by_window}


def summary_lines(got: Json | None = None) -> list[str]:
    """The study as short lines for the dream, one per window and group, best
    first (the best and worst of each table); then the reach of the replies,
    then the best and worst originals. The reply line comes before the
    examples, so a section cut from its end loses examples, not regulars.
    [] when nothing is measured."""
    got = summary() if got is None else got
    if not isinstance(got, dict) or not isinstance(got.get("windows"), dict):
        return []
    windows = got["windows"]
    lines: list[str] = []
    for days in WINDOWS:
        writes = [w for w in (windows.get(days) or []) if isinstance(w, dict)]
        if not writes:
            continue
        kinds = _spread(_groups(writes, lambda w: f"{w.get('kind') or 'unknown'}/{_scrub(w.get('producer') or '').strip() or 'legacy'}"))
        lines += [f"X by kind/producer, last {days}d: {_group_line(k, ws)}" for k, ws in kinds]
        originals = [w for w in writes if w.get("kind") in ORIGINALS]
        if originals:
            formats = _spread(_groups(originals, lambda w: _scrub(w.get("format") or "").strip() or "untagged"))
            lines += [f"X originals by format, last {days}d: {_group_line(k, ws)}" for k, ws in formats]
    replies = [w for w in (windows.get(min(WINDOWS)) or []) if isinstance(w, dict) and w.get("kind") == "reply"]
    if replies:
        days_of: dict[str, set[str]] = {}
        for w in replies:
            handle = _scrub(w.get("to") or "").strip().lstrip("@").lower()
            day = _date_part(w.get("at"), "%Y-%m-%d")
            if handle and day:
                days_of.setdefault(handle, set()).add(day)
        regulars = sorted((h for h, d in days_of.items() if len(d) >= 2), key=lambda h: (-len(days_of[h]), h))
        shown = ", ".join(f"@{h}" for h in regulars[:REGULARS_SHOWN])
        lines.append(f"X replies, last {min(WINDOWS)}d: {len(replies)} measured to {len(days_of)} accounts;"
                     f" {len(regulars)} regulars (answered on 2+ days)" + (f": {shown}" if shown else ""))
    longest = [w for w in (windows.get(max(WINDOWS)) or []) if isinstance(w, dict)]
    originals = sorted(
        (w for w in longest if w.get("kind") in ORIGINALS),
        key=lambda w: (-_metric(w, "result"), -_metric(w, "views")),
    )
    if originals:
        lines += [f"X best original, last {max(WINDOWS)}d: {_post_line(w)}" for w in originals[:TOP]]
        worst = list(reversed(originals[TOP:]))[:TOP]
        lines += [f"X worst original, last {max(WINDOWS)}d: {_post_line(w)}" for w in worst]
    return lines
