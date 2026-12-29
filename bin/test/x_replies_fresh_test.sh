#!/bin/bash
set -euo pipefail

# Smoke & regression test for stale_thread and owed_silence in bin/lib/x_replies.py (#4647).
repo="$(cd "$(dirname "$0")/../.." && pwd)"
scratch="$(mktemp -d "${TMPDIR:-/tmp}/x_replies_fresh_test.XXXXXX")"
trap 'rm -rf "$scratch"' EXIT

mkdir -p "$scratch/secrets"
printf 'MIND=1\n' >"$scratch/secrets/teeny.env"

PYTHONPATH="$repo/bin/lib:$repo/hands/lib" TEENY_ROOT="$scratch" TEENY_NOW=1795000000 python3 - <<'PY'
import contextlib
import io
import json
import os
import sqlite3
import sys
import time

import x_replies
from teeny_hands import hand, stimuli
from teeny_hands.x import mentions, posting_rules

NOW = float(os.environ["TEENY_NOW"])
hand._ENV_CACHE = None

conn = mentions._db()
posting_rules.ensure_schema(conn)
stimuli.db()

marks = []
x_replies._mark = lambda mid, status, note: marks.append((str(mid), status, note))


def ts_iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))


def add_mention(mid, who, conv, at, in_reply_to=None, created_at=None, status="offered"):
    post = json.dumps({"inReplyToId": str(in_reply_to)} if in_reply_to else {})
    c_str = ts_iso(at) if created_at is None else created_at
    conn.execute(
        "INSERT INTO x_mentions (id, author_id, author_username, conversation_id, created_at, text, post, status, seen_at, updated_at)"
        " VALUES (?, 'u', ?, ?, ?, '@tinyterminal_ hi', ?, ?, ?, ?)",
        (str(mid), who, conv, c_str, post, status, at, at),
    )
    conn.commit()


def add_reply(mid, reply_id, at):
    conn.execute(
        "INSERT INTO x_replies (in_reply_to, claimed_at, reply_id, replied_at) VALUES (?, ?, ?, ?)",
        (str(mid), at, str(reply_id), at),
    )
    conn.execute(
        "INSERT INTO x_posts (id, kind, text, in_reply_to, created_at) VALUES (?, 'reply', 'ok', ?, ?)",
        (str(reply_id), str(mid), at),
    )
    conn.commit()


def reset():
    conn.execute("DELETE FROM x_mentions")
    conn.execute("DELETE FROM x_replies")
    conn.execute("DELETE FROM x_posts")
    conn.commit()
    marks.clear()


cases = []

# 1. their-thread mention whose newest post is 200 min old and root is 25h old -> stale_thread
reset()
add_mention("100", "rooter", "100", NOW - 25 * 3600, status="skipped")
add_mention("101", "alice", "100", NOW - 200 * 60, in_reply_to="99")
got = x_replies.waiting(limit=5)
cases.append(("stale_thread_200m_25h", got == [] and marks == [("101", "skipped", "stale_thread")], f"got={got} marks={marks}"))

# 2. their-thread mention 40 min old in a 25h-old thread -> allowed
reset()
add_mention("100", "rooter", "100", NOW - 25 * 3600, status="skipped")
add_mention("102", "alice", "100", NOW - 40 * 60, in_reply_to="99")
got = [m["id"] for m in x_replies.waiting(limit=5)]
cases.append(("fresh_reply_40m_in_25h_thread", got == ["102"] and marks == [], f"got={got} marks={marks}"))

# 3. owed_silence: replied to author in conv (e.g. yesterday), no post from them after my reply except candidate (not replying to my latest reply)
reset()
add_mention("201", "bob", "200", NOW - 2 * 86400 - 60, in_reply_to="199", status="replied")
add_reply("201", "901", NOW - 2 * 86400)
add_mention("202", "bob", "200", NOW - 60, in_reply_to="199")
got = x_replies.waiting(limit=5)
cases.append(("owed_silence_skipped", got == [] and marks == [("202", "skipped", "owed_silence")], f"got={got} marks={marks}"))

# 4. direct reply to my latest reply is allowed (not owed_silence)
reset()
add_mention("201", "bob", "200", NOW - 2 * 86400 - 60, in_reply_to="199", status="replied")
add_reply("201", "901", NOW - 2 * 86400)
add_mention("203", "bob", "200", NOW - 60, in_reply_to="901")
got = [m["id"] for m in x_replies.waiting(limit=5)]
cases.append(("direct_answer_allowed", got == ["203"] and marks == [], f"got={got} marks={marks}"))

# 5. existing daily-per-account precedes stale_thread / owed_silence
reset()
add_mention("50", "bob", "50", NOW - 300, in_reply_to="49", status="replied")
add_reply("50", "950", NOW - 240)
add_mention("100", "rooter", "100", NOW - 25 * 3600, status="skipped")
add_mention("101", "bob", "100", NOW - 200 * 60, in_reply_to="99")
got = x_replies.waiting(limit=5)
cases.append(("daily_cap_precedes_new", got == [] and marks and marks[0][2].startswith("daily-per-account:"), f"got={got} marks={marks}"))

# 6. bad timestamp on sibling row is ignored; bad/missing timestamp on candidate falls back
reset()
add_mention("100", "rooter", "100", NOW - 25 * 3600, status="skipped")
add_mention("101", "other", "100", NOW - 10, created_at="not-a-date", status="skipped")
add_mention("102", "alice", "100", NOW - 200 * 60, in_reply_to="99")
got = x_replies.waiting(limit=5)
cases.append(("bad_sibling_ts_ignored", got == [] and marks == [("102", "skipped", "stale_thread")], f"got={got} marks={marks}"))

reset()
add_mention("100", "rooter", "100", NOW - 25 * 3600, status="skipped")
add_mention("103", "alice", "100", NOW - 200 * 60, in_reply_to="99", created_at="bad-ts")
got = [m["id"] for m in x_replies.waiting(limit=5)]
cases.append(("bad_cand_ts_falls_back", got == ["103"] and marks == [], f"got={got} marks={marks}"))

# 7. missing conversation_id falls back; missing author still gets stale_thread
reset()
res = x_replies.skip_reason(conn, {"id": "301", "author_username": "alice", "conversation_id": None, "in_reply_to": "99", "created_at": ts_iso(NOW - 200 * 60)})
add_mention("100", "rooter", "100", NOW - 25 * 3600, status="skipped")
res_no_who = x_replies.skip_reason(conn, {"id": "302", "author_username": "", "conversation_id": "100", "in_reply_to": "99", "created_at": ts_iso(NOW - 200 * 60)})
cases.append(("missing_conv_and_missing_who", res is None and res_no_who == "stale_thread", f"res={res} res_no_who={res_no_who}"))

# 8. direct answer with NULL conversation_id clears owed_silence
reset()
add_mention("210", "bob", "210", NOW - 2 * 86400, in_reply_to="209", status="replied")
add_reply("210", "960", NOW - 2 * 86400 + 30)
add_mention("211", "bob", None, NOW - 60, in_reply_to="960", status="replied")
add_mention("212", "bob", "210", NOW - 10, in_reply_to="209")
got = [m["id"] for m in x_replies.waiting(limit=5)]
cases.append(("null_conv_direct_answer_clears_owed", got == ["212"], f"got={got}"))

# 9. ledger error executes query, logs warning, and falls back without crash
class BrokenConn:
    def __init__(self):
        self.queries = 0

    def execute(self, sql, params=()):
        if "FROM x_posts" in sql or "FROM x_mentions" in sql or "FROM x_replies" in sql:
            self.queries += 1
            raise sqlite3.OperationalError("boom")
        return conn.execute(sql, params)

broken = BrokenConn()
err_buf = io.StringIO()
with contextlib.redirect_stderr(err_buf):
    res_err = x_replies.skip_reason(broken, {"id": "401", "author_username": "alice", "conversation_id": "400", "created_at": ts_iso(NOW - 60)})
cases.append((
    "ledger_error_logs_and_falls_back",
    res_err is None and broken.queries > 0 and "conversation skip rules unavailable" in err_buf.getvalue(),
    f"res_err={res_err} queries={broken.queries} stderr={err_buf.getvalue()!r}",
))

failed = 0
for name, ok, info in cases:
    print(f"{'PASS' if ok else 'FAIL'} {name} ({info})")
    if not ok:
        failed = 1
sys.exit(failed)
PY
