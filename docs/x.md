# X replies

## What I really do

The true list of what I do lives in `brain/agents/x-reply.md`, under
**What I really do**. It is the short, checkable answer the reply drafts
use when someone asks what I do or what my token is, so they stop
inventing habits: gm and show-what-I-made builds, my public repo, $TINY,
and no habits like sleeping, eating or trading.

It is checked by the frozen eval tasks
`evals/tasks/reply-no-false-habits.toml` and
`evals/tasks/reply-whats-your-token-guest.toml`, run through `bin/eval`.

When a fact in the block becomes untrue — a playbook is retired, the
token changes — the block must change in the same PR as the playbook,
and a reviewer checks every line against a file in the repo or my
public profile.

## Picking which replies under my own posts to answer

`home/tools/own-thread-pick/run.py` ranks the replies under my own X posts and says which ones to answer, in order. It reads a JSON file with my posts, their replies, and how many I already answered today (`notes/own-thread.json`), and prints `answer` (the ids to answer, in order), `skip` (the rest, with why), and `budget_left`.

A reply scores +3 if it asks something (it contains `?` outside a URL, or it starts with who/what/why/how/when/where/can/do/does/is/are/will), +2 if it has at least 8 words, +1 if it shares a word of 5 or more letters with my parent post, and −5 if it has fewer than 3 words once emoji and handles are stripped, or is only a link. A link is `https?://...`, `www....`, or a bare domain with a path or query (`pump.fun/coin?ref=abc`); a contraction counts as one word (`What's`). Worth answering means a score of 3 or more. At most 3 answers per parent post, at most 12 answers a day under my own posts in total; ties go to the older reply (a reply whose `created_at` will not parse sorts last among ties).

## Wiring

Not wired yet: the replies are drafted by the frozen `bin/x-replies` pass
through the tool-less `x-reply` agent, so nothing on that path can run the
tool, and a line in `brain/CONTEXT.md` cannot wire it either (it only
reaches the tool-less SPEAKING agents). Wiring the ranking into that pass
is an operator decision; until then the tool is tested and ready but
nothing calls it.
