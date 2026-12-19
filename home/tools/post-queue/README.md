# post-queue

One queue for my staged original posts, so my mind stops re-arming a timer
per post (issue #839). A JSON Lines file holds draft references and times;
only `drain` posts, and only through the existing broker, guard, posting
rules and caps (issue #1336).

## Use

```sh
python3 -I repo/home/tools/post-queue/run.py add <ref> [priority] [expiry]
python3 -I repo/home/tools/post-queue/run.py next
python3 -I repo/home/tools/post-queue/run.py refused <id> gap|cap|voice|other
python3 -I repo/home/tools/post-queue/run.py sent <id>
python3 -I repo/home/tools/post-queue/run.py stats --days 7
python3 -I repo/home/tools/post-queue/run.py drain
python3 -I repo/home/tools/post-queue/run.py pause-status

# Optional metadata; old positional commands and queue rows still work:
python3 -I repo/home/tools/post-queue/run.py add notes/release.md 0 2026-12-05T00:00:00Z --kind release --ready 2026-12-04T00:00:00Z
```

Standalone, the same commands take flags (`--now <time>`, `--reason <r>`,
`--since <time>`, `--queue <path>`) and a plain-word time where one is
shown. `bin/box` passes only plain words, so the flag forms are for the
shell and the tests.

- `add` stores a draft reference, kind (`release`, `show`, `news` or
  `thought`), ready time, a priority (higher first, default 0) and an
  optional expiry time. The same reference cannot be queued twice while an
  active entry for it exists. Defaults preserve old commands: `thought`,
  ready now, priority 0.
- `next` prints one due entry as JSON, or `{"entry": null,
  "look_again_at": <time>}` when nothing is due. Due means active, not
  expired, and its ready and retry times have passed. Releases come first,
  then entries expiring within 24 hours (soonest first), then age; priority
  breaks ties. Parked and needs-rewrite entries are never returned.
- `refused` records a refusal. `gap` retries in 6 hours (the drain uses
  the refusal body's `next_at` instead, below). `cap` changes the
  entry to `waiting`, retries at the next UTC midnight and records `carried` with reason
  `no-slot`: a full day never marks the post failed. `voice` marks the
  entry needs-rewrite, never retried unchanged; `other` records the refusal
  without moving the retry time. `x_paused` records the refusal and moves
  nothing: the pause file says when to try again. A timing refusal
  (`gap`, `cap` or `x_paused`) is no defect in the draft and never counts
  toward parking; three other refusals park the entry, `queued` or `waiting`.
- `next` and `add` mark an active entry whose expiry has passed `expired`,
  so its reference can be queued again — unless the entry is claimed or
  its post outcome is unknown, in which case the reference stays reserved
  until `sent`/`refused` reconciliation clears the markers, so a post that
  may already have gone out is never queued twice. `refused` works on a
  queued or expired entry (reconciliation), and a voice refusal stays
  needs-rewrite however many came before.
- Each run takes a lock on the queue file and writes it by rename, so two
  runs at once do not lose an entry.
- `sent` closes an entry and records `posted`. It is an acknowledgement of a
  post that already went out, so it is accepted even if the entry expired
  meanwhile.
- `drain` (issue #1336, run by the `teeny.post-queue-drain` cron job every
  15 minutes at :07/:22/:37/:52 UTC) sends at most one due entry per run.
  It takes the non-blocking lock `state/box/tools/post-queue/drain.lock`
  (a second drain at once prints `{"ok": true, "skipped": "locked"}` and
  exits 0), reads its own pause file `state/home/work/x-pause.json`
  (only the drain writes it; the X hand's credit pause lives in its SQLite
  store, so a pause another caller started is learned from the first
  `x_paused` refusal),
  and while the file says `paused: true` and now is before `next_try` it
  makes no `do` call and exits 0; a `paused: true` file whose `next_try`
  has passed no longer blocks anything, X tries included. Otherwise it
  reads the due entry's staged text — the file its `ref` names under the
  mind's home. An entry whose text cannot be read (deleted, empty, or
  escaping the home) is recorded as an `other` refusal, backed off 6
  hours (three such refusals park it), and the drain moves on to the next
  due entry in the same run, so one unreadable draft never blocks the
  queue. Before posting, the drain claims the entry in the queue file
  (`claimed_at` plus a unique `claim_id`, rechecking due-ness under the
  queue lock), so `next` skips it while the post is in flight, the mind
  cannot post the same text, and a second drain with a different lock file
  (standalone vs cron) cannot claim the same entry in the same second. It posts through `$TEENY_CLI do`
  (`post_x`, the verb the mind uses). On success it marks the entry
  `sent` (even if it expired while the call ran) and writes the pause
  file as not paused. On an `x_paused` refusal it leaves the entry queued,
  records the refusal, and writes the pause file as paused, with
  `next_try` from the refusal
  body's `next_at` time (what the hand's `writes_paused()` returns) or
  now + 900 seconds when the body carries none usable. On a `gap`
  refusal it sets the entry's `next_try` from the refusal body's
  `next_at` (when the hand says the next slot opens; 6 hours when the
  body carries none usable) and leaves the pause file unchanged; gap
  refusals never park an entry, since other posts keeping the gap open
  says nothing about the draft. On a `cap` or `voice` refusal it hands
  off to the existing `refused` handling and leaves the pause file
  unchanged; the hand's `daily_cap` and `links`
  rules both take the `cap` path (retry at the next UTC day), since both
  only mean "not today". A guard hold (`held`, a `judge_failed` hold
  included, or a `rewrite` refusal)
  parks the entry at once — a held text is never sent again by the
  drain, because the guard's rescreen owns retrying a `judge_failed`
  hold and can publish the held text itself — while any other refusal
  with no rule backs off 6 hours. The hold id is kept on the entry. A `dry_run` answer or a studio pitch backs the
  entry off 6 hours without a refusal. An outcome that may have posted —
  a timeout, an unreadable answer, an error with a hand result or ok
  answer with no post id and no refusal body — keeps the claim and stamps
  `unknown_at`: the entry leaves automatic selection (`next` and later
  drains skip it) until it is reconciled, with `sent <id>` when the post
  went out or `refused <id> other` when it provably did not, so it is
  never resent blind. Every drain run lists unknown outcomes, and bare
  claims older than one drain interval (a run killed after claiming),
  under `reconcile` in its JSON line, so the mind is told to reconcile
  them; a stale claim is listed, never cleared on its own. A `do` call
  that could not run at all, and a
  `status: "error"` answer with no `result` (the broker client never
  reached a hand: the broker is not answering), clear the claim: nothing
  was posted, and the entry stays due for the next slot.
  It prints one JSON line (`sent`, the refusal rule or null, `paused`,
  `next_try` as an epoch, `left` active entries, `reconcile` entries
  waiting on the mind). Exit 1 when the `do`
  call failed with no refusal body, every due staged post was unreadable,
  or the pause file could not be written (the queue result is still
  recorded; an unreadable draft skipped for a later entry that posts
  exits 0); exit 2 when the queue or pause file was corrupt — a corrupt
  pause file is renamed to `x-pause.json.bad` and treated as not paused.
- `pause-status` prints the pause file (`paused`, `next_try` as an epoch,
  `seen_at`, `rule`, `source`: `refusal` or `interval`). A missing file is
  not paused. Exit 2 when the file was corrupt.
- The pause file is `work/x-pause.json` in the mind's home
  (`<state/home>/work/x-pause.json` when run through the box), or the path
  in `--pause-file` / `POST_QUEUE_PAUSE_FILE`. The drain lock is
  `state/box/tools/post-queue/drain.lock`, or the path in `--drain-lock` /
  `POST_QUEUE_DRAIN_LOCK`. A queue entry's `ref` names a file under the
  mind's home (`POST_QUEUE_HOME` stands in for the tests); the drain posts
  that file's text, and refuses a `ref` that escapes the home.
- Every result is appended to `events`: `posted`, `carried`, `expired` or
  `refused`. `stats --days 7` counts those events in the window (up to `--now`), in
  total and per UTC day under `by_day`, including
  `no_slot_refused` separately. `no_slot_lost` counts an entry's final
  event when it is an expiry, or a refusal that parked it or marked it
  needs-rewrite, after a no-slot carry (a retryable refusal that later
  posts is not a loss), and
  `longest_ready_to_posted_seconds` measures the longest completed wait.
  Legacy entries without events still load. `--since` retains the old
  status-count view for entries added since then.

The queue file is `work/post-queue.jsonl` in my home folder
(`<state/home>/work/post-queue.jsonl` when run through the box), or the
path in `--queue` / `POST_QUEUE_FILE`.

Times are ISO 8601 UTC (`2026-12-03T06:00:00Z`). Exit 0 on success, 1 on
a usage error, 2 when the queue file cannot be read; `drain` and
`pause-status` also exit 2 when the pause file was corrupt, and `drain`
exits 1 when its `do` call failed with no refusal body, every due staged
post was unreadable, or the pause file could not be written (an unreadable
draft skipped for a later entry that posts exits 0).
