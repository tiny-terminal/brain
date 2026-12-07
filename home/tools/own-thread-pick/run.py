#!/usr/bin/env python3
"""own-thread-pick: rank the replies under my own X posts worth answering.

A tool of Teeny's (issue #1024). It takes the replies under my own X posts
and returns which ones to answer, in order, so my answers land on the
replies that were going to continue -- a real question from a person, not a
one-emoji reply that was never going to come back.

  python3 run.py FILE

FILE is JSON:

  {"me": "<my account id>", "answered_today": 4,
   "posts": {"<post_id>": "<my post text>"},
   "replies": [{"id": "...", "author_id": "...", "parent_id": "<post_id>",
                "text": "...", "created_at": "ISO8601"}]}

It prints:

  {"answer": [{"id": "...", "parent_id": "...", "score": 6}],
   "skip": [{"id": "...", "score": -5, "why": "too_short"}],
   "budget_left": 8}

and exits 0. A missing or malformed input exits 2 and prints
{"error": "input_unreadable"}. The tool holds no key and never reads or
keeps anyone's text beyond the one call: it only returns ids and scores.

Scores, per reply:
  +3  it asks something: it contains "?" outside a URL, or it starts with
      who/what/why/how/when/where/can/do/does/is/are/will (case-insensitive)
  +2  it has at least 8 words
  +1  it shares a word of 5 or more letters with my parent post
      (case-folded, URLs stripped)
  -5  it has fewer than 3 words once emoji and handles are stripped, or
      it is only a link
Worth answering means a score of 3 or more. At most 3 answers per parent
post, at most 12 answers a day under my own posts in total; ties go to the
older reply. budget_left is 12 minus answered_today: the day's remaining
budget before this run's picks.
"""
from __future__ import annotations

import json
import re
import sys

DAY_CAP = 12
POST_CAP = 3
WORTH_ANSWERING = 3

QUESTION_STARTERS = frozenset({
    "who", "what", "why", "how", "when", "where",
    "can", "do", "does", "is", "are", "will",
})

URL_RE = re.compile(r"https?://\S+|www\.\S+")
HANDLE_RE = re.compile(r"@[A-Za-z0-9_]+")
WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)


def strip_urls(text: str) -> str:
    return URL_RE.sub("", text)


def strip_handles(text: str) -> str:
    return HANDLE_RE.sub("", text)


def words(text: str) -> list[str]:
    """Letter-runs of the text, after URLs and handles are stripped.

    Emoji are not letters, so they never count as words.
    """
    return WORD_RE.findall(strip_handles(strip_urls(text)))


def is_only_link(text: str) -> bool:
    if not URL_RE.search(text):
        return False
    return not WORD_RE.search(strip_urls(text))


def asks_something(text: str) -> bool:
    if "?" in strip_urls(text):
        return True
    found = words(text)
    return bool(found) and found[0].casefold() in QUESTION_STARTERS


def shares_long_word(parent_text: str, reply_text: str) -> bool:
    parent = {w.casefold() for w in words(parent_text) if len(w) >= 5}
    if not parent:
        return False
    reply = {w.casefold() for w in words(reply_text) if len(w) >= 5}
    return bool(parent & reply)


def score_reply(text: str, parent_text: str | None) -> tuple[int, bool]:
    """Return (score, too_short) for one reply against its parent post."""
    found = words(text)
    too_short = len(found) < 3 or is_only_link(text)
    score = 0
    if asks_something(text):
        score += 3
    if len(found) >= 8:
        score += 2
    if parent_text is not None and shares_long_word(parent_text, text):
        score += 1
    if too_short:
        score -= 5
    return score, too_short


def parse_input(data: object) -> tuple[str | None, int, dict, list]:
    if not isinstance(data, dict):
        raise ValueError("top level is not an object")
    posts = data.get("posts", {})
    if not isinstance(posts, dict):
        raise ValueError("posts is not an object")
    replies = data.get("replies", [])
    if not isinstance(replies, list):
        raise ValueError("replies is not a list")
    for reply in replies:
        if not isinstance(reply, dict) or not isinstance(reply.get("id"), str):
            raise ValueError("a reply is not an object with an id")
    me = data.get("me")
    answered = data.get("answered_today")
    if isinstance(answered, bool) or not isinstance(answered, (int, float)):
        answered_today = DAY_CAP
    else:
        answered_today = max(0, int(answered))
    return me, answered_today, posts, replies


def pick(data: object) -> dict:
    me, answered_today, posts, replies = parse_input(data)
    day_budget = max(0, DAY_CAP - answered_today)

    scored = []
    for reply in replies:
        text = reply.get("text") or ""
        if not isinstance(text, str):
            text = str(text)
        parent_text = posts.get(reply.get("parent_id"))
        if parent_text is not None and not isinstance(parent_text, str):
            parent_text = str(parent_text)
        score, too_short = score_reply(text, parent_text)
        scored.append({
            "id": reply["id"],
            "parent_id": reply.get("parent_id"),
            "author_id": reply.get("author_id"),
            "created_at": reply.get("created_at") or "",
            "score": score,
            "too_short": too_short,
        })

    answer: list[dict] = []
    skip: list[dict] = []
    per_post: dict[str, int] = {}

    ranked = sorted(
        (s for s in scored if s["author_id"] != me),
        key=lambda s: (-s["score"], s["created_at"], s["id"]),
    )
    for cand in ranked:
        if cand["too_short"]:
            skip.append({"id": cand["id"], "score": cand["score"],
                         "why": "too_short"})
        elif cand["score"] < WORTH_ANSWERING:
            skip.append({"id": cand["id"], "score": cand["score"],
                         "why": "below_threshold"})
        elif per_post.get(cand["parent_id"], 0) >= POST_CAP:
            skip.append({"id": cand["id"], "score": cand["score"],
                         "why": "post_cap"})
        elif len(answer) >= day_budget:
            skip.append({"id": cand["id"], "score": cand["score"],
                         "why": "day_cap"})
        else:
            answer.append({"id": cand["id"], "parent_id": cand["parent_id"],
                           "score": cand["score"]})
            per_post[cand["parent_id"]] = (
                per_post.get(cand["parent_id"], 0) + 1)

    for own in (s for s in scored if s["author_id"] == me):
        skip.append({"id": own["id"], "score": own["score"], "why": "self"})

    return {"answer": answer, "skip": skip, "budget_left": day_budget}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print(json.dumps({"error": "input_unreadable"}))
        return 2
    try:
        with open(args[0], encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        print(json.dumps({"error": "input_unreadable"}))
        return 2
    try:
        result = pick(data)
    except (TypeError, ValueError, AttributeError):
        print(json.dumps({"error": "input_unreadable"}))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
