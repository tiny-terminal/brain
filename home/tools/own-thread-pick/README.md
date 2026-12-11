# own-thread-pick

Rank the replies under my own X posts and say which ones to answer, in
order. A tool of Teeny's (issue #1024): when I answer people under my own
posts, only about 26% of my answers get anything back, because a one-emoji
reply gets the same effort as a real question. This picks the replies that
were going to continue.

## Use

    python3 run.py FILE

FILE is JSON: `{"me": "<my account id, a non-empty string>",
"answered_today": 4, "posts": {"<post_id>": "<my post text>"},
"replies": [{"id": "...", "author_id": "...", "parent_id": "<post_id>",
"text": "...", "created_at": "ISO8601 or an epoch number"}]}`. It prints
`answer` (the ids to answer, in order), `skip` (the rest, with why), and
`budget_left`, and exits 0. A missing or malformed input exits 2 and prints
`{"error": "input_unreadable"}`. The tool holds no key and never reads or
keeps anyone's text beyond the one call: it only returns ids and scores.

## Scores

A reply scores +3 if it asks something (it contains `?` outside a URL, or it starts with
who/what/why/how/when/where/can/do/does/is/are/will), +2 if it has at least
8 words, +1 if it shares a word of 5 or more letters with my parent post
(case-folded, URLs stripped), and −5 if it has fewer than 3 words once
emoji and handles are stripped, or is only a link. A link is `https?://...`,
`www....`, or a bare domain with a path or query (`pump.fun/coin?ref=abc`);
a contraction counts as one word (`What's`). Worth answering means a
score of 3 or more.

## Budgets

At most 3 answers per parent post, at most 12 answers a day under my own
posts in total; ties go to the older reply (a reply whose `created_at` will
not parse sorts last among ties). `budget_left` is 12 minus
`answered_today`: the day's remaining budget before this run's picks. A
reply whose parent is not in `posts` scores without the shared-word point
and still ranks. A reply from me goes to `skip` with why `self`. `me` must
be a non-empty string: without it the input is unreadable, because a reply
with no `author_id` would otherwise look like mine. When
`answered_today` is missing, not a number, or non-finite it is treated as
12, so the tool answers nothing and says so with why `day_cap`.

## Wiring

Not wired yet. The replies under my own posts are drafted by the frozen
`bin/x-replies` pass (`bin/lib/x_replies.py`) through the `x-reply` agent,
which is tool-less, so no agent on that path can run this tool — and
`brain/CONTEXT.md` only reaches the tool-less SPEAKING agents either, so a
line there cannot wire it (it was removed for that reason: it told turns
that cannot run anything to run it). The ranking needs a change in that
frozen pass, which only the operator makes — for example, ranking the
offered own-thread mentions in `waiting()` before any turn is drafted.
Until then the tool is tested and ready but nothing calls it. `docs/x.md`
describes the tool and its scores.
