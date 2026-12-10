#!/usr/bin/env python3
"""own-thread-pick: rank the replies under my own X posts worth answering.

A tool of Teeny's (issue #1024). It takes the replies under my own X posts
and returns which ones to answer, in order, so my answers land on the
replies that were going to continue -- a real question from a person, not a
one-emoji reply that was never going to come back.

  python3 run.py FILE

FILE is JSON:

  {"me": "<my account id, a non-empty string>", "answered_today": 4,
   "posts": {"<post_id>": "<my post text>"},
   "replies": [{"id": "...", "author_id": "...", "parent_id": "<post_id>",
                "text": "...", "created_at": "ISO8601 or an epoch number"}]}

It prints:

  {"answer": [{"id": "...", "parent_id": "...", "score": 6}],
   "skip": [{"id": "...", "score": -5, "why": "too_short"}],
   "budget_left": 8}

and exits 0. A missing or malformed input exits 2 and prints
{"error": "input_unreadable"}. The tool holds no key and never reads or
keeps anyone's text beyond the one call: it only returns ids and scores.

Scores, per reply:
  +3  it asks something: it contains "?" outside a URL, or it starts with
      who/what/why/how/when/where/can/do/does/is/are/will (case-insensitive;
      a contracted starter counts as its word: What's, How's — but not the
      n't form: "Can't wait ..." is praise, not a question, and neither
      is a chained one ("Can't've been easy" — the first suffix is "t"))
  +2  it has at least 8 words
  +1  it shares a word of 5 or more letters with my parent post
      (case-folded, URLs stripped; an apostrophe is not a letter, so
      "we're" is 4 letters and earns no bonus)
  -5  it has fewer than 3 words once emoji and handles are stripped and
      HTML entities (`&amp;`, `&lt;`, `&gt;`) are unescaped, or it is only
      a link
A link is https?://..., www...., or a bare domain with a path or query
(pump.fun/coin?ref=abc — the / or ? must follow a hostname, so an ellipsis
is not a link); a contraction counts as one word (What's). A `?` (or `!`,
`.`, `,`) that ends the sentence right after a link is the sentence's
punctuation, not part of the link, so `Any update on v1.5?` still asks
something; a `?` with something non-space after it stays a query
delimiter, and the whole link is stripped.
Worth answering means a score of 3 or more. At most 3 answers per parent
post, at most 12 answers a day under my own posts in total; ties go to the
older reply (a reply whose created_at will not parse sorts last among
ties). budget_left is 12 minus answered_today: the day's remaining
budget before this run's picks. A missing, non-numeric or non-finite
answered_today counts as 12, so the day is already spent.
"""
from __future__ import annotations

import html
import json
import math
import re
import sys
from datetime import datetime, timezone

DAY_CAP = 12
POST_CAP = 3
WORTH_ANSWERING = 3

QUESTION_STARTERS = frozenset({
    "who", "what", "why", "how", "when", "where",
    "can", "do", "does", "is", "are", "will",
})

#: A link: with a scheme, with www., or a bare domain with a path or query
#: (pump.fun/coin?ref=abc) — the `?` in one of those is not a question, and
#: its words are not the reply's words. The path or query delimiter only
#: counts after a hostname (two or more dot-separated labels), so an
#: ellipsis (`interesting...?`) is not a link: the old `\S*\.` let the
#: dots in it stand in for a hostname.
URL_RE = re.compile(r"https?://\S+|www\.\S+|[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+[/?]\S*")
HANDLE_RE = re.compile(r"@[A-Za-z0-9_]+")
WORD_RE = re.compile(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)*", re.UNICODE)


#: Sentence punctuation at the end of a link match is the sentence's, not
#: the link's: `Any update on v1.5?` ends with a question, and so does
#: `Did you see https://x.com/a?` — the bare-domain branch takes `?` as a
#: query delimiter even with nothing after it, and the scheme branch eats
#: it with the URL, so without this the question is stripped along with
#: the link and the reply scores 0 instead of 3.
_SENTENCE_END = "?!.,"


def strip_urls(text: str) -> str:
    def _drop(match: re.Match[str]) -> str:
        link = match.group(0)
        tail = ""
        while link and link[-1] in _SENTENCE_END:
            tail = link[-1] + tail
            link = link[:-1]
        return tail

    return URL_RE.sub(_drop, text)


def strip_handles(text: str) -> str:
    return HANDLE_RE.sub("", text)


def words(text: str) -> list[str]:
    """Letter-runs of the text, after URLs and handles are stripped.

    A contraction stays one word (What's, not what + s), so a two-word
    "What's up?" is too short. Emoji are not letters, so they never count
    as words. The X API escapes `&`, `<`, `>` as `&amp;`, `&lt;`, `&gt;`,
    and WORD_RE would count `amp`, `lt`, `gt` as words (`gm &amp; gn`
    is 2 words, not 3), so the text is unescaped first.
    """
    return WORD_RE.findall(strip_handles(strip_urls(html.unescape(text))))


def is_only_link(text: str) -> bool:
    if not URL_RE.search(text):
        return False
    return not WORD_RE.search(strip_urls(text))


def asks_something(text: str) -> bool:
    if "?" in strip_urls(text):
        return True
    found = words(text)
    if not found:
        return False
    # A contraction stays one word (What's), so the first word may be a
    # contracted starter: match the part before the apostrophe, straight
    # or curly, so "What's the plan ..." still counts as starting with
    # "what" (#1024) — and so do How's, Where's and Who's. But not the
    # n't form: "Can't wait ..." is praise, not a question, so when the
    # first contraction suffix is "t" there is no starter to match —
    # including a chained one: "Can't've" splits to ["Can", "t've"], so
    # the suffix is checked up to the next apostrophe, not the whole tail.
    parts = re.split(r"['\u2019]", found[0], 1)
    if len(parts) == 2:
        first_suffix = re.split(r"['\u2019]", parts[1], 1)[0].casefold()
        if first_suffix == "t":
            return False
    return parts[0].casefold() in QUESTION_STARTERS


def _letter_count(word: str) -> int:
    """Letters in a word — the apostrophe in a contraction is not one."""
    return len(word.replace("'", "").replace("\u2019", ""))


def shares_long_word(parent_text: str, reply_text: str) -> bool:
    # A contraction stays one word ("we're"), but its apostrophe is not
    # a letter: "we're" is 4 letters, not a five-letter word, so it earns
    # no shared-word bonus on either side.
    parent = {w.casefold() for w in words(parent_text)
              if _letter_count(w) >= 5}
    if not parent:
        return False
    reply = {w.casefold() for w in words(reply_text)
             if _letter_count(w) >= 5}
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


def _created_ts(value: object) -> float:
    """An epoch for a reply's created_at, or +inf when it will not parse.

    created_at arrives as an int epoch or an ISO string, sometimes both in
    one run: sorting the raw values raises TypeError and the whole run exits
    2 with input_unreadable, so no reply is ranked. An unparseable value
    sorts last among ties instead of sinking the run.
    """
    if isinstance(value, bool):
        return math.inf
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return math.inf
        return float(value) / 1000.0 if value > 1e11 else float(value)
    if isinstance(value, str):
        text = value.strip()
        if text:
            try:
                num = float(text)
            except ValueError:
                num = None
            if num is not None and math.isfinite(num):
                return num / 1000.0 if num > 1e11 else num
            try:
                when = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return math.inf
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            return when.timestamp()
    return math.inf


def parse_input(data: object) -> tuple[str, int, dict, list]:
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
    if not isinstance(me, str) or not me.strip():
        # Without me, a reply with no author_id is also None, and `!= me`
        # would count it as mine: the input is incomplete, say so.
        raise ValueError("me is a non-empty string (my account id)")
    answered = data.get("answered_today")
    if (isinstance(answered, bool) or not isinstance(answered, (int, float))
            or not math.isfinite(answered)):
        # A non-finite number (Infinity/NaN in the JSON) has no int: it
        # used to crash here instead of capping the day.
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
            "created_key": _created_ts(reply.get("created_at")),
            "score": score,
            "too_short": too_short,
        })

    answer: list[dict] = []
    skip: list[dict] = []
    per_post: dict[str, int] = {}

    ranked = sorted(
        (s for s in scored if s["author_id"] != me),
        key=lambda s: (-s["score"], s["created_key"], s["id"]),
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
    except (TypeError, ValueError, AttributeError, OverflowError):
        # OverflowError: math.isfinite on a very large JSON integer (a
        # 400-digit answered_today in parse_input, or created_at in
        # _created_ts) raises instead of returning False — the input is
        # unreadable, not a crash (exit 2 with JSON, never a traceback).
        print(json.dumps({"error": "input_unreadable"}))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
