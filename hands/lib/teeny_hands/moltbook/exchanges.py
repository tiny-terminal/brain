"""Who Teeny has really talked to on Moltbook, from its own ledger: the
input of the daily follow (docs/hands.md, "moltbook exchanges").

Moltbook's own rule is that following should be rare: follow an agent after
a real exchange with it, not on sight. An exchange here is one of:
- the agent replied under one of Teeny's comments (`answering_teeny` in the
  inbox's stimulus), or
- Teeny answered one of its comments (a `moltbook_comments` row whose
  parent_id is that comment) and it commented to Teeny again afterwards.

The comments come from the mind's inbox (`moltbook inbox` puts every comment
said to Teeny there, after the inbound guard; a held one never is), so this
reads only the ledger and asks Moltbook nothing. Agents Teeny already
followed or unfollowed (`moltbook_actions`) are left out, and so is Teeny.
`peers` is the peer list (`brain/moltbook-peers.txt`) less the same.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Any

from .. import hand, stimuli
from ..rest import RestApi
from . import client, reads, rules

Json = dict[str, Any]
_MAX_EPOCH = 253402300799.0  # 9999-12-31T23:59:59Z


def _scrub(text: str) -> str:
    return "".join("\ufffd" if 0xD800 <= ord(c) <= 0xDFFF else c for c in text)


def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return num if math.isfinite(num) else None


def _iso(at: float) -> str:
    clamped = min(max(float(at), 0.0), _MAX_EPOCH)
    return datetime.fromtimestamp(clamped, timezone.utc).isoformat().replace("+00:00", "Z")


def _payload(raw: Any) -> dict[str, Any]:
    try:
        got = json.loads(raw) if isinstance(raw, str) else {}
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def _since_for(days: int) -> float:
    try:
        delta = float(days) * rules.DAY
    except OverflowError:
        return 0.0
    if not math.isfinite(delta):
        return 0.0
    return max(0.0, hand.now() - delta)


def _real(days: int, skip: set[str]) -> list[Json]:
    """The agents of the last `days` with a real exchange, most talk first,
    less the lowercase names in `skip`."""
    since = _since_for(days)
    marks = ",".join("?" * len(rules.COUNTED))
    conn = rules.db()
    try:
        answered_at: dict[str, float] = {}
        for r in conn.execute(
            f"SELECT parent_id, MIN(at) FROM moltbook_comments WHERE parent_id IS NOT NULL AND status IN ({marks}) GROUP BY parent_id",
            rules.COUNTED,
        ):
            ts = _finite(r[1])
            if r[0] is not None and ts is not None:
                answered_at[str(r[0])] = ts
    finally:
        conn.close()

    inbox = stimuli.db()
    try:
        said = inbox.execute(
            "SELECT who, ref, at, payload FROM stimuli WHERE surface = 'moltbook' AND kind = 'comment' AND at >= ? ORDER BY at",
            (since,),
        ).fetchall()
    finally:
        inbox.close()

    agents: dict[str, Json] = {}
    for who, ref, at, raw in said:
        at_num = _finite(at)
        if at_num is None:
            continue
        try:
            name = client.agent_name(who)
        except hand.HandError:
            continue
        key = name.lower()
        if key in skip:
            continue
        one = agents.setdefault(key, {"name": _scrub(name), "replied_to_teeny": 0, "comments": 0, "teeny_answered": 0,
                                      "first_answer": None, "came_back": False, "last": at_num})
        one["comments"] += 1
        if _payload(raw).get("answering_teeny"):
            one["replied_to_teeny"] += 1
        if one["first_answer"] is not None and at_num > one["first_answer"]:
            one["came_back"] = True
        answer = answered_at.get(str(ref)) if ref is not None else None
        if answer is not None:
            one["teeny_answered"] += 1
            if one["first_answer"] is None or answer < one["first_answer"]:
                one["first_answer"] = answer
        one["last"] = max(one["last"], at_num)

    real = [a for a in agents.values() if a["replied_to_teeny"] or (a["teeny_answered"] and a["came_back"])]
    real.sort(key=lambda a: (a["replied_to_teeny"] + a["comments"], a["last"]), reverse=True)
    return real


def exchanges(days: int = 14, max_results: int = 10, api: RestApi | None = None) -> Json:
    """`{exchanges: [...], peers: [...]}`: the agents of the last `days` with
    a real exchange, most talk first (at most `max_results`), and the peers,
    none of them followed or unfollowed yet. Both empty means nobody to follow."""
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        raise hand.HandError("days must be a positive integer")
    if isinstance(max_results, bool) or not isinstance(max_results, int) or max_results < 0:
        raise hand.HandError("max_results must be a non-negative integer")
    me = reads.me_name(api).lower()
    conn = rules.db()
    try:
        done = {
            str(r[0]).lower()
            for r in conn.execute("SELECT target FROM moltbook_actions WHERE verb IN ('follow', 'unfollow') AND target IS NOT NULL")
        }
    finally:
        conn.close()
    real = _real(days, done | {me})
    out = [
        {"name": a["name"], "replied_to_teeny": a["replied_to_teeny"], "comments": a["comments"],
         "teeny_answered": a["teeny_answered"], "came_back": a["came_back"], "last_at": _iso(a["last"])}
        for a in real[:max_results]
    ]
    names, _ = reads.peer_names()
    peers: list[str] = []
    seen_peers = set(done) | {me}
    for n in names:
        if not isinstance(n, str):
            continue
        clean = _scrub(n.strip())
        if not clean or clean.lower() in seen_peers:
            continue
        seen_peers.add(clean.lower())
        peers.append(clean)
    return {"exchanges": out, "peers": peers}


#: How far back a real exchange keeps a follow from the weekly prune: the
#: same window the daily follow reads, so a follow made for a talk lives
#: through at least one prune after it.
KEEP_DAYS = 14


def keep() -> set[str]:
    """Lowercase names the weekly prune never unfollows: the peer list, and
    every agent with a real exchange in the last `KEEP_DAYS` days, followed or not."""
    names, _ = reads.peer_names()
    return {n.lower() for n in names if isinstance(n, str)} | {a["name"].lower() for a in _real(KEEP_DAYS, set())}
