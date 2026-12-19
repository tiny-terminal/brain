#!/usr/bin/env python3
"""outage-asks: I ask a person once per dead channel, naming their one fix.

Three of my channels can each be blocked on a single action only a person
can take: my X credits run out (a 402 is a credit wall, not a retry
puzzle), my receipts stop matching their key, and my Moltbook writes stay
locked until a person runs `hands/moltbook unlock`. Nothing used to ask
for any of those where a person would see it. This tool judges the three
lanes hourly and opens one issue per outage, with the person's exact fix
in the title. I never close those issues; I stop asking once a lane
recovers, and a later outage opens a fresh ask.

    run.py [--dry-run]      judge the lanes, ask where one is down

With `--dry-run` I open nothing and write no state, but still print the
result. A lane counts as recovered only after its condition is false on
2 consecutive runs: the X pause flaps, so one clean probe is not enough.

What I read, confirmed in bin/lib/pulse.py and bin/lib/evolve_evidence.py
(the builder checked the schema before naming these fields):

- `"$TEENY_CLI" pulse '{"days": 1}'` for the 24-hour lanes and
  `pulse '{"days": 2}'` for Moltbook's 48 hours. Pulse carries `at`,
  `since`, `days`, `jobs`, `outcomes` and `audience`.
- x: `outcomes.x.posts.made` + `outcomes.x.replies.made` in the 1-day
  window (no `outcomes.x`, with "x" in `outcomes.nothing_recorded`,
  means nothing landed), and a refusal is only visible where an error
  text reached pulse: `outcomes.failing[].last_error` (bin/act
  playbooks) and the tick job's `last_beat_error` in `jobs`. A refusal
  containing `x_paused` or `402` there, with nothing landed for
  24 hours, is the lane down. Silence with no such refusal is
  `unknown`, not up: a normal `x_paused` refusal is recorded ok=true
  by bin/act and as a deferred result by tick, so pulse (frozen in
  `bin/`) does not carry it, and a quiet day cannot be told from a
  credit wall. The refusal text itself is never quoted into an ask.
- receipts: the `jobs` row with `job` = "receipts" (`teeny.receipts`):
  `runs` and `failed` in the 1-day window, `last` and `last_at`. No ok
  run (`runs` == `failed`) and at least 2 failed runs is the lane down.
- moltbook: `outcomes.moltbook.posts[].status` and
  `outcomes.moltbook.comments.by_status` in the 2-day (48-hour) window
  (no `outcomes.moltbook`, with "moltbook" in
  `outcomes.nothing_recorded`, means no post or comment landed). Only
  `posted`/`verified` rows count as landed; a challenge-failed or
  unanswered row is hidden from readers. Pulse shows at most 8 post
  rows and carries no full post count, so 8 shown rows with none
  accepted is `unknown`. Plus the `jobs` row with `job` =
  "moltbook-follow": its `last`/`last_at`/`runs`/`failed` are the only
  pulse sign that a follow-side job still lands while writes do not.
  Pulse carries no upvote or follow landing of mine, so that job row is
  a proxy (a successful run may follow nobody), and I say so in the
  evidence; a row missing any of those fields is `unknown`. No accepted
  or hidden write and no such sign is a quiet day, not a lock: up.

A lane whose field pulse does not carry is `unknown`: I name the missing
field in its evidence, open nothing for it, and still judge the others.

Before opening an ask I search my open issues for the lane's fixed title
prefix, so there is never more than one open ask per lane, and an ask
that already exists for this outage episode is adopted instead of
duplicated; an ask created before the lane last recovered belongs to an
older episode and does not silence a fresh outage. (`"$TEENY_CLI" call`
only reaches Moltbook reads, evals/services.toml, so the search is
`"$TEENY_CLI" gh issues`; the ask itself is
`"$TEENY_CLI" do '{"do": "open_issue", ...}'`, whose daily cap also
bounds this tool to at most 3 asks a day.) The search reads at most 100
open issues with no pagination, and the broker may clip rows and report
`omitted`; a non-match in such an incomplete answer is not absence, so
an ask is never opened blind after a failed or incomplete search. The
issue list itself can be cached for ten minutes (hands/gh), so a list
read just after an interrupted create may predate the ask it should
reconcile: before opening I persist a `pending_since` marker, cleared
only by a definitive answer (a number, a refusal, a rehearsal, or
issuance off). An `error` answer is not definitive: the create may have
landed and only its response been lost, so the marker stays for the
search to reconcile. While
that marker is younger than the cache lifetime and no ask is found, I
wait instead of risking a duplicate; after it, the search adopts the
ask if the create landed. The attempt itself is charged in that same
pre-dispatch write (`attempts` and `last_attempt_at` alongside the
marker), so a box stopped after the broker spent a slot but before
the answer was recorded cannot evade the retry bound: a later run
that finds no ask and a spent count enters the cooldown instead of
dispatching again. After 3 failed open attempts in one outage I
move the lane to `ask_failed` and retry only after 24 hours, when a
spent daily cap has reset. A rehearsed open (the broker's dry run) or
issuance turned off (`MIND_ISSUES_PER_DAY=0`) never reaches GitHub, so
the pre-dispatch charge is refunded for either and neither counts as
an attempt; a landed ask refunds it too. State is saved after each lane, so a
run stopped at the box deadline keeps the attempts and clean-run counts
it already earned.

I write only my state folder (`state/box/tools/outage-asks/`, my working
folder in the box: `state.json` and `lock`) and
`state/home/work/outage-asks.json`, the copy my mind reads
(OUTAGE_ASKS_STATE_DIR / OUTAGE_ASKS_WORK_FILE override those paths,
which is how my tests run me). A corrupt or unreadable state.json is
renamed to `state.json.bad-<timestamp>` and I start empty, adopting any
open ask by title before opening a new one; if it cannot be renamed
aside I stop rather than overwrite the only copy of the outage history.

Stdout is one JSON object, also written to the work copy:
{"ran_at", "lanes": {"x"|"receipts"|"moltbook":
{"status": "down|up|unknown", "since", "evidence", "issue", "attempts"}},
"opened": [issue numbers], "errors": [strings]}

Exit codes: 0 the run finished (some lanes may be down or unknown);
1 pulse failed, timed out after 60 s, or answered something that is not
JSON (nothing opened, state unchanged); 2 state could not be written
(any issue opened this run is listed on stderr); 3 another run holds
the lock.
"""
import datetime as dt
import fcntl
import json
import os
import re
import subprocess
import sys

LANES = ("x", "receipts", "moltbook")
REPO = "tiny-terminal/brain"
CALL_TIMEOUT_SECS = 60
MAX_ATTEMPTS = 3
CLEAN_RUNS_TO_RECOVER = 2
# hands/gh caches the open-issue list this long; a list read inside the
# window after an interrupted create may predate the ask (see above).
ISSUE_LIST_CACHE_SECS = 10 * 60

TITLES = {
    "x": "Needs a person: top up the X API credits (X silent since {since})",
    "receipts": "Needs a person: find the secrets/ key my receipts match (see #1046)",
    "moltbook": "Needs a person: run hands/moltbook unlock",
}
# The fixed part of each title: the identifier I search open issues by.
TITLE_PREFIXES = {
    "x": "Needs a person: top up the X API credits",
    "receipts": TITLES["receipts"],
    "moltbook": TITLES["moltbook"],
}
ACTIONS = {
    "x": "Top up my X API credits, so my posts and replies can land again.",
    "receipts": "Find the secrets/ key my receipts match (see #1046), so "
                "teeny.receipts can succeed again. Pulse shows me only run "
                "counts, so if the failure is not the key, that is the "
                "fault to chase instead.",
    "moltbook": "Run `hands/moltbook unlock`, so my Moltbook writes can "
                "land again.",
}


class PulseFailed(Exception):
    pass


class SearchFailed(Exception):
    pass


class AskRefused(PulseFailed):
    """A definitive refusal: the broker said no before creating anything,
    so the pending marker can clear. A bare `error` answer is not this:
    it can also mean the create landed and its response was lost."""


class AskNotSent(PulseFailed):
    """Nothing reached GitHub: a rehearsal, or issuance is off. Not an
    attempt, so it is never charged against the lane."""


def stamp(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        when = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    return when.astimezone(dt.timezone.utc)


def _timeout():
    raw = os.environ.get("OUTAGE_ASKS_TIMEOUT")
    try:
        value = float(raw) if raw else CALL_TIMEOUT_SECS
    except ValueError:
        return CALL_TIMEOUT_SECS
    return value if 0 < value <= CALL_TIMEOUT_SECS else CALL_TIMEOUT_SECS


def _unique_object(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("a key appears twice")
    return out


def _loads(text):
    return json.loads(text, object_pairs_hook=_unique_object)


def cli_call(argv, what):
    """One "$TEENY_CLI" call. Returns its JSON answer as a dict, or raises
    PulseFailed/SearchFailed naming what failed. A refusal is an answer
    with status != "ok", returned for the caller to judge."""
    cli = os.environ.get("TEENY_CLI", "bin/teeny")
    timeout = _timeout()
    try:
        proc = subprocess.run([cli, *argv], capture_output=True, text=True,
                              encoding="utf-8", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise PulseFailed(f"{what} timed out after {timeout:g}s") from None
    except UnicodeDecodeError:
        raise PulseFailed(f"{what} did not answer UTF-8 text") from None
    except OSError as exc:
        raise PulseFailed(f"could not run {cli} for {what}: {exc}") from None
    try:
        answer = _loads(proc.stdout)
    except (ValueError, RecursionError):
        raise PulseFailed(
            f"{what} did not answer JSON: {(proc.stdout + proc.stderr)[:200]}"
        ) from None
    if not isinstance(answer, dict):
        raise PulseFailed(f"{what} answered {type(answer).__name__}, not an object")
    if proc.returncode != 0 and answer.get("status") == "ok":
        raise PulseFailed(f"{what} exited {proc.returncode}: "
                          f"{(proc.stdout + proc.stderr)[:200]}")
    return answer


def read_pulse(days):
    answer = cli_call(["pulse", json.dumps({"days": days})], "pulse")
    if answer.get("status") != "ok":
        raise PulseFailed(f"pulse refused: {json.dumps(answer)[:200]}")
    return answer


# --- judging the lanes -------------------------------------------------------
# Each judge returns (verdict, evidence, since) where verdict is True (the
# lane's down condition holds), False (it does not) or None (unknown: pulse
# lacks a field the lane needs, named in the evidence).

def _is_count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _outcomes(pulse):
    outcomes = pulse.get("outcomes")
    return outcomes if isinstance(outcomes, dict) else None


def _nothing_recorded(outcomes, lane):
    missing = outcomes.get("nothing_recorded")
    return isinstance(missing, list) and lane in missing


def _job_row(pulse, name):
    jobs = pulse.get("jobs")
    if not isinstance(jobs, list):
        return None
    rows = [j for j in jobs if isinstance(j, dict) and j.get("job") == name]
    return rows[0] if len(rows) == 1 else None


def judge_x(pulse):
    outcomes = _outcomes(pulse)
    if outcomes is None:
        return None, "pulse has no outcomes, so I cannot tell what landed on X", None
    x = outcomes.get("x")
    if x is None:
        if not _nothing_recorded(outcomes, "x"):
            return None, "pulse outcomes has no x and does not name it in " \
                         "nothing_recorded", None
        landed = 0
    elif isinstance(x, dict):
        posts = x.get("posts") if isinstance(x.get("posts"), dict) else {}
        replies = x.get("replies") if isinstance(x.get("replies"), dict) else {}
        made = (posts.get("made"), replies.get("made"))
        if not all(_is_count(n) for n in made):
            return None, "pulse outcomes.x lacks posts.made/replies.made counts", None
        landed = made[0] + made[1]
    else:
        return None, "pulse outcomes.x is not an object", None
    if landed:
        return False, f"{landed} X post(s)/reply(ies) landed in the last 24 hours", None
    # Nothing landed for 24 hours. Down only with a credit refusal; the
    # refusal text pulse carries is outcomes.failing[].last_error and the
    # tick job's last_beat_error.
    refusals = []
    failing = outcomes.get("failing")
    for row in failing if isinstance(failing, list) else []:
        if isinstance(row, dict) and isinstance(row.get("last_error"), str):
            refusals.append((f"outcomes.failing {row.get('job')}", row["last_error"]))
    tick = _job_row(pulse, "tick")
    if tick and isinstance(tick.get("last_beat_error"), str) and tick["last_beat_error"]:
        refusals.append(("jobs tick last_beat_error", tick["last_beat_error"]))
    for where, text in refusals:
        if "x_paused" in text or "402" in text:
            since = parse_time(pulse.get("since"))
            # Name the source, never quote the diagnostic text into an ask.
            return True, (f"no X post or reply landed in the last 24 hours and "
                          f"{where} carries an x_paused/402 refusal"), since
    return None, ("no X post or reply landed in the last 24 hours, and pulse "
                  "carries no x_paused/402 refusal in outcomes.failing "
                  "last_error or the tick job's last_beat_error; a normal "
                  "x_paused refusal never reaches those fields (bin/ is "
                  "frozen), so a quiet day cannot be told from a credit "
                  "wall"), None


def judge_receipts(pulse):
    if not isinstance(pulse.get("jobs"), list):
        return None, "pulse has no jobs, so I cannot read teeny.receipts runs", None
    row = _job_row(pulse, "receipts")
    if row is None:
        return None, "pulse jobs has no single receipts row", None
    runs, failed = row.get("runs"), row.get("failed")
    if not (_is_count(runs) and _is_count(failed)) or failed > runs:
        return None, "pulse jobs receipts row lacks usable runs/failed counts", None
    last_at = row.get("last_at")
    if runs == 0:
        return False, (f"teeny.receipts had no runs in the last 24 hours "
                       f"(last {row.get('last')} at {last_at})"), None
    if failed >= 2 and failed == runs:
        since = parse_time(pulse.get("since"))
        return True, (f"teeny.receipts: {runs} run(s) in the last 24 hours, "
                      f"{failed} failed, none ok (last {row.get('last')} at "
                      f"{last_at})"), since
    return False, (f"teeny.receipts: {runs} run(s) in the last 24 hours, "
                   f"{failed} failed (last {row.get('last')} at {last_at})"), None


def judge_moltbook(pulse, now):
    outcomes = _outcomes(pulse)
    if outcomes is None:
        return None, "pulse has no outcomes, so I cannot tell what landed " \
                     "on Moltbook", None
    moltbook = outcomes.get("moltbook")
    accepted = hidden = 0
    posts_shown = 0
    if moltbook is None:
        if not _nothing_recorded(outcomes, "moltbook"):
            return None, "pulse outcomes has no moltbook and does not name it " \
                         "in nothing_recorded", None
    elif isinstance(moltbook, dict):
        posts = moltbook.get("posts")
        comments = moltbook.get("comments") if isinstance(
            moltbook.get("comments"), dict) else {}
        by_status = comments.get("by_status")
        if not isinstance(posts, list) or not isinstance(by_status, dict):
            return None, ("pulse outcomes.moltbook lacks posts/"
                          "comments.by_status"), None
        posts_shown = len(posts)
        for row in posts:
            status = row.get("status") if isinstance(row, dict) else None
            if not isinstance(status, str):
                return None, "pulse outcomes.moltbook.posts lacks a status", None
            if status in ("posted", "verified"):
                accepted += 1
            else:
                hidden += 1
        for status, count in by_status.items():
            if not _is_count(count):
                return None, ("pulse outcomes.moltbook.comments.by_status "
                              "lacks usable counts"), None
            if status in ("posted", "verified"):
                accepted += count
            else:
                hidden += count
    else:
        return None, "pulse outcomes.moltbook is not an object", None
    if accepted:
        return False, (f"{accepted} accepted Moltbook post(s)/comment(s) "
                       f"landed in the last 48 hours"), None
    if posts_shown >= 8:
        # Pulse shows at most 8 post rows and no full count; an accepted
        # post may sit beyond the shown rows.
        return None, ("pulse shows 8 Moltbook post rows, none accepted, "
                      "and carries no full post count, so an accepted "
                      "post may be beyond the shown rows"), None
    if hidden:
        since = parse_time(pulse.get("since"))
        return True, (f"no accepted Moltbook post or comment landed in the "
                      f"last 48 hours, and {hidden} write(s) are hidden "
                      f"(challenge failed or unanswered): writes are not "
                      f"landing"), since
    # Nothing landed at all in 48 hours. A lock is writes failing while
    # the follow side still lands; pulse's only sign of that side is the
    # moltbook-follow job row, a proxy: a successful run may follow
    # nobody, which the evidence says.
    if not isinstance(pulse.get("jobs"), list):
        return None, "pulse has no jobs, so I cannot read the moltbook-follow " \
                     "job that tells a lock from a quiet day", None
    row = _job_row(pulse, "moltbook-follow")
    if row is None:
        return None, "pulse jobs has no single moltbook-follow row", None
    missing = [k for k in ("last", "last_at", "runs", "failed")
               if row.get(k) is None]
    if missing or not (_is_count(row.get("runs"))
                       and _is_count(row.get("failed"))):
        return None, ("pulse jobs moltbook-follow row lacks "
                      + "/".join(missing or ["usable runs/failed counts"])), None
    last_at = parse_time(row.get("last_at"))
    if last_at is None:
        return None, "pulse jobs moltbook-follow row lacks a usable last_at", None
    follow_landed = (row["last"] != "error"
                     and now - last_at <= dt.timedelta(hours=48)
                     and row["runs"] > row["failed"])
    if follow_landed:
        since = parse_time(pulse.get("since"))
        return True, (f"no Moltbook post or comment landed in the last 48 "
                      f"hours, while the moltbook-follow job last ran ok "
                      f"at {row.get('last_at')} ({row['runs']} run(s), "
                      f"{row['failed']} failed); pulse carries no actual "
                      f"follow landing, so that job row is only a proxy "
                      f"that the follow side still works"), since
    return False, ("no Moltbook post or comment landed in the last 48 "
                   "hours and no moltbook-follow landing in 48 hours "
                   "either: a quiet day, not a lock"), None


# --- asking ------------------------------------------------------------------

def search_open_ask(lane, not_before=None):
    """The number of an already-open ask for LANE, or None. Raises
    SearchFailed: an ask is never opened blind after a failed search."""
    try:
        answer = cli_call(
            ["gh", "issues", json.dumps({"repo": REPO, "max": 100})],
            "issue search")
    except PulseFailed as exc:
        raise SearchFailed(str(exc)) from None
    if answer.get("status") != "ok":
        raise SearchFailed(f"issue search refused: {json.dumps(answer)[:200]}")
    rows = None
    for key in ("issues", "items", "result"):
        value = answer.get(key)
        if isinstance(value, list):
            rows = value
            break
        if isinstance(value, dict):
            for inner in ("issues", "items"):
                if isinstance(value.get(inner), list):
                    rows = value[inner]
                    break
        if rows is not None:
            break
    if rows is None:
        raise SearchFailed("issue search answer has no issues list I can read")
    prefix = TITLE_PREFIXES[lane]
    owner = REPO.split("/", 1)[0].lower()
    for row in rows:
        # Only my own ask counts: a matching title from anyone else must
        # not stand in for my notification and silence the lane.
        if (isinstance(row, dict) and isinstance(row.get("title"), str)
                and row["title"].startswith(prefix)
                and isinstance(row.get("user"), str)
                and row["user"].lower() == owner
                and _is_count(row.get("number")) and row["number"] > 0
                and row.get("state", "open") == "open"):
            created = parse_time(row.get("created_at"))
            if not_before is not None and created is not None \
                    and created < not_before:
                continue  # an older episode's ask, never closed by me
            return row["number"]
    omitted = answer.get("omitted")
    if (_is_count(omitted) and omitted > 0) or len(rows) >= 100:
        raise SearchFailed(
            "issue search answer is incomplete (100-row page or broker-"
            "clipped rows), so no match does not prove no ask exists")
    return None


def _issue_number(answer):
    """An issue number out of an open_issue answer, however it is nested."""
    stack = [answer]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            for key in ("number", "issue"):
                if _is_count(value.get(key)) and value[key] > 0:
                    return value[key]
            for key in ("url", "html_url"):
                match = re.search(r"/issues/(\d+)\b", str(value.get(key) or ""))
                if match:
                    return int(match.group(1))
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
    return None


def open_ask(lane, title, evidence):
    """Open the ask. Returns its number, or raises PulseFailed with the
    refusal. An ok answer with no number I can read is a failure here;
    the next run searches first, so it adopts rather than duplicates."""
    body = (f"{evidence}\n\n{ACTIONS[lane]}\n\n"
            f"I will stop asking once this lane recovers.\n")
    answer = cli_call(["do", json.dumps(
        {"do": "open_issue", "repo": REPO, "title": title, "text": body})],
        "open_issue")
    result = answer.get("result")
    if answer.get("dry_run") or (isinstance(result, dict)
                                  and result.get("dry_run")):
        raise AskNotSent("open_issue was only rehearsed (the broker's "
                         "dry run); nothing was sent to GitHub")
    if answer.get("status") != "ok":
        if "open_issue is off" in json.dumps(answer):
            raise AskNotSent("open_issue is off (MIND_ISSUES_PER_DAY); "
                             "nothing was sent to GitHub")
        if answer.get("status") == "error":
            # Ambiguous, like a timeout: the issue may have been created
            # and only the POST response lost. Raising PulseFailed (not
            # AskRefused) keeps the pending marker, so the next run waits
            # out the list cache and adopts instead of duplicating.
            raise PulseFailed(
                f"open_issue answered error, so the ask may or may not "
                f"have been created: {json.dumps(answer)[:200]}")
        raise AskRefused(f"open_issue refused: {json.dumps(answer)[:200]}")
    number = _issue_number(answer)
    if number is None:
        raise PulseFailed("open_issue answered ok with no issue number I can read")
    return number


# --- state -------------------------------------------------------------------

def state_dir():
    return os.environ.get("OUTAGE_ASKS_STATE_DIR") or os.getcwd()


def work_path():
    path = os.environ.get("OUTAGE_ASKS_WORK_FILE")
    if path:
        return path
    cli = os.environ.get("TEENY_CLI")
    base = os.path.join(os.path.dirname(cli), "..", "work") if cli else "work"
    return os.path.join(base, "outage-asks.json")


def fresh_lane():
    return {"phase": "up", "since": None, "issue": None, "attempts": 0,
            "clean_runs": 0, "recovered_at": None, "last_attempt_at": None,
            "pending_since": None}


def _quarantine(path, dry_run, now, errors, why):
    """Rename an unreadable/corrupt state aside and start empty, so the
    title search adopts any open ask before a new one opens. Returns
    None when the original cannot be preserved: overwriting it would
    turn a temporary read failure into permanent loss of the outage
    history (cooldowns, recovery cutoffs), so the run stops instead.
    A dry run writes nothing, so it just starts empty."""
    if dry_run:
        errors.append(f"{why}; a dry run writes nothing, starting empty")
        return {lane: fresh_lane() for lane in LANES}
    aside = f"{path}.bad-{now.strftime('%Y%m%dT%H%M%SZ')}"
    try:
        os.replace(path, aside)
    except OSError as rename_exc:
        errors.append(f"{why}; it could not be renamed aside "
                      f"({rename_exc}), so I stop rather than "
                      f"overwrite it")
        return None
    errors.append(f"{why}; renamed to {os.path.basename(aside)} "
                  f"and starting empty")
    return {lane: fresh_lane() for lane in LANES}


def load_state(path, dry_run, now, errors):
    """My stored lanes, or None when an existing state could neither be
    read nor preserved. Missing is empty; corrupt or unreadable is
    renamed aside and empty (see _quarantine)."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except FileNotFoundError:
        return {lane: fresh_lane() for lane in LANES}
    except OSError as exc:
        return _quarantine(path, dry_run, now, errors,
                            f"state could not be read ({exc})")
    try:
        value = _loads(raw.decode("utf-8"))
        lanes = value["lanes"]
        if not isinstance(lanes, dict):
            raise ValueError("lanes is not an object")
        out = {}
        for lane in LANES:
            row = lanes.get(lane) or {}
            if not isinstance(row, dict):
                raise ValueError(f"{lane} is not an object")
            merged = fresh_lane()
            merged.update({k: row[k] for k in merged if k in row})
            if merged["phase"] not in ("up", "down", "asked", "ask_failed",
                                       "recovered"):
                raise ValueError(f"{lane} phase {merged['phase']!r}")
            if not (_is_count(merged["attempts"])
                    and _is_count(merged["clean_runs"])):
                raise ValueError(f"{lane} counts are not counts")
            if merged["issue"] is not None and not (
                    _is_count(merged["issue"]) and merged["issue"] > 0):
                raise ValueError(f"{lane} issue is not a number")
            for key in ("since", "recovered_at", "last_attempt_at",
                        "pending_since"):
                if merged[key] is not None and parse_time(merged[key]) is None:
                    raise ValueError(f"{lane} {key} is not a timestamp")
            out[lane] = merged
        return out
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        return _quarantine(path, dry_run, now, errors,
                            f"state.json could not be parsed ({exc})")


def write_json(path, value):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = f"{path}.tmp-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(value, sort_keys=True) + "\n")
    os.replace(tmp, path)


# --- the run -----------------------------------------------------------------

def run(dry_run=False):
    folder = state_dir()
    lock_path = os.path.join(folder, "lock")
    lock_fh = None
    if not dry_run:
        os.makedirs(folder, exist_ok=True)
    if not dry_run or os.path.exists(lock_path):
        try:
            lock_fh = open(lock_path, "a+")
            fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(json.dumps({"error": "another outage-asks run holds the lock"}),
                  file=sys.stderr)
            return 3
        except OSError as exc:
            print(json.dumps({"error": f"lock could not be taken: {exc}"}),
                  file=sys.stderr)
            return 3
    try:
        return _run_locked(dry_run, folder)
    finally:
        if lock_fh is not None:
            lock_fh.close()


def _pending_is_fresh(state, now):
    pending = parse_time(state.get("pending_since"))
    return (pending is not None
            and now - pending < dt.timedelta(seconds=ISSUE_LIST_CACHE_SECS))


def _run_locked(dry_run, folder):
    errors = []
    try:
        pulse_1d = read_pulse(1)
        pulse_2d = read_pulse(2)
    except PulseFailed as exc:
        # Nothing opened, state unchanged.
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    now = parse_time(pulse_1d.get("at")) or dt.datetime.now(dt.timezone.utc)
    judged = {
        "x": judge_x(pulse_1d),
        "receipts": judge_receipts(pulse_1d),
        "moltbook": judge_moltbook(pulse_2d, now),
    }
    state_path = os.path.join(folder, "state.json")
    lanes_state = load_state(state_path, dry_run, now, errors)
    if lanes_state is None:
        print(json.dumps({"error": "state could not be read or preserved; "
                                   "nothing opened, state untouched",
                          "errors": errors}), file=sys.stderr)
        return 2
    opened = []
    out_lanes = {}

    for lane in LANES:
        verdict, evidence, since = judged[lane]
        state = lanes_state[lane]
        if verdict is None:
            # An unknown observation breaks the recovery streak: recovery
            # needs 2 consecutive clear runs.
            state["clean_runs"] = 0
            status = "unknown"
        elif verdict:
            if state["phase"] in ("up", "recovered"):
                state.update(phase="down", issue=None, attempts=0,
                             clean_runs=0, pending_since=None,
                             since=stamp(since) if since else stamp(now))
            # A down observation breaks the recovery streak in every
            # phase, ask_failed included: recovery needs 2 consecutive
            # clear runs, and a clear before this down does not count.
            state["clean_runs"] = 0
            if state["phase"] == "ask_failed":
                last_try = parse_time(state.get("last_attempt_at"))
                if last_try is None or now - last_try >= dt.timedelta(hours=24):
                    # A spent daily cap resets; try again once a day.
                    state.update(phase="down", attempts=0)
            elif state["phase"] == "recovered":
                state["phase"] = "down"
            status = "down"
            if state["phase"] == "down" and not dry_run:
                try:
                    adopted = search_open_ask(lane, parse_time(state.get("recovered_at")))
                except SearchFailed as exc:
                    errors.append(f"{lane}: {exc}")
                    adopted = None
                    state["phase"] = "down"  # try again next run, never blind
                else:
                    if adopted is not None:
                        state.update(phase="asked", issue=adopted,
                                     pending_since=None)
                    elif _pending_is_fresh(state, now):
                        # An earlier create may have landed without its
                        # acknowledgment reaching me, and this search's
                        # list can be cached from before it: a non-match
                        # proves nothing yet, so wait out the cache
                        # instead of filing a second live ask.
                        errors.append(
                            f"{lane}: an ask may already have been opened "
                            f"at {state['pending_since']} without its "
                            f"answer reaching me, and the issue list can "
                            f"be cached for ten minutes; waiting rather "
                            f"than risking a duplicate")
                    elif (state["attempts"] >= MAX_ATTEMPTS
                          and (parse_time(state.get("last_attempt_at"))
                               is None
                               or now - parse_time(state["last_attempt_at"])
                               < dt.timedelta(hours=24))):
                        # The count was charged before an earlier
                        # dispatch whose answer never got recorded
                        # (the search above found no landed ask, and
                        # the marker is past the cache window): the
                        # retry bound is spent, so enter the cooldown
                        # from that dispatch instead of opening again.
                        state["phase"] = "ask_failed"
                        errors.append(
                            f"{lane}: {MAX_ATTEMPTS} open attempts already "
                            f"charged and no ask landed; cooling down "
                            f"for 24 hours from the last attempt")
                    else:
                        if state["attempts"] >= MAX_ATTEMPTS:
                            # The 24-hour cooldown from the last
                            # charged dispatch has already been served.
                            state["attempts"] = 0
                        since_date = (state["since"] or stamp(now))[:10]
                        title = TITLES[lane].format(since=since_date)
                        # Persist the pending marker and charge the
                        # attempt in the same write, before the create:
                        # if the box stops mid-ask, the next run knows
                        # a create may have landed and that the slot
                        # was spent. No marker, no ask.
                        prev_last_attempt = state.get("last_attempt_at")
                        state["pending_since"] = stamp(now)
                        state["attempts"] += 1
                        state["last_attempt_at"] = stamp(now)
                        try:
                            write_json(state_path, {"lanes": lanes_state})
                        except OSError as exc:
                            state["pending_since"] = None
                            state["attempts"] -= 1
                            state["last_attempt_at"] = prev_last_attempt
                            errors.append(
                                f"{lane}: state could not be written "
                                f"before opening ({exc}); no ask opened")
                        else:
                            try:
                                number = open_ask(lane, title, evidence)
                            except AskNotSent as exc:
                                # Never reached GitHub: refund the
                                # pre-dispatch charge.
                                state["pending_since"] = None
                                state["attempts"] -= 1
                                state["last_attempt_at"] = prev_last_attempt
                                errors.append(f"{lane}: {exc}")
                            except AskRefused as exc:
                                # Already charged before dispatch.
                                state["pending_since"] = None
                                errors.append(f"{lane}: {exc}")
                                if state["attempts"] >= MAX_ATTEMPTS:
                                    state["phase"] = "ask_failed"
                            except PulseFailed as exc:
                                # Ambiguous: the create may have landed.
                                # Keep the marker so the next run waits
                                # out the list cache, then adopts. The
                                # attempt was charged before dispatch, so
                                # three ambiguous failures in a row enter
                                # the same 24-hour ask_failed cooldown as
                                # refusals (marker kept for reconciliation
                                # once it lifts), instead of a fourth
                                # create an hour later.
                                errors.append(f"{lane}: {exc}")
                                if state["attempts"] >= MAX_ATTEMPTS:
                                    state["phase"] = "ask_failed"
                            else:
                                # Landed: refund the charge, as before.
                                state["attempts"] -= 1
                                state["last_attempt_at"] = prev_last_attempt
                                state.update(phase="asked", issue=number,
                                             pending_since=None)
                                opened.append(number)
            elif state["phase"] == "down" and dry_run:
                evidence += " (dry run: no ask searched for or opened)"
        else:
            # The condition is false. An outage needs 2 clean runs in a row
            # before it counts as recovered; one clean read is a flap.
            if state["phase"] in ("down", "asked", "ask_failed"):
                state["clean_runs"] += 1
                if state["clean_runs"] >= CLEAN_RUNS_TO_RECOVER:
                    state.update(phase="recovered", issue=None, attempts=0,
                                 clean_runs=0, since=None,
                                 pending_since=None,
                                 recovered_at=stamp(now))
                    status = "up"
                    evidence += "; recovered after 2 clean runs"
                else:
                    status = "down"
                    evidence += (f"; clean run {state['clean_runs']} of "
                                 f"{CLEAN_RUNS_TO_RECOVER}, not recovered yet")
            elif state["phase"] == "recovered":
                state["phase"] = "up"
                status = "up"
            else:
                status = "up"
        out_lanes[lane] = {
            "status": status,
            "since": state["since"] if status == "down" else None,
            "evidence": evidence,
            "issue": state["issue"],
            "attempts": state["attempts"],
        }
        if not dry_run:
            # Save after each lane, so a box-deadline stop keeps the
            # attempt and clean-run counts earned so far.
            try:
                write_json(state_path, {"lanes": lanes_state})
            except OSError as exc:
                print(json.dumps({"error": f"state could not be written: {exc}",
                                  "opened": opened}), file=sys.stderr)
                return 2

    result = {"ran_at": stamp(now), "lanes": out_lanes,
              "opened": opened, "errors": errors}
    if not dry_run:
        try:
            write_json(state_path, {"lanes": lanes_state})
            write_json(work_path(), result)
        except OSError as exc:
            print(json.dumps({"error": f"state could not be written: {exc}",
                              "opened": opened}), file=sys.stderr)
            print(json.dumps(result, sort_keys=True))
            return 2
    print(json.dumps(result, sort_keys=True))
    return 0


def main(argv):
    if argv in ([], ["--dry-run"]):
        return run(dry_run=argv == ["--dry-run"])
    print("usage: run.py [--dry-run]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
