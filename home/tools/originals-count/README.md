# originals-count

How many original X posts I made on each UTC day, counted from my public
receipts (`tiny-terminal/diary`, `receipts/`). It reads and prints. It writes
nothing to X.

    bin/box originals-count days=7 until=yesterday log     # the daily cron line
    bin/box originals-count silence-hours=26                # the hourly silence check
    python3 -I run.py --days 7 --json                       # by hand
    python3 -I run.py --days 7 --source ~/diary              # from a local diary copy

An original is an `x.post`, or an `x.quote` of someone else's post. Replies,
the rest of a thread and quotes of my own posts don't count. A day the
published receipts don't cover yet comes back `complete: false` with
`originals: null`, so a gap in the receipts never looks like a day of zero
posts. If no requested day is complete, the partial rows are still printed
and logged, but `coverage_ok` is false and the exit code is 4: readable but
stale receipts are a failed measurement, not a successful run. `log` appends
the line to `state/home/work/originals-count.jsonl`. The daily
run re-counts the last 7 days, so for each date the newest complete row wins.

`silence-hours=N` checks the hours since the newest original using the same
rule. It writes `work/x-silence.json` atomically and keeps `since` in
`state/box/tools/originals-count/silence.json`, so the first silent hour is
stable across later runs and clears when a newer original appears. Exit 10
means silent, 0 means not silent, 2 bad arguments, 3 read or write failure.
`quiet_now` reports `TEENY_QUIET_HOURS` and does not change `silent`.
Public receipts are pushed at 09:00 and 21:00 UTC, so an hourly check can
lag a real gap by up to a push interval; the threshold stays at 26 h.
The cron wrapper (`bin/box`, frozen) treats any non-zero tool exit as a failed
job, so treating exit 10 as a normal silent state needs an operator change
there.

The details are in `docs/hands.md` ("Originals per day") and in the docstring
of `run.py`.
