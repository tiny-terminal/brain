"""home/tools/outage-asks: I ask a person once per dead channel (issue #2887).

Each test runs the tool as the box would, with a fake `$TEENY_CLI` whose
`pulse`, `gh issues` and `do open_issue` answers the test puts in files.
The pulse fixtures use only fields bin/lib/pulse.py really carries:
`at`/`since`/`days`, `jobs` rows (job/last/last_at/runs/failed,
last_beat_error), and `outcomes` (x.posts.made, x.replies.made,
moltbook.posts, moltbook.comments.made, failing[].last_error,
nothing_recorded)."""
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "outage-asks" / "run.py"

FAKE_CLI = """#!/usr/bin/env python3
import json, os, sys, time
d = os.environ["FAKE_DIR"]
with open(os.path.join(d, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\\n")
def answer(name):
    code_path = os.path.join(d, name + ".code")
    code = int(open(code_path).read()) if os.path.exists(code_path) else 0
    sleep_path = os.path.join(d, name + ".sleep")
    if os.path.exists(sleep_path):
        time.sleep(float(open(sleep_path).read()))
    sys.stdout.write(open(os.path.join(d, name + ".json")).read())
    return code
argv = sys.argv[1:]
if argv[0] == "pulse":
    days = json.loads(argv[1])["days"] if len(argv) > 1 else 1
    sys.exit(answer(f"pulse{days}"))
if argv[0] == "gh":
    sys.exit(answer("search"))
if argv[0] == "do":
    sys.exit(answer("open"))
sys.exit(9)
"""

NOW = "2026-12-16T12:00:00Z"
SINCE_1D = "2026-12-15T12:00:00Z"
SINCE_2D = "2026-12-14T12:00:00Z"


def pulse(days=1, outcomes=None, jobs=None):
    return {"status": "ok", "at": NOW,
            "since": SINCE_1D if days == 1 else SINCE_2D, "days": days,
            "outcomes": outcomes if outcomes is not None else {},
            "jobs": jobs if jobs is not None else [], "audience": []}


def up_outcomes():
    return {"x": {"posts": {"made": 1}, "replies": {"made": 2}},
            "moltbook": {"posts": [{"at": "2026-12-16", "status": "posted"}],
                         "comments": {"made": 1, "by_status": {"posted": 1}}}}


def up_jobs():
    return [{"job": "receipts", "last": "ok", "last_at": NOW,
             "runs": 1, "failed": 0},
            {"job": "moltbook-follow", "last": "ok", "last_at": NOW,
             "runs": 1, "failed": 0}]


class OutageAsksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        cli = self.dir / "bin" / "teeny"
        cli.parent.mkdir()
        cli.write_text(FAKE_CLI)
        cli.chmod(0o755)
        self.cli = cli
        self.state_dir = self.dir / "state" / "box" / "tools" / "outage-asks"
        self.work = self.dir / "state" / "home" / "work" / "outage-asks.json"
        self.set_pulse(pulse(1, up_outcomes(), up_jobs()),
                       pulse(2, up_outcomes(), up_jobs()))
        self.set_answer("search", {"status": "ok", "issues": []})
        self.set_answer("open", {"status": "ok", "result": {"number": 2901}})

    def tearDown(self):
        self.tmp.cleanup()

    def set_answer(self, name, value, code=None, sleep=None):
        (self.dir / f"{name}.json").write_text(
            value if isinstance(value, str) else json.dumps(value))
        for suffix, content in (("code", code), ("sleep", sleep)):
            path = self.dir / f"{name}.{suffix}"
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.write_text(str(content))

    def set_pulse(self, one_day, two_day=None):
        self.set_answer("pulse1", one_day)
        self.set_answer("pulse2", two_day if two_day is not None else one_day)

    def env(self, **extra):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
               "TEENY_CLI": str(self.cli), "FAKE_DIR": str(self.dir),
               "OUTAGE_ASKS_STATE_DIR": str(self.state_dir),
               "OUTAGE_ASKS_WORK_FILE": str(self.work)}
        env.update(extra)
        return env

    def run_tool(self, *argv, **env):
        proc = subprocess.run([sys.executable, "-I", str(TOOL), *argv],
                              capture_output=True, text=True,
                              env=self.env(**env), timeout=60, cwd=self.dir)
        out = json.loads(proc.stdout) if proc.stdout.strip() else None
        return proc.returncode, out, proc.stderr

    def calls(self, verb=None):
        path = self.dir / "calls.jsonl"
        rows = [json.loads(l) for l in path.read_text().splitlines()] \
            if path.exists() else []
        return [r for r in rows if verb is None or r[0] == verb]

    def open_calls(self):
        return [json.loads(r[1]) for r in self.calls("do")]

    def state(self):
        return json.loads((self.state_dir / "state.json").read_text())

    def x_down(self):
        outcomes = up_outcomes()
        del outcomes["x"]
        outcomes["nothing_recorded"] = ["x"]
        outcomes["failing"] = [{"job": "bin/act gm", "failed_runs": 3,
                                "last_error": "402 x_paused: X API credits out"}]
        self.set_pulse(pulse(1, outcomes, up_jobs()),
                       pulse(2, up_outcomes(), up_jobs()))

    # --- the three lanes ----------------------------------------------------

    def test_x_silent_with_a_paused_refusal_opens_one_ask(self):
        self.x_down()
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["lanes"]["x"]["status"], "down")
        self.assertEqual(out["opened"], [2901])
        calls = self.open_calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["do"], "open_issue")
        self.assertEqual(calls[0]["repo"], "tiny-terminal/brain")
        self.assertTrue(calls[0]["title"].startswith(
            "Needs a person: top up the X API credits"), calls[0]["title"])
        self.assertIn("x_paused", calls[0]["text"])
        self.assertNotIn("credits out", calls[0]["text"])
        self.assertIn("I will stop asking once this lane recovers.",
                      calls[0]["text"])
        self.assertEqual(json.loads(self.work.read_text()), out)

    def test_running_twice_on_the_same_down_fixture_opens_once(self):
        self.x_down()
        self.run_tool()
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0)
        self.assertEqual(out["lanes"]["x"]["status"], "down")
        self.assertEqual(out["lanes"]["x"]["issue"], 2901)
        self.assertEqual(out["opened"], [])
        self.assertEqual(len(self.open_calls()), 1)

    def test_x_silent_without_a_refusal_is_unknown(self):
        outcomes = up_outcomes()
        del outcomes["x"]
        outcomes["nothing_recorded"] = ["x"]
        self.set_pulse(pulse(1, outcomes, up_jobs()),
                       pulse(2, up_outcomes(), up_jobs()))
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0)
        self.assertEqual(out["lanes"]["x"]["status"], "unknown")
        self.assertIn("frozen", out["lanes"]["x"]["evidence"])
        self.assertEqual(self.open_calls(), [])

    def test_receipts_with_no_ok_run_and_three_errors_opens_the_ask(self):
        jobs = up_jobs()
        jobs[0] = {"job": "receipts", "last": "error",
                   "last_at": "2026-12-16T11:00:00Z", "runs": 3, "failed": 3}
        self.set_pulse(pulse(1, up_outcomes(), jobs),
                       pulse(2, up_outcomes(), up_jobs()))
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["lanes"]["receipts"]["status"], "down")
        calls = self.open_calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["title"],
                         "Needs a person: find the secrets/ key my receipts "
                         "match (see #1046)")
        self.assertIn("#1046", calls[0]["text"])

    def test_moltbook_writes_locked_while_the_follow_side_lands(self):
        outcomes = up_outcomes()
        del outcomes["moltbook"]
        outcomes["nothing_recorded"] = ["moltbook"]
        self.set_pulse(pulse(1, up_outcomes(), up_jobs()),
                       pulse(2, outcomes, up_jobs()))
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["lanes"]["moltbook"]["status"], "down")
        calls = self.open_calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["title"],
                         "Needs a person: run hands/moltbook unlock")

    def test_moltbook_where_nothing_landed_is_up(self):
        outcomes = up_outcomes()
        del outcomes["moltbook"]
        outcomes["nothing_recorded"] = ["moltbook"]
        jobs = up_jobs()
        jobs[1] = {"job": "moltbook-follow", "last": "error",
                   "last_at": "2026-12-10T12:00:00Z", "runs": 1, "failed": 1}
        self.set_pulse(pulse(1, up_outcomes(), up_jobs()),
                       pulse(2, outcomes, jobs))
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0)
        self.assertEqual(out["lanes"]["moltbook"]["status"], "up")
        self.assertEqual(self.open_calls(), [])

    # --- dry run and where I write -------------------------------------------

    def test_dry_run_prints_the_json_and_writes_no_state(self):
        self.x_down()
        code, out, _ = self.run_tool("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["lanes"]["x"]["status"], "down")
        self.assertEqual(out["opened"], [])
        self.assertEqual(self.open_calls(), [])
        self.assertFalse(self.state_dir.exists())
        self.assertFalse(self.work.exists())

    def test_i_write_only_my_state_folder_and_the_work_copy(self):
        self.x_down()
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        written = {str(p.relative_to(self.dir))
                   for p in self.dir.rglob("*") if p.is_file()}
        allowed = {"bin/teeny", "calls.jsonl", "pulse1.json", "pulse2.json",
                   "search.json", "open.json",
                   "state/box/tools/outage-asks/state.json",
                   "state/box/tools/outage-asks/lock",
                   "state/home/work/outage-asks.json"}
        self.assertEqual(written, allowed)

    # --- when things go wrong -------------------------------------------------

    def test_pulse_nonzero_timeout_and_non_json_all_exit_1(self):
        for setup in (
                lambda: self.set_answer("pulse1", {"status": "error"}, code=1),
                lambda: self.set_answer("pulse1", "not json"),
                lambda: self.set_answer("pulse1", pulse(1), sleep=2)):
            self.set_pulse(pulse(1, up_outcomes(), up_jobs()),
                           pulse(2, up_outcomes(), up_jobs()))
            setup()
            code, out, err = self.run_tool(OUTAGE_ASKS_TIMEOUT="0.2")
            self.assertEqual(code, 1, (out, err))
            self.assertEqual(self.open_calls(), [])
            self.assertFalse((self.state_dir / "state.json").exists())

    def test_a_lane_pulse_cannot_judge_is_unknown_and_opens_nothing(self):
        # No jobs at all: receipts has no row to read. The other lanes are
        # still judged.
        self.set_pulse(pulse(1, up_outcomes(), None),
                       pulse(2, up_outcomes(), up_jobs()))
        # pulse() with jobs=None writes [], so drop the field by hand.
        answer = pulse(1, up_outcomes(), up_jobs())
        del answer["jobs"]
        self.set_answer("pulse1", answer)
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["lanes"]["receipts"]["status"], "unknown")
        self.assertIn("jobs", out["lanes"]["receipts"]["evidence"])
        self.assertEqual(out["lanes"]["x"]["status"], "up")
        self.assertEqual(self.open_calls(), [])

    def test_a_refused_open_issue_retries_then_gives_up_after_three(self):
        self.x_down()
        self.set_answer("open", {"status": "refused",
                                 "error": "daily cap reached"}, code=1)
        for attempt in (1, 2, 3):
            code, out, _ = self.run_tool()
            self.assertEqual(code, 0, out)
            self.assertEqual(out["lanes"]["x"]["status"], "down")
            self.assertIsNone(out["lanes"]["x"]["issue"])
            self.assertEqual(out["lanes"]["x"]["attempts"], attempt)
            self.assertTrue(any("daily cap" in e for e in out["errors"]))
        self.assertEqual(self.state()["lanes"]["x"]["phase"], "ask_failed")
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0)
        self.assertEqual(len(self.open_calls()), 3, "ask_failed stops trying")

    def test_missing_and_corrupt_state_adopt_an_open_ask_instead(self):
        self.x_down()
        self.set_answer("search", {"status": "ok", "issues": [
            {"number": 2877, "state": "open", "user": "tiny-terminal",
             "title": "Needs a person: top up the X API credits "
                      "(X silent since 2026-12-09)"}]})
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["lanes"]["x"]["issue"], 2877)
        self.assertEqual(self.open_calls(), [])
        # Corrupt state: renamed aside, started empty, ask adopted again.
        (self.state_dir / "state.json").write_text("{not json")
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["lanes"]["x"]["issue"], 2877)
        self.assertEqual(self.open_calls(), [])
        asides = list(self.state_dir.glob("state.json.bad-*"))
        self.assertEqual(len(asides), 1)
        self.assertTrue(any("could not be parsed" in e for e in out["errors"]))

    def test_a_failed_search_opens_nothing_blind(self):
        self.x_down()
        self.set_answer("search", {"status": "error", "error": "gh down"},
                        code=1)
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["lanes"]["x"]["status"], "down")
        self.assertIsNone(out["lanes"]["x"]["issue"])
        self.assertEqual(self.open_calls(), [])
        self.assertTrue(any("search" in e for e in out["errors"]))
        # Next run, search working again, the ask opens.
        self.set_answer("search", {"status": "ok", "issues": []})
        code, out, _ = self.run_tool()
        self.assertEqual(out["opened"], [2901])

    def test_a_second_run_while_the_lock_is_held_exits_3(self):
        self.state_dir.mkdir(parents=True)
        with open(self.state_dir / "lock", "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            code, out, err = self.run_tool()
        self.assertEqual(code, 3)
        self.assertEqual(self.calls(), [], "a locked-out run reads nothing")
        self.assertFalse((self.state_dir / "state.json").exists())

    def test_moltbook_hidden_writes_are_down_not_up(self):
        outcomes = up_outcomes()
        outcomes["moltbook"] = {
            "posts": [{"at": "2026-12-16", "status": "verification_failed"}],
            "comments": {"made": 2, "by_status": {"failed": 2}}}
        self.set_pulse(pulse(1, up_outcomes(), up_jobs()),
                       pulse(2, outcomes, up_jobs()))
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["lanes"]["moltbook"]["status"], "down")
        self.assertIn("hidden", out["lanes"]["moltbook"]["evidence"])

    def test_moltbook_follow_row_missing_fields_is_unknown(self):
        outcomes = up_outcomes()
        del outcomes["moltbook"]
        outcomes["nothing_recorded"] = ["moltbook"]
        jobs = up_jobs()
        jobs[1] = {"job": "moltbook-follow", "last": "ok", "last_at": NOW,
                   "failed": 0}
        self.set_pulse(pulse(1, up_outcomes(), up_jobs()),
                       pulse(2, outcomes, jobs))
        code, out, _ = self.run_tool()
        self.assertEqual(out["lanes"]["moltbook"]["status"], "unknown")
        self.assertIn("runs", out["lanes"]["moltbook"]["evidence"])
        self.assertEqual(self.open_calls(), [])

    def test_an_incomplete_issue_search_opens_nothing(self):
        self.x_down()
        for answer in ({"status": "ok", "issues": [], "omitted": 3},
                       {"status": "ok", "issues": [
                           {"number": 1000 + i, "title": f"other {i}"}
                           for i in range(100)]}):
            self.set_answer("search", answer)
            code, out, _ = self.run_tool()
            self.assertEqual(code, 0, out)
            self.assertEqual(self.open_calls(), [])
            self.assertTrue(any("incomplete" in e for e in out["errors"]))

    def test_a_non_timestamp_since_is_quarantined(self):
        self.x_down()
        self.state_dir.mkdir(parents=True)
        (self.state_dir / "state.json").write_text(json.dumps(
            {"lanes": {"receipts": {"phase": "down", "since": 17}}}))
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(list(self.state_dir.glob("state.json.bad-*"))), 1)
        self.assertEqual(out["opened"], [2901])

    def test_an_unknown_run_resets_the_recovery_streak(self):
        self.x_down()
        self.run_tool()
        self.set_pulse(pulse(1, up_outcomes(), up_jobs()),
                       pulse(2, up_outcomes(), up_jobs()))
        self.run_tool()  # clean run 1
        outcomes = up_outcomes()
        del outcomes["x"]
        outcomes["nothing_recorded"] = ["x"]  # silent, no refusal: unknown
        self.set_pulse(pulse(1, outcomes, up_jobs()),
                       pulse(2, up_outcomes(), up_jobs()))
        code, out, _ = self.run_tool()
        self.assertEqual(out["lanes"]["x"]["status"], "unknown")
        self.set_pulse(pulse(1, up_outcomes(), up_jobs()),
                       pulse(2, up_outcomes(), up_jobs()))
        code, out, _ = self.run_tool()
        self.assertEqual(out["lanes"]["x"]["status"], "down",
                         "one clear run after unknown is not recovery")
        code, out, _ = self.run_tool()
        self.assertEqual(out["lanes"]["x"]["status"], "up")

    def test_ask_failed_retries_after_a_day(self):
        self.x_down()
        self.set_answer("open", {"status": "refused",
                                 "error": "daily cap reached"}, code=1)
        for _ in range(3):
            self.run_tool()
        self.assertEqual(self.state()["lanes"]["x"]["phase"], "ask_failed")
        state = self.state()
        state["lanes"]["x"]["last_attempt_at"] = "2026-12-15T11:00:00Z"
        (self.state_dir / "state.json").write_text(json.dumps(state))
        self.set_answer("open", {"status": "ok", "result": {"number": 2903}})
        code, out, _ = self.run_tool()
        self.assertEqual(out["opened"], [2903])

    def test_an_older_episodes_ask_does_not_silence_a_fresh_outage(self):
        self.x_down()
        self.run_tool()
        self.set_pulse(pulse(1, up_outcomes(), up_jobs()),
                       pulse(2, up_outcomes(), up_jobs()))
        self.run_tool()
        self.run_tool()  # recovered at NOW
        self.x_down()
        self.set_answer("search", {"status": "ok", "issues": [
            {"number": 2877, "state": "open", "user": "tiny-terminal",
             "created_at": "2026-12-09T12:00:00Z",
             "title": "Needs a person: top up the X API credits "
                      "(X silent since 2026-12-09)"}]})
        self.set_answer("open", {"status": "ok", "result": {"number": 2904}})
        code, out, _ = self.run_tool()
        self.assertEqual(out["opened"], [2904])

    def test_a_flap_is_not_a_recovery_and_opens_no_second_ask(self):
        self.x_down()
        self.run_tool()
        self.assertEqual(len(self.open_calls()), 1)
        # One clean run: a probe cleared the pause.
        self.set_pulse(pulse(1, up_outcomes(), up_jobs()),
                       pulse(2, up_outcomes(), up_jobs()))
        code, out, _ = self.run_tool()
        self.assertEqual(out["lanes"]["x"]["status"], "down")
        self.assertEqual(out["lanes"]["x"]["issue"], 2901)
        # Down again an hour later: same outage, no second issue.
        self.x_down()
        code, out, _ = self.run_tool()
        self.assertEqual(out["lanes"]["x"]["status"], "down")
        self.assertEqual(out["lanes"]["x"]["issue"], 2901)
        self.assertEqual(len(self.open_calls()), 1)
        # Two clean runs in a row: recovered, and a fresh outage asks again.
        self.set_pulse(pulse(1, up_outcomes(), up_jobs()),
                       pulse(2, up_outcomes(), up_jobs()))
        self.run_tool()
        code, out, _ = self.run_tool()
        self.assertEqual(out["lanes"]["x"]["status"], "up")
        self.assertIsNone(out["lanes"]["x"]["issue"])
        self.assertEqual(self.state()["lanes"]["x"]["phase"], "recovered")
        self.assertIsNotNone(self.state()["lanes"]["x"]["recovered_at"])
        self.x_down()
        self.set_answer("open", {"status": "ok", "result": {"number": 2902}})
        code, out, _ = self.run_tool()
        self.assertEqual(out["opened"], [2902])

    def test_a_strangers_matching_title_is_not_my_ask(self):
        self.x_down()
        self.set_answer("search", {"status": "ok", "issues": [
            {"number": 2877, "state": "open", "user": "someone-else",
             "title": "Needs a person: top up the X API credits "
                      "(X silent since 2026-12-09)"}]})
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["opened"], [2901],
                         "only my own ask is adopted; a stranger's "
                         "matching title does not silence the lane")

    def test_a_rehearsed_open_is_not_charged_as_an_attempt(self):
        self.x_down()
        self.set_answer("open", {"status": "ok", "result": {
            "dry_run": True, "would_open_issue": "tiny-terminal/brain"}})
        for _ in range(3):
            code, out, _ = self.run_tool()
            self.assertEqual(code, 0, out)
            self.assertEqual(out["lanes"]["x"]["attempts"], 0)
            self.assertEqual(out["opened"], [])
        self.assertEqual(self.state()["lanes"]["x"]["phase"], "down",
                         "a rehearsal never reaches GitHub, so three of "
                         "them are not ask_failed")
        self.assertTrue(any("rehearsed" in e for e in out["errors"]))
        # Live issuance then opens at once, no 24-hour wait.
        self.set_answer("open", {"status": "ok", "result": {"number": 2901}})
        code, out, _ = self.run_tool()
        self.assertEqual(out["opened"], [2901])

    def test_issuance_off_is_not_charged_as_an_attempt(self):
        self.x_down()
        self.set_answer("open", {"status": "refused", "error":
                                 "open_issue is off (MIND_ISSUES_PER_DAY "
                                 "in secrets/teeny.env)"}, code=1)
        for _ in range(3):
            code, out, _ = self.run_tool()
            self.assertEqual(code, 0, out)
            self.assertEqual(out["lanes"]["x"]["attempts"], 0)
        self.assertEqual(self.state()["lanes"]["x"]["phase"], "down")
        self.set_answer("open", {"status": "ok", "result": {"number": 2901}})
        code, out, _ = self.run_tool()
        self.assertEqual(out["opened"], [2901],
                         "enabling issuance takes effect on the next run")

    def test_an_unacknowledged_create_waits_out_the_issue_list_cache(self):
        self.x_down()
        # The create answers ok with no number I can read: it may have
        # landed, and the issue list can be cached from before it.
        self.set_answer("open", {"status": "ok", "result": {}})
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.open_calls()), 1)
        self.assertIsNotNone(self.state()["lanes"]["x"]["pending_since"])
        # A manual rerun inside the cache window must not file a second
        # ask off a list that may predate the first.
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.open_calls()), 1)
        self.assertTrue(any("cached for ten minutes" in e
                            for e in out["errors"]))
        # Once the marker is older than the cache, the search reconciles:
        # the landed ask is adopted, still no second create.
        state = self.state()
        state["lanes"]["x"]["pending_since"] = "2026-12-16T11:49:00Z"
        (self.state_dir / "state.json").write_text(json.dumps(state))
        self.set_answer("search", {"status": "ok", "issues": [
            {"number": 2905, "state": "open", "user": "tiny-terminal",
             "created_at": NOW,
             "title": "Needs a person: top up the X API credits "
                      "(X silent since 2026-12-16)"}]})
        code, out, _ = self.run_tool()
        self.assertEqual(out["lanes"]["x"]["issue"], 2905)
        self.assertEqual(len(self.open_calls()), 1)
        self.assertIsNone(self.state()["lanes"]["x"]["pending_since"])

    def test_an_error_answer_keeps_the_pending_marker(self):
        self.x_down()
        # status="error" is ambiguous: the issue may have been created
        # and only the POST response lost, so it must not clear the
        # pending marker the way a definitive refusal does.
        self.set_answer("open", {"status": "error",
                                 "error": "broker lost the response"},
                        code=1)
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.open_calls()), 1)
        self.assertEqual(out["lanes"]["x"]["attempts"], 1)
        self.assertIsNotNone(self.state()["lanes"]["x"]["pending_since"],
                             "an error answer may hide a landed create")
        self.assertTrue(any("may or may not" in e for e in out["errors"]))
        # Inside the cache window no second create is filed off a list
        # that may predate the first.
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.open_calls()), 1)
        self.assertEqual(out["lanes"]["x"]["attempts"], 1)
        # After the window the search reconciles: the landed ask is
        # adopted and the marker clears, still no second create.
        state = self.state()
        state["lanes"]["x"]["pending_since"] = "2026-12-16T11:49:00Z"
        (self.state_dir / "state.json").write_text(json.dumps(state))
        self.set_answer("search", {"status": "ok", "issues": [
            {"number": 2906, "state": "open", "user": "tiny-terminal",
             "created_at": NOW,
             "title": "Needs a person: top up the X API credits "
                      "(X silent since 2026-12-16)"}]})
        code, out, _ = self.run_tool()
        self.assertEqual(out["lanes"]["x"]["issue"], 2906)
        self.assertEqual(len(self.open_calls()), 1)
        self.assertIsNone(self.state()["lanes"]["x"]["pending_since"])

    def test_three_ambiguous_failures_enter_the_cooldown(self):
        self.x_down()
        # Every create times out: ambiguous, marker kept each time.
        self.set_answer("open", {"status": "ok",
                                 "result": {"number": 2901}}, sleep=2)
        for attempt in (1, 2, 3):
            code, out, _ = self.run_tool(OUTAGE_ASKS_TIMEOUT="0.2")
            self.assertEqual(code, 0, out)
            self.assertEqual(out["lanes"]["x"]["attempts"], attempt)
            self.assertIsNotNone(
                self.state()["lanes"]["x"]["pending_since"])
            # Age the marker past the cache window, as the next hourly
            # run would find it, so the search may reconcile (it finds
            # nothing) and a fresh create is allowed.
            state = self.state()
            state["lanes"]["x"]["pending_since"] = "2026-12-16T11:49:00Z"
            (self.state_dir / "state.json").write_text(json.dumps(state))
        self.assertEqual(self.state()["lanes"]["x"]["phase"], "ask_failed",
                         "ambiguous failures count toward MAX_ATTEMPTS")
        # The cooldown prevents a fourth create, and the marker is kept
        # for reconciliation once it lifts.
        code, out, _ = self.run_tool(OUTAGE_ASKS_TIMEOUT="0.2")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.open_calls()), 3)
        self.assertIsNotNone(self.state()["lanes"]["x"]["pending_since"])

    def test_the_attempt_is_charged_before_the_create_is_dispatched(self):
        self.x_down()
        # The create hangs: while it is still in flight, the state on
        # disk must already carry the charge, so a box stopped here
        # cannot spend the slot for free.
        self.set_answer("open", {"status": "ok",
                                 "result": {"number": 2901}}, sleep=30)
        proc = subprocess.Popen(
            [sys.executable, "-I", str(TOOL)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env=self.env(), cwd=self.dir, start_new_session=True)
        try:
            deadline = time.time() + 20
            while not self.open_calls() and time.time() < deadline:
                time.sleep(0.05)
            self.assertEqual(len(self.open_calls()), 1,
                             "the create was dispatched")
            lane = self.state()["lanes"]["x"]
            self.assertEqual(lane["attempts"], 1,
                             "the attempt is charged before the answer")
            self.assertEqual(lane["last_attempt_at"], NOW)
            self.assertIsNotNone(lane["pending_since"])
        finally:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate(timeout=10)

    def test_a_spent_count_with_no_landed_ask_cools_down(self):
        # Three dispatches were charged but no answer was recorded and
        # no ask landed (the search finds nothing, the marker is past
        # the cache window): no fourth create, straight to cooldown.
        self.x_down()
        self.state_dir.mkdir(parents=True)
        lane = {"phase": "down", "since": SINCE_1D, "issue": None,
                "attempts": 3, "clean_runs": 0, "recovered_at": None,
                "last_attempt_at": NOW,
                "pending_since": "2026-12-16T11:49:00Z"}
        fresh = {"phase": "up", "since": None, "issue": None,
                 "attempts": 0, "clean_runs": 0, "recovered_at": None,
                 "last_attempt_at": None, "pending_since": None}
        (self.state_dir / "state.json").write_text(json.dumps(
            {"lanes": {"x": lane, "receipts": dict(fresh),
                       "moltbook": dict(fresh)}}))
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.open_calls(), [],
                         "a spent retry bound dispatches nothing")
        self.assertEqual(self.state()["lanes"]["x"]["phase"],
                         "ask_failed")
        self.assertEqual(out["lanes"]["x"]["attempts"], 3)
        # Once the 24 hours from the last charged dispatch are served,
        # trying again is allowed.
        state = self.state()
        state["lanes"]["x"].update(
            phase="down", last_attempt_at="2026-12-15T11:00:00Z")
        (self.state_dir / "state.json").write_text(json.dumps(state))
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["opened"], [2901])

    def test_an_unreadable_state_is_quarantined_not_overwritten(self):
        self.x_down()
        # state.json as a directory: opening it as a file fails with an
        # OSError that is not FileNotFoundError (a permission bit would
        # not stop a root test runner, so this is the portable shape).
        inner = self.state_dir / "state.json" / "inner"
        inner.parent.mkdir(parents=True)
        inner.write_text("history")
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)
        asides = list(self.state_dir.glob("state.json.bad-*"))
        self.assertEqual(len(asides), 1)
        self.assertEqual((asides[0] / "inner").read_text(), "history",
                         "the unreadable original is preserved aside")
        self.assertTrue(any("could not be read" in e for e in out["errors"]))
        self.assertEqual(out["opened"], [2901])

    def test_state_that_cannot_be_preserved_stops_the_run(self):
        self.x_down()
        # state.json is a directory (unreadable as a file) and the
        # quarantine target already exists non-empty, so it cannot be
        # renamed aside: the run must stop, not overwrite it.
        inner = self.state_dir / "state.json" / "inner"
        inner.parent.mkdir(parents=True)
        inner.write_text("history")
        aside_inner = (self.state_dir / "state.json.bad-20261216T120000Z"
                       / "inner")
        aside_inner.parent.mkdir(parents=True)
        aside_inner.write_text("older")
        code, out, err = self.run_tool()
        self.assertEqual(code, 2, err)
        self.assertEqual(self.open_calls(), [])
        self.assertEqual(inner.read_text(), "history")

    def test_a_down_run_after_ask_failed_resets_the_streak(self):
        self.x_down()
        self.set_answer("open", {"status": "refused",
                                 "error": "daily cap reached"}, code=1)
        for _ in range(3):
            self.run_tool()
        self.assertEqual(self.state()["lanes"]["x"]["phase"], "ask_failed")
        # One clear run, then down again, then clear: the clears are not
        # consecutive, so the lane is not recovered.
        self.set_pulse(pulse(1, up_outcomes(), up_jobs()),
                       pulse(2, up_outcomes(), up_jobs()))
        code, out, _ = self.run_tool()
        self.assertEqual(out["lanes"]["x"]["status"], "down")
        self.x_down()
        code, out, _ = self.run_tool()
        self.assertEqual(out["lanes"]["x"]["status"], "down")
        self.assertEqual(self.state()["lanes"]["x"]["clean_runs"], 0)
        self.set_pulse(pulse(1, up_outcomes(), up_jobs()),
                       pulse(2, up_outcomes(), up_jobs()))
        code, out, _ = self.run_tool()
        self.assertEqual(out["lanes"]["x"]["status"], "down",
                         "one clear run after a down is not recovery")
        code, out, _ = self.run_tool()
        self.assertEqual(out["lanes"]["x"]["status"], "up")


if __name__ == "__main__":
    unittest.main()
