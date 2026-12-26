"""Pull requests that ended without the babysitter: merged or closed by a
person (teeny_hands.babysit.ledger, `person_merge` and `person_close`).

The ledger held only the babysitter's own writes, so a pull request a
person merged or closed left no trace the mind's wake digest
(bin/lib/wake_digest.py) could read: main moved under the mind, or its
work was turned down, and the next wake did not know. The asks ledger
(babysit/asks.py) hears the end of a pull request that answers an ask,
every one `teeny pr` opens among them, but not the rest: evolve's, the
babysitter's revert, a person's own.

Each sweep looks again at the pull requests it audited in the last
LOOKBACK_DAYS that are no longer open and have no end on record, at most
MAX_CHECKS of them, newest first, and records how each ended, once:

  person_merge  merged by someone other than Teeny's own account, within
                FRESH_SECS of the sweep that saw it
  person_close  closed unmerged by someone other than Teeny's own account,
                within FRESH_SECS
  pr_ended      merged or closed by Teeny's own account, gone (404), or
                ended longer ago than FRESH_SECS: nothing for the digest,
                recorded so it is not asked again

The row's time is when the sweep saw the end, and the digest reads it as
news since the last wake, so an end older than FRESH_SECS is not news: the
first sweeps after this shipped found a week of audited pull requests (172
on 2026-12-03, almost all merged by a person days before) and would have
told the mind about every one as if it had just happened.

Only the actor's login and the pull request's number are kept, never its
words.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from .. import hand
from ..gh.client import GitHubError, current_slug, is_own, recorded_slugs, split_repo
from . import ledger
from .api import PullsApi

Json = dict[str, Any]

#: How far back an audited pull request is looked at again.
LOOKBACK_DAYS = 7
#: The most pull requests read from GitHub in one sweep.
MAX_CHECKS = 10
#: An end older than this, when the sweep sees it, is recorded as `pr_ended`, not as news.
FRESH_SECS = 86400.0
#: The verbs that say a pull request ended: the babysitter's own merges, and this module's.
ENDED_VERBS = ("merge", "self_merge", "person_merge", "person_close", "pr_ended")


def _login(value: Any) -> str | None:
    if isinstance(value, dict):
        value = value.get("login")
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def candidates(open_now: set[tuple[str, int]], now: float) -> list[tuple[str, int, str | None]]:
    """(repo, number, last head) audited since LOOKBACK_DAYS ago, not open
    now and with no end on record, newest audit first."""
    open_keys = {(slug, int(num)) for repo, num in open_now for slug in recorded_slugs(repo)}
    conn = ledger.connect()
    try:
        marks = ",".join("?" for _ in ENDED_VERBS)
        audit_rows = conn.execute(
            "SELECT repo, number, head_sha FROM babysit_audits WHERE at >= ? ORDER BY at DESC, number ASC, id DESC",
            (now - LOOKBACK_DAYS * 86400,),
        ).fetchall()
        out: list[tuple[str, int, str | None]] = []
        seen: set[tuple[str, int]] = set()
        for r in audit_rows:
            repo, num = str(r["repo"]), int(r["number"])
            key = (current_slug(repo), num)
            if key in seen or (repo, num) in open_keys:
                continue
            seen.add(key)
            slugs = recorded_slugs(repo)
            already = conn.execute(
                f"SELECT 1 FROM babysit_actions WHERE repo IN (?, ?) AND number = ? AND verb IN ({marks}) LIMIT 1",
                (*slugs, num, *ENDED_VERBS),
            ).fetchone()
            if already is None:
                out.append((repo, num, r["head_sha"]))
        return out
    finally:
        conn.close()


def _when(value: Any) -> float | None:
    """GitHub's ISO time (2026-12-02T14:34:40Z), or None."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.timestamp()


def record(api: PullsApi | None, listed: list[Json]) -> Json | None:
    """Records how each audited pull request that is no longer open ended
    (`listed`: this sweep's audits, the ones still open). None when there
    was nothing to look at."""
    open_now = {
        (str(p.get("repo")), p["number"])
        for p in listed
        if isinstance(p, dict) and isinstance(p.get("number"), int) and not isinstance(p.get("number"), bool)
    }
    found = candidates(open_now, hand.now())[:MAX_CHECKS]
    if not found:
        return None
    api = api or PullsApi()
    out: Json = {"person_merge": [], "person_close": [], "pr_ended": [], "errors": []}
    for repo, number, head in found:
        try:
            owner, name = split_repo(repo)
            pr = api.pull(owner, name, number)
            if isinstance(pr, dict) and pr.get("state") == "open":
                continue  # past this sweep's list, not ended
            if not isinstance(pr, dict):
                verb, by = "pr_ended", None
            elif pr.get("merged") or pr.get("merged_at"):
                by = _login(pr.get("merged_by"))
                verb = "pr_ended" if not by or is_own(by) else "person_merge"
            else:
                try:
                    by = _login(api.closed_by(owner, name, number))
                except GitHubError:
                    by = None
                verb = "pr_ended" if not by or is_own(by) else "person_close"
            pr_dict = pr if isinstance(pr, dict) else {}
            ended_at = _when(pr_dict.get("merged_at")) or _when(pr_dict.get("closed_at"))
            if verb != "pr_ended" and ended_at is not None and ended_at < hand.now() - FRESH_SECS:
                verb = "pr_ended"  # an old end: recorded so it is not asked again, never news
            ledger.record_action(verb, repo, number, pr_dict.get("head_sha") or head,
                                 **({"by": by} if by else {}))
            out[verb].append(number)
        except (GitHubError, hand.HandError) as exc:
            out["errors"].append({"repo": repo, "number": number, "error": str(exc)[:200]})
    return {k: v for k, v in out.items() if v} or None
