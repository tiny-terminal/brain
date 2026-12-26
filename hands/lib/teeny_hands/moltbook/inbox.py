"""What people said back to Teeny on Moltbook, into Teeny's mind
(docs/hands.md, "moltbook inbox").

Moltbook has no mentions timeline, so `scan` walks the comment trees of the
posts Teeny is part of: its own recent posts (every comment on them is said
to Teeny) and the posts it commented on (only replies under Teeny's own
comments are). Each one by someone else is screened by the inbound guard and,
when allowed, added to the stimuli inbox once: `moltbook · comment`, ref the
comment id, with the post and parent ids `comment_moltbook` needs to answer,
its `depth` in the tree and whether it `can_answer` (Moltbook draws five levels).
A comment the guard held is kept in `moltbook_held`, as X keeps a held
mention, and left for the hold's review: the guard's re-screen returns it
to the inbox (`release_held`) once it finds it clean.

Reads only; it answers nobody. Re-running it is free: a comment already in
the inbox, or already held, is passed over before the guard sees it again
(2026-11-13: one held comment was screened and held anew on every run, a
dozen pending holds for one comment).

A comment on Teeny's own post is also owed an answer (owed.py): the scan
keeps its `moltbook_owed` row (waiting, held, answered when Teeny's answer is
under it in the thread, declined at the last drawn level or once gone), and
offers a waiting one the mind already read and left back to the mind after
its back-off (`again` counts them). Teeny's own posts are walked up to
`max_own` (30) of the last `days`, the posts it commented on up to `max_posts`.

Each scan first sweeps the challenges nobody answered (expiry.py): past their
expiry they are marked `expired`, and the beat is told once that the write
stands, so it does not write it again (`challenges_expired`, `challenges_told`).
"""

from __future__ import annotations

import json
import math
from typing import Any, Mapping

from .. import hand, stimuli
from ..rest import RestApi
from . import expiry, owed, reads, rules
from .actions import _author, _depths, _walk

Json = dict[str, Any]

#: Teeny's own posts a scan walks, newest first. Its comments on others'
#: posts are walked up to `max_posts`; its own posts are where it owes
#: answers, so more of them are read (eight posts a day is three days).
MAX_OWN = 30
#: A post's comments as one read returns them; a thread this full may hold
#: more, so its missing comments are not taken as gone.
PAGE = 100
_SQLITE_MAX_INT = (1 << 63) - 1


def _scrub(value: Any) -> Any:
    if isinstance(value, str):
        return "".join("\ufffd" if 0xD800 <= ord(c) <= 0xDFFF else c for c in value)
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    if isinstance(value, dict):
        return {_scrub(k): _scrub(v) for k, v in value.items()}
    return value


def _clean_id(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value.strip():
        return _scrub(value.strip())
    return None


def _since_for(days: int) -> float:
    try:
        delta = float(days) * 86400.0
    except OverflowError:
        return 0.0
    if not math.isfinite(delta):
        return 0.0
    return max(0.0, hand.now() - delta)


def _screen(text: str, context: Mapping[str, Any]) -> Any:
    """The inbound guard's verdict. Imported by name, so a test can stand in
    for the other hand's gate."""
    from ..guard.gate import inbound

    return inbound(text, surface="moltbook", context=dict(context))


def _posts(conn, since: float, max_posts: int, max_own: int = MAX_OWN) -> dict[str, bool]:
    """post id -> whether it is Teeny's own, newest first."""
    counted = ",".join("?" * len(rules.COUNTED))
    own = (
        conn.execute(
            f"SELECT post_id FROM moltbook_posts WHERE post_id IS NOT NULL AND post_id != '' AND at >= ? AND status IN ({counted})"
            " ORDER BY at DESC LIMIT ?",
            (since, *rules.COUNTED, max_own),
        ).fetchall()
        if max_own > 0
        else []
    )
    joined = (
        conn.execute(
            f"SELECT post_id, MAX(at) AS at FROM moltbook_comments WHERE post_id IS NOT NULL AND post_id != '' AND at >= ? AND status IN ({counted})"
            " GROUP BY post_id ORDER BY at DESC LIMIT ?",
            (since, *rules.COUNTED, max_posts),
        ).fetchall()
        if max_posts > 0
        else []
    )
    out: dict[str, bool] = {_scrub(str(r["post_id"])): True for r in own}
    for row in joined:
        out.setdefault(_scrub(str(row["post_id"])), False)
    return out


def _known(conn, inbox, cid: str) -> bool:
    """Whether a comment was settled by an earlier scan: in the inbox, or held."""
    if conn.execute("SELECT 1 FROM moltbook_held WHERE comment_id = ?", (cid,)).fetchone():
        return True
    return inbox.execute("SELECT 1 FROM stimuli WHERE id = ?", (f"moltbook:comment:{cid}",)).fetchone() is not None


def _held_only(conn, inbox, cid: str) -> bool:
    """Held, and not (yet) released into the inbox."""
    return (conn.execute("SELECT 1 FROM moltbook_held WHERE comment_id = ?", (cid,)).fetchone() is not None
            and inbox.execute("SELECT 1 FROM stimuli WHERE id = ?", (f"moltbook:comment:{cid}",)).fetchone() is None)


def _keep_held(conn, cid: str, post_id: str, hold_id: int | None, payload: Json) -> None:
    safe_hold = hold_id if isinstance(hold_id, int) and not isinstance(hold_id, bool) else None
    with hand.transaction(conn):
        conn.execute("INSERT OR IGNORE INTO moltbook_held (comment_id, post_id, hold_id, at, payload) VALUES (?, ?, ?, ?, ?)",
                     (_scrub(cid), _scrub(post_id), safe_hold, hand.now(), json.dumps(_scrub(payload), ensure_ascii=False)))


def scan(days: int = 7, max_posts: int = 10, api: RestApi | None = None, max_own: int = MAX_OWN) -> Json:
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        raise hand.HandError("days must be a positive integer")
    if isinstance(max_posts, bool) or not isinstance(max_posts, int) or not 0 <= max_posts <= _SQLITE_MAX_INT:
        raise hand.HandError("max_posts must be a non-negative integer")
    if isinstance(max_own, bool) or not isinstance(max_own, int) or not 0 <= max_own <= _SQLITE_MAX_INT:
        raise hand.HandError("max_own must be a non-negative integer")
    conn = rules.db()
    try:
        known = stimuli.db()
        try:
            # Before any read, so a Moltbook outage never holds it back: the
            # challenges nobody answered, marked expired and told to the beat.
            swept = expiry.sweep(conn)
            me = reads.me_name(api).lower()
            posts = _posts(conn, _since_for(days), max_posts, max_own)
            added = held = seen = again = 0
            errors: list[str] = []
            for post_id, own in posts.items():
                try:
                    nodes = reads.comments(post_id, "new", PAGE, api, fresh=True).get("comments")
                    tree = list(_walk(nodes))
                    depths = _depths(nodes)
                except hand.HandError as exc:
                    errors.append(f"{post_id}: {exc}")
                    continue
                mine = {
                    cid for n, _ in tree
                    if (_author(n) or "").lower() == me and (cid := _clean_id(n.get("id"))) is not None
                }
                # comment id -> Teeny's first answer under it (None when accepted without an id), with when it was made.
                answers: dict[str, tuple[str | None, float | None]] = {}
                for node, parent in tree:
                    nid = _clean_id(node.get("id"))
                    pid = _clean_id(parent)
                    if pid is not None and nid is not None and nid in mine and pid not in answers:
                        answers[pid] = (nid, owed.epoch(node.get("created_at")))
                if own:
                    # An answer Moltbook hides until its challenge is answered is not in
                    # the thread, but the ledger has it (and the hand refuses a second).
                    for row in conn.execute(
                        f"SELECT parent_id, comment_id, at FROM moltbook_comments WHERE post_id = ? AND parent_id IS NOT NULL"
                        f" AND status IN ({','.join('?' * len(rules.COUNTED))}) ORDER BY at",
                        (post_id, *rules.COUNTED),
                    ):
                        pid = _clean_id(row["parent_id"])
                        if pid is None:
                            continue
                        ans_id = _clean_id(row["comment_id"])
                        raw_at = row["at"]
                        try:
                            ans_at = float(raw_at) if raw_at is not None and not isinstance(raw_at, bool) else None
                        except (TypeError, ValueError, OverflowError):
                            ans_at = None
                        if ans_at is not None and not math.isfinite(ans_at):
                            ans_at = None
                        answers.setdefault(pid, (ans_id, ans_at))
                for node, parent in tree:
                    author = _scrub(_author(node) or "")
                    cid = _clean_id(node.get("id"))
                    raw_text = node.get("content")
                    if cid is None or not isinstance(raw_text, str) or not raw_text.strip() or author.lower() == me:
                        continue
                    text = _scrub(raw_text)
                    clean_parent = _clean_id(parent)
                    said_to_teeny = (own and clean_parent is None) or (clean_parent is not None and clean_parent in mine)
                    if not said_to_teeny:
                        continue
                    seen += 1
                    depth = depths.get(cid, 1)
                    # Moltbook draws five levels; an answer below the last is never
                    # seen, so a comment at that level is read but cannot be answered.
                    payload: Json = {"post_id": post_id, "on_own_post": own, "depth": depth, "can_answer": depth < rules.MAX_REPLY_DEPTH}
                    if clean_parent is not None:
                        payload["parent_id"] = clean_parent
                        payload["answering_teeny"] = clean_parent in mine
                    if own:
                        owed.track(conn, cid, post_id, clean_parent, author or None, depth, owed.epoch(node.get("created_at")))
                        if cid in answers:
                            owed.answered(conn, cid, *answers[cid])
                    if _known(conn, known, cid):
                        if own and _held_only(conn, known, cid):
                            owed.held(conn, cid)  # held before its owed row was kept
                        elif own and owed.offer_again(conn, known, cid):
                            again += 1
                        continue
                    verdict = _screen(text, {"post_id": post_id, "comment_id": cid, "author": author})
                    if verdict.kind != "allow":
                        _keep_held(conn, cid, post_id, verdict.hold_id, payload)
                        if own:
                            owed.held(conn, cid)
                        held += 1
                        continue
                    if stimuli.add("moltbook", "comment", cid, text, who=author or None, payload=payload):
                        added += 1
                        if own:
                            owed.offered(conn, cid)
                if own and isinstance(nodes, list) and len(nodes) < PAGE:
                    owed.gone(conn, post_id, {nid for n, _ in tree if (nid := _clean_id(n.get("id"))) is not None})
            owed.expire(conn)
        finally:
            known.close()
    finally:
        conn.close()
    out: Json = {"posts": len(posts), "seen": seen, "added": added, "held": held, "again": again}
    if swept["expired"]:
        out["challenges_expired"] = swept["expired"]
        out["challenges_told"] = swept["told"]
    if errors:
        out["errors"] = errors
    return out


def release_held(context: Mapping[str, Any], text: str) -> bool:
    """A comment the guard held, into the inbox as `scan` would have added it,
    once the guard's re-screen found it clean: with the details the scan kept
    (its parent, depth and whether it can be answered), so an answer to a
    reply can be placed. False when the inbox already has it (an earlier
    release, or a hold of it from before scans kept held comments, cleared
    first). Later scans pass it over either way."""
    if not isinstance(context, Mapping):
        raise hand.HandError("release_held needs a context mapping")
    post_id = _clean_id(context.get("post_id"))
    cid = _clean_id(context.get("comment_id"))
    if post_id is None or cid is None:
        raise hand.HandError("release_held needs non-empty post_id and comment_id")
    if not isinstance(text, str) or not text.strip():
        raise hand.HandError("release_held needs comment text")
    raw_author = context.get("author")
    who = _scrub(raw_author.strip()) if isinstance(raw_author, str) and raw_author.strip() else None
    conn = rules.db()
    try:
        own = conn.execute(
            f"SELECT 1 FROM moltbook_posts WHERE post_id = ? AND status IN ({','.join('?' * len(rules.COUNTED))})",
            (post_id, *rules.COUNTED),
        ).fetchone()
        payload: Json = _scrub({**(owed.payload_of(conn, cid) or {}), "post_id": post_id, "on_own_post": own is not None})
        added = stimuli.add("moltbook", "comment", cid, _scrub(text), who=who, payload=payload)
        if added:
            owed.released(conn, cid)
        return added
    finally:
        conn.close()
