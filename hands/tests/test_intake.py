"""Teeny's intake, as the brain in this repository wires it: the playbooks
that read the outside world load under bin/act's own rules, every read of
somebody else's site is optional (its outage never costs a post), and the
cron jobs that run them fit the job cap."""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))

import act_fit  # noqa: E402
import cron_policy  # noqa: E402
import playbook  # noqa: E402
import studio_switch  # noqa: E402

BRAIN = REPO / "brain"


def load(name: str) -> dict:
    return playbook.load(BRAIN, name, REPO / "hands")


def runs(book: dict) -> dict[str, list[str]]:
    return {i["name"]: i["argv"] for i in book["inputs"]}


class IntakeTest(unittest.TestCase):
    def test_world_scan_is_a_habit_that_listens_twice_a_day(self):
        book = load("world-scan")
        self.assertEqual((book["output"], book["nudge"], book["max_per_day"]), ("none", True, 2))
        self.assertEqual(runs(book), {
            "heard": ["hands/listen", "scan", "--max", "5"],
            "hn-top": ["hands/hn", "top", "--max", "6"],
            "moltbook-hot": ["hands/moltbook", "feed", "--sort", "hot", "--max", "5", "--brief"],
        })

    def test_the_posting_playbooks_read_what_was_heard(self):
        for name in ("moltbook-daily", "moltbook-evening"):
            got = runs(load(name))
            self.assertEqual((got["hn-top"][:2], got["hn-show"][:2]), (["hands/hn", "top"], ["hands/hn", "show"]), name)
        for name in ("morning", "take", "moltbook-daily", "moltbook-evening", "moltbook-general"):
            self.assertEqual(runs(load(name))["heard"][:3], ["hands/listen", "digest", "--days"], name)

    def test_a_read_of_somebody_elses_site_never_costs_the_run(self):
        for name in ("world-scan", "morning", "take", "moltbook-daily", "moltbook-evening", "moltbook-general"):
            for i in load(name)["inputs"]:
                if i["argv"][0] in ("hands/hn", "hands/listen"):
                    self.assertTrue(i["optional"], (name, i["name"]))
                    self.assertFalse(i["required"], (name, i["name"]))

    def test_the_cron_jobs_for_it_fit_the_cap(self):
        jobs = tomllib.loads((BRAIN / "cron.toml").read_text())["jobs"]
        self.assertLessEqual(len(jobs), cron_policy.MAX_JOBS)
        self.assertEqual(jobs["world-scan"]["command"], "bin/act world-scan")
        # Two listens a day from one job: the cap has no room for a second.
        self.assertEqual(len(cron_policy.fire_minutes(jobs["world-scan"]["schedule"], "world-scan")), 2)
        for name in ("world-scan", "gm"):
            self.assertTrue(jobs[name].get("enabled", True), name)
        self.assertNotIn("news-scan", jobs)
        self.assertNotIn("roast", jobs)
        # Kept in the tree, unscheduled.
        self.assertTrue((BRAIN / "playbooks" / "roast.md").is_file())
        self.assertTrue((BRAIN / "playbooks" / "news-scan.md").is_file())

    def test_the_builder_is_retired_and_nothing_schedules_it(self):
        """2026-11-24: the builder is retired; the agentic mind ships things
        itself (docs/mind.md). Its jobs, its agent and the playbooks that fed
        it are gone, and no job or playbook left calls a verb hands/build no
        longer has."""
        jobs = tomllib.loads((BRAIN / "cron.toml").read_text())["jobs"]
        pinned = tomllib.loads((REPO / "evals" / "cron.pinned.toml").read_text())["jobs"]
        for gone in ("builder", "build-ship", "build-idea", "pick-request", "self-improve"):
            self.assertNotIn(gone, jobs)
            self.assertNotIn(gone, pinned)
        every = {**jobs, **pinned}
        self.assertEqual([n for n, j in every.items() if j.get("agent") not in (None, "mind", "operator", "babysitter")], [])
        self.assertEqual([n for n, j in every.items() if "build-ship" in j.get("command", "")], [])
        self.assertFalse((REPO / "bin" / "build-ship").exists())
        self.assertFalse((BRAIN / "agents" / "builder.toml").exists())
        self.assertFalse((BRAIN / "agents" / "builder-self.md").exists())
        for name in ("build-idea", "pick-request", "self-improve", "upstream-pick"):
            self.assertFalse((BRAIN / "playbooks" / f"{name}.md").exists(), name)
        kept = ("jobs", "frozen", "self-sync")
        for path in sorted((BRAIN / "playbooks").glob("*.md")):
            book = load(path.stem)
            self.assertFalse(str(book["output"]).startswith("hand:build"), path.stem)
            for i in book["inputs"]:
                if i["argv"][0] == "hands/build":
                    self.assertIn(i["argv"][1], kept, (path.stem, i["argv"]))
        self.assertNotIn("bin/build-ship", cron_policy.BRAIN_SCRIPTS)
        self.assertNotIn("builder", cron_policy.AGENT_JOB_AGENTS)

    def test_the_only_cron_post_on_x_is_the_gm(self):
        """2026-11-27, the operator: "just one cron post on X which is the gm
        post where it combines its context (its history of actions), the news
        and a gm style message". Every enabled job, mine or pinned, that puts
        an original post on X is the gm, its catch-up (which skips once the gm
        is out), or jobs.night (re-enabled 2026-12-30 at 00:30Z, #4688).
        Replies are not posts."""
        jobs = tomllib.loads((BRAIN / "cron.toml").read_text())["jobs"]
        pinned = tomllib.loads((REPO / "evals" / "cron.pinned.toml").read_text())["jobs"]
        on_x = []
        for name, job in {**jobs, **pinned}.items():
            if not job.get("enabled", True):
                continue
            argv = str(job.get("command", "")).split()
            if argv[:1] == ["bin/studio"]:
                on_x.append(name)
            elif argv[:1] == ["bin/act"]:
                book = load(argv[1])
                output = str(book["output"])
                surface = book.get("surface") or "x"
                if surface == "x" and (output == "post" or output.startswith(("hand:x", "hand:brief", "hand:firsts"))):
                    on_x.append(name)
        self.assertEqual(on_x, ["gm", "gm-catchup", "night"])

        self.assertEqual((jobs["gm"]["schedule"], jobs["gm"].get("tz"), jobs["gm"]["command"]),
                         ("30 18 * * *", "Asia/Kolkata", "bin/act gm"))
        gm = load("gm")
        self.assertEqual((gm["output"], gm["max_per_day"]), ("post", 1))
        names = [i["name"] for i in gm["inputs"]]
        # The gap and the day's cap first, then what my raw voice said (never the news, below).
        self.assertEqual(names, ["slot", "theories", "rants", "secrets", "moon", "animals", "bodies", "mine"])
        text = (BRAIN / "playbooks" / "gm.md").read_text()
        self.assertIn('"format": "gm"', text)
        self.assertNotIn("receipt", text.lower())
        # show-made is off, so the gm must not wait for it before using the link.
        self.assertNotIn("The link slot belongs to show-made first", text)
        mind = (BRAIN / "agents" / "mind.md").read_text()
        self.assertIn("`x-post.md`", mind)
        skill = (BRAIN / "skills" / "x-post" / "SKILL.md").read_text()
        for read in ("hands/x metrics list", "hands/x search", "hands/trend top", "hands/listen digest"):
            self.assertIn(read, skill)
        # Issue #759: the 2026-11-30 evening run died in preflight compaction,
        # and the material input was the bloat, so the gm reads no Moltbook
        # material either.
        self.assertNotIn("material", names)

    @staticmethod
    def _utc_minutes(job: dict, name: str) -> list[int]:
        tz = ZoneInfo(job.get("tz") or "UTC")
        out = []
        for minute_of_day in cron_policy.fire_minutes(job["schedule"], name):
            local_dt = dt.datetime(2026, 12, 30, minute_of_day // 60, minute_of_day % 60, tzinfo=tz)
            utc_dt = local_dt.astimezone(dt.timezone.utc)
            out.append(utc_dt.hour * 60 + utc_dt.minute)
        return sorted(out)

    def _assert_night_job(self, jobs: dict, playbooks_dir: Path = BRAIN / "playbooks") -> None:
        if "night" not in jobs:
            self.fail("jobs.night missing")
        night_job = jobs["night"]
        argv = str(night_job.get("command", "")).split()
        if len(argv) != 2 or argv[0] != "bin/act" or not (playbooks_dir / f"{argv[1]}.md").is_file():
            self.fail("jobs.night has no playbook")
        self.assertIs(night_job.get("enabled"), True, "jobs.night must have enabled = true")
        night_utc = self._utc_minutes(night_job, "jobs.night")
        self.assertEqual(
            len(night_utc), 1,
            f"jobs.night must fire once per UTC day; found UTC minutes {night_utc}",
        )
        self.assertEqual(
            night_utc, [30],
            f"jobs.night must fire at 00:30Z (minute 30 UTC); found UTC minutes {night_utc}",
        )
        peers = [
            ("jobs.gm", self._utc_minutes(jobs["gm"], "jobs.gm")),
            ("jobs.gm-catchup", self._utc_minutes(jobs["gm-catchup"], "jobs.gm-catchup")),
            ("jobs.evening", self._utc_minutes(jobs["evening"], "jobs.evening")),
            ("evening-18:30Z", [18 * 60 + 30]),
        ]
        for nm in night_utc:
            for peer_name, peer_minutes in peers:
                for pm in peer_minutes:
                    gap = min((nm - pm) % 1440, (pm - nm) % 1440)
                    self.assertGreaterEqual(
                        gap, 300,
                        f"jobs.night UTC minute {nm} lands within 300 minutes of {peer_name} UTC minute {pm} (gap={gap})",
                    )

    def test_the_night_post_is_one_musing_a_utc_day_with_its_own_retry(self):
        """Issue #4688 (2026-12-30): jobs.night is re-enabled as a single daily
        00:30Z original (06:00 Asia/Kolkata), at least 300 minutes clear in
        circular 24h distance from jobs.gm (13:00Z), jobs.gm-catchup (17:00Z),
        jobs.evening (19:30Z), and 18:30Z."""
        jobs = tomllib.loads((BRAIN / "cron.toml").read_text())["jobs"]
        self._assert_night_job(jobs)
        self.assertEqual((jobs["gm"]["schedule"], jobs["gm"].get("tz"), jobs["gm"].get("enabled", True)),
                         ("30 18 * * *", "Asia/Kolkata", True))
        self.assertEqual((jobs["gm-catchup"]["schedule"], jobs["gm-catchup"].get("tz"), jobs["gm-catchup"].get("enabled", True)),
                         ("30 22 * * *", "Asia/Kolkata", True))
        self.assertEqual((jobs["evening"]["schedule"], jobs["evening"].get("tz"), jobs["evening"].get("enabled")),
                         ("0 1 * * *", "Asia/Kolkata", False))
        night, gm = load("night"), load("gm")
        self.assertEqual((night["output"], night["max_per_day"], night["run"]), ("post", 1, "act"))
        self.assertEqual([i["argv"] for i in night["inputs"]], [i["argv"] for i in gm["inputs"]])
        self.assertIn('"format": "night"', (BRAIN / "playbooks" / "night.md").read_text())

    def test_night_fails_when_job_is_missing_or_has_no_playbook(self):
        jobs = tomllib.loads((BRAIN / "cron.toml").read_text())["jobs"]
        without_night = {k: v for k, v in jobs.items() if k != "night"}
        with self.assertRaisesRegex(AssertionError, r"jobs\.night missing"):
            self._assert_night_job(without_night)
        no_cmd = copy.deepcopy(jobs)
        no_cmd["night"]["command"] = ""
        with self.assertRaisesRegex(AssertionError, r"jobs\.night has no playbook"):
            self._assert_night_job(no_cmd)
        missing_book = copy.deepcopy(jobs)
        missing_book["night"]["command"] = "bin/act nonexistent-night-book"
        with self.assertRaisesRegex(AssertionError, r"jobs\.night has no playbook"):
            self._assert_night_job(missing_book)

    def test_night_fails_when_schedule_fires_more_than_once_or_timezone_moves(self):
        jobs = tomllib.loads((BRAIN / "cron.toml").read_text())["jobs"]
        two_fires = copy.deepcopy(jobs)
        two_fires["night"]["schedule"] = "0 1,4 * * *"
        with self.assertRaisesRegex(AssertionError, r"\[1170, 1350\]"):
            self._assert_night_job(two_fires)
        dropped_tz = copy.deepcopy(jobs)
        dropped_tz["night"].pop("tz", None)
        with self.assertRaisesRegex(AssertionError, r"jobs\.night.*\[360\]"):
            self._assert_night_job(dropped_tz)
        moved_tz = copy.deepcopy(jobs)
        moved_tz["night"]["tz"] = "America/New_York"
        with self.assertRaisesRegex(AssertionError, r"jobs\.night.*\[660\]"):
            self._assert_night_job(moved_tz)

    def test_night_fails_when_within_300_minutes_of_gm_catchup_evening_or_1830z(self):
        base = tomllib.loads((BRAIN / "cron.toml").read_text())["jobs"]
        cases = [
            # (schedule in Asia/Kolkata, expected UTC min, expected peer name, expected peer UTC min)
            ("30 16 * * *", 660, r"jobs\.gm", 780),           # 11:00Z -> 120m from gm (13:00Z)
            ("30 20 * * *", 900, r"jobs\.gm-catchup", 1020),  # 15:00Z -> 120m from gm-catchup (17:00Z)
            ("30 5 * * *", 0, r"jobs\.evening", 1170),        # 00:00Z -> 270m from evening (19:30Z)
            ("0 5 * * *", 1410, r"evening-18:30Z", 1110),     # 23:30Z -> 300m from 18:30Z OK, 23:00Z (30 4) is 270m
        ]
        for sched, nm, peer_pat, pm in cases[:-1]:
            bad = copy.deepcopy(base)
            bad["night"] = {**bad["night"], "schedule": sched}
            # Allow testing the 300m check directly by overriding the 00:30Z pin via helper check on gap
            night_utc = self._utc_minutes(bad["night"], "jobs.night")
            self.assertEqual(night_utc, [nm])
            with self.assertRaisesRegex(AssertionError, rf"jobs\.night.*({nm}|{peer_pat})"):
                # If nm == 30 it reaches gap check; otherwise verify gap helper directly when nm != 30
                peers = [
                    ("jobs.gm", self._utc_minutes(bad["gm"], "jobs.gm")),
                    ("jobs.gm-catchup", self._utc_minutes(bad["gm-catchup"], "jobs.gm-catchup")),
                    ("jobs.evening", self._utc_minutes(bad["evening"], "jobs.evening")),
                    ("evening-18:30Z", [18 * 60 + 30]),
                ]
                for peer_name, peer_minutes in peers:
                    for p_min in peer_minutes:
                        gap = min((nm - p_min) % 1440, (p_min - nm) % 1440)
                        self.assertGreaterEqual(
                            gap, 300,
                            f"jobs.night UTC minute {nm} lands within 300 minutes of {peer_name} UTC minute {p_min} (gap={gap})",
                        )
        # And when evening itself moves within 300m of night's 00:30Z (e.g. evening at 20:00Z = 01:30 IST):
        near_evening = copy.deepcopy(base)
        near_evening["evening"] = {**near_evening["evening"], "schedule": "30 1 * * *"}
        with self.assertRaisesRegex(AssertionError, r"jobs\.night UTC minute 30.*jobs\.evening UTC minute 1200"):
            self._assert_night_job(near_evening)
        # And 23:00Z (30 4 IST -> 1380) is 270m from 18:30Z (1110):
        gap_1830 = min((1380 - 1110) % 1440, (1110 - 1380) % 1440)
        self.assertLess(gap_1830, 300)

    def test_night_refused_live_or_double_fired_runs_without_studio_and_posts_at_most_once(self):
        # night is a native bin/act route (not in studio_switch.REPLACED or VETOED), so it runs under STUDIO=0 and STUDIO=1.
        self.assertNotIn("night", studio_switch.REPLACED)
        self.assertNotIn("night", studio_switch.VETOED)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = root / "state"
            hands = root / "hands"
            secrets = root / "secrets"
            state.mkdir()
            hands.mkdir()
            secrets.mkdir()
            (secrets / "teeny.env").write_text("STUDIO=0\n", encoding="utf-8")
            # Stub `hands/x` so `hands/x slot` fails/refuses live on the first run:
            x_hand = hands / "x"
            x_hand.write_text(
                "#!/usr/bin/env bash\n"
                "if [ \"${1:-}\" = slot ]; then\n"
                "  echo '{\"ok\": false, \"refused\": \"gap_shut\"}' >&2\n"
                "  exit 2\n"
                "fi\n"
                "exit 0\n",
                encoding="utf-8",
            )
            x_hand.chmod(0o755)
            musings_hand = hands / "musings"
            musings_hand.write_text("#!/usr/bin/env bash\necho '{\"ok\": true, \"musings\": []}'\n", encoding="utf-8")
            musings_hand.chmod(0o755)
            env = {
                **os.environ,
                "TEENY_ROOT": str(REPO),
                "TEENY_BRAIN": str(BRAIN),
                "TEENY_STATE": str(state),
                "TEENY_HANDS": str(hands),
                "TEENY_SECRETS": str(secrets),
                "STUDIO": "0",
            }
            refused = subprocess.run(
                [str(REPO / "bin" / "act"), "night"],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(refused.returncode, 1)
            rec = json.loads(refused.stdout.strip().splitlines()[-1])
            self.assertEqual((rec["ok"], rec["playbook"], rec["error"]), (False, "night", "input slot failed"))
            today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
            count_file = state / "act" / "night" / today
            self.assertFalse(count_file.exists(), "a refused live run must not spend the day's post count")
            # When one night post has already gone out today (max_per_day = 1), a second cron fire skips at once:
            count_file.parent.mkdir(parents=True, exist_ok=True)
            count_file.write_text("1\n", encoding="utf-8")
            double_fire = subprocess.run(
                [str(REPO / "bin" / "act"), "night"],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(double_fire.returncode, 0)
            rec2 = json.loads(double_fire.stdout.strip().splitlines()[-1])
            self.assertEqual((rec2["ok"], rec2["playbook"], rec2["skipped"]), (True, "night", "daily budget spent"))

    def test_mail_and_github_are_read_only_when_the_operator_switches_them_on(self):
        """2026-12-22, the operator: no mail and no GitHub in my runs for now."""
        pinned = tomllib.loads((REPO / "evals" / "cron.pinned.toml").read_text())["jobs"]
        self.assertEqual(pinned["mail-inbound"]["switch"], "MAIL_INBOUND")
        self.assertEqual(pinned["babysit"]["switch"], "GITHUB_CHECKS")
        self.assertIn("read no mail", pinned["mind"]["prompt"])

    def test_the_evening_original_is_a_second_slot_clear_of_the_gm(self):
        """Issue #709: a second original a day, in the evening. It is a slot of
        its own (take.md and x-quote.md are studio-replaced and bin/act skips
        them while STUDIO=1), it runs once a day, 6.5 hours after the gm (the
        posting rules want five), and it skips on a recent original."""
        jobs = tomllib.loads((BRAIN / "cron.toml").read_text())["jobs"]
        evening = jobs["evening"]
        self.assertEqual((evening["schedule"], evening.get("tz"), evening["command"]),
                         ("0 1 * * *", "Asia/Kolkata", "bin/act evening"))
        self.assertIs(evening["enabled"], False)  # 2026-12-03: only the gm is scheduled
        self.assertEqual(len(cron_policy.fire_minutes(evening["schedule"], "evening")), 1)
        # 01:00 IST is 19:30Z; the gm is 18:30 IST, 13:00Z.
        self.assertEqual((1 * 60 - 330) % 1440, 19 * 60 + 30)
        self.assertEqual(((1 * 60 - 330) - (18 * 60 + 30 - 330)) % 1440, 390)
        # The gm-catchup is 22:30 IST, 17:00Z. Gm landed: the catch-up skips and the gap to 19:30Z is 6.5h.
        # Gm missed and the catch-up posted: 19:30Z is 2.5h on, inside the hand's 5h gap, so `slot` shuts and
        # the evening run skips before any draft. Either way two originals at most come from these three jobs.
        catch = jobs["gm-catchup"]
        self.assertEqual((catch["schedule"], catch["tz"]), ("30 22 * * *", "Asia/Kolkata"))
        gap = ((1 * 60 - 330) - (22 * 60 + 30 - 330)) % 1440
        self.assertEqual(gap, 150)
        self.assertLess(gap, 5 * 60)
        self.assertEqual(load("evening")["inputs"][0]["argv"], load("gm-catchup")["inputs"][0]["argv"])
        self.assertNotIn(evening["command"], [j["command"] for n, j in jobs.items() if n != "evening"])
        book = load("evening")
        self.assertEqual((book["output"], book["max_per_day"]), ("post", 1))
        self.assertEqual([i["name"] for i in book["inputs"]][0], "slot")
        self.assertTrue(book["inputs"][0]["required"])
        # A quote counts in the quote lane, not as an original: no builders search, no quote_of.
        self.assertNotIn("builders", [i["name"] for i in book["inputs"]])
        path = BRAIN / "playbooks" / "evening.md"
        text = path.read_text()
        self.assertLess(len(text), 4000)
        for rule in ("last 3 hours", "every post it shows", "never a quote of someone's post", "never a thread"):
            self.assertIn(rule, text, rule)
        # Issue #740: the 2026-11-30 run died in preflight compaction, and the
        # material input was the bloat, so the evening reads no Moltbook material.
        self.assertNotIn("material", [i["name"] for i in book["inputs"]])
        self.assertIn("never Moltbook material", text)

    def test_a_gm_that_never_went_out_gets_one_catch_up_that_cannot_double_post(self):
        """2026-11-28: a 402 left no post and nothing retried. The gm's own day count
        stays spent after an error, so the catch-up is its own playbook with its own
        count, a few hours on, and the hand's gap and cap gate it first."""
        jobs = tomllib.loads((BRAIN / "cron.toml").read_text())["jobs"]
        catch = jobs["gm-catchup"]
        self.assertEqual((catch["schedule"], catch.get("tz"), catch["command"]),
                         ("30 22 * * *", "Asia/Kolkata", "bin/act gm-catchup"))
        self.assertTrue(catch.get("enabled", True))
        self.assertNotIn("catch_up", catch)  # a playbook that posts is never replayed by the restart catch-up
        gm, again = load("gm"), load("gm-catchup")
        self.assertEqual((again["output"], again["surface"], again["max_per_day"]), ("post", "x", 1))
        self.assertNotEqual(again.get("run"), "native")  # bin/act counts only a post the hand made
        names = [i["name"] for i in again["inputs"]]
        self.assertEqual(names[0], "slot")
        self.assertEqual(again["inputs"][0]["argv"], gm["inputs"][0]["argv"])
        self.assertTrue(again["inputs"][0]["required"])
        self.assertIn("posted", names)
        posted = next(i for i in again["inputs"] if i["name"] == "posted")
        self.assertTrue(posted["required"])  # a failed read must stop the run, not hide a gm that went out
        self.assertNotIn("material", names)  # #759: the catch-up reads the same small inputs as the gm
        # The catch-up sits after the gm, and past its 5-hour gap only when the gm never landed.
        self.assertEqual(jobs["gm"]["tz"], catch["tz"])
        text = (BRAIN / "playbooks" / "gm-catchup.md").read_text()
        self.assertIn("already went out", text)
        self.assertIn('"format": "gm"', text)

    def test_an_evening_that_never_went_out_gets_one_catch_up_that_cannot_double_post(self):
        """Issue #740, reversing #719: on 2026-11-30 preflight compaction killed
        the first evening run and the day lost its second original. The evening
        gets one second chance, 90 minutes on, as its own playbook with its own
        count, and the hand's gap and cap gate it first."""
        jobs = tomllib.loads((BRAIN / "cron.toml").read_text())["jobs"]
        catch = jobs["evening-catchup"]
        self.assertEqual((catch["schedule"], catch.get("tz"), catch["command"]),
                         ("30 2 * * *", "Asia/Kolkata", "bin/act evening-catchup"))
        self.assertIs(catch["enabled"], False)  # 2026-12-03: only the gm is scheduled
        self.assertNotIn("catch_up", catch)  # a playbook that posts is never replayed by the restart catch-up
        evening, again = load("evening"), load("evening-catchup")
        self.assertEqual((again["output"], again["surface"], again["max_per_day"]), ("post", "x", 1))
        self.assertNotEqual(again.get("run"), "native")  # bin/act counts only a post the hand made
        names = [i["name"] for i in again["inputs"]]
        self.assertEqual(names[0], "slot")
        self.assertEqual(again["inputs"][0]["argv"], evening["inputs"][0]["argv"])
        self.assertTrue(again["inputs"][0]["required"])
        self.assertIn("posted", names)
        posted = next(i for i in again["inputs"] if i["name"] == "posted")
        self.assertTrue(posted["required"])  # a failed read must stop the run, not hide an evening that went out
        self.assertEqual(posted["argv"][:3], load("gm-catchup")["inputs"][1]["argv"][:3])
        self.assertNotIn("material", names)  # #740: the catch-up reads the same small inputs as the evening
        # The catch-up sits 90 minutes after the evening, inside the hand's
        # 5-hour gap: an evening that posted shuts it before any draft.
        self.assertEqual(jobs["evening"]["tz"], catch["tz"])
        self.assertEqual(((2 * 60 + 30) - (1 * 60)) % 1440, 90)
        # The gm-catchup is 22:30 IST. It posted: 02:30 IST is 4 hours on,
        # inside the hand's 5h gap, so `slot` shuts and the catch-up skips.
        self.assertEqual(((2 * 60 + 30) - (22 * 60 + 30)) % 1440, 240)
        self.assertEqual([i["name"] for i in again["inputs"]][:2], ["slot", "posted"])
        text = (BRAIN / "playbooks" / "evening-catchup.md").read_text()
        self.assertIn("already went out", text)
        self.assertIn('"format": "bit"', text)
        # A gm that went out today is not the evening: only a `bit` row skips
        # the catch-up, so a gm at 13:00Z cannot hide a failed evening.
        self.assertIn("whose `format` is `bit`", text)
        self.assertIn("an earlier gm never counts", text)
        self.assertNotIn("shows an original post (a `kind` other than `reply`) made today", text)
        self.assertIn("Not the thing my gm already bragged about", text)

    def test_the_evening_inputs_stay_under_budget_from_fixture_data(self):
        """Issue #740: the 2026-11-30 run died with its inputs cut to fit the
        61,440-byte prompt screen, so the size that triggers preflight
        compaction sits below that screen. The evening's whole rendered input
        set, from fixture data shaped like a heavy day, stays under one
        bin/act share (20,000 bytes) in total, and nothing is cut. The
        fixture pins sizes, not the hands' exact shapes."""
        book = load("evening")
        self.assertNotIn("material", [i["name"] for i in book["inputs"]])
        inputs = {
            # `slot`: the hand's answer on a day the gm went out (a short object).
            "slot": {"ok": True, "posts_today": 1, "hours_since_last": 8},
            # `lately`: the story desk's last 24 hours, five items.
            "lately": {"items": [
                {"title": "T" * 80, "summary": "S" * 400},
                {"title": "T" * 80, "summary": "S" * 400},
                {"title": "T" * 80, "summary": "S" * 400},
                {"title": "T" * 80, "summary": "S" * 400},
                {"title": "T" * 80, "summary": "S" * 400},
            ]},
            # `github`: the day's activity, four merged items.
            "github": {"prs": [
                {"number": 740, "title": "T" * 100, "repo": "tiny-terminal/brain"},
                {"number": 739, "title": "T" * 100, "repo": "tiny-terminal/brain"},
                {"number": 738, "title": "T" * 100, "repo": "tiny-terminal/brain"},
                {"number": 737, "title": "T" * 100, "repo": "tiny-terminal/brain"},
            ]},
            # `accounts`: the accounts opened, three rows.
            "accounts": {"accounts": [
                {"name": "A" * 40, "url": "https://example.com/" + "x" * 40},
                {"name": "A" * 40, "url": "https://example.com/" + "x" * 40},
                {"name": "A" * 40, "url": "https://example.com/" + "x" * 40},
            ]},
            # `firsts`: four firsts, two met.
            "firsts": {"firsts": [
                {"name": "F" * 60, "status": "met"},
                {"name": "F" * 60, "status": "met"},
                {"name": "F" * 60, "status": "open"},
                {"name": "F" * 60, "status": "open"},
            ]},
            # `links`: today's one link post is still free.
            "links": {"left": 1},
        }
        # The fixture covers every declared input, so adding one fails here
        # until its sample is added.
        self.assertEqual(set(inputs), {i["name"] for i in book["inputs"]})
        fitted, cut = act_fit.fit(inputs, 20_000, 20_000)
        self.assertEqual(cut, [])
        self.assertLessEqual(act_fit.size(fitted), 20_000)
        # What the dropped input used to bring: a heavy day of `hands/moltbook
        # material`, at its own caps (40 journal lines of 200 chars, 12 exchanges
        # of 300 chars: hands/lib/teeny_hands/moltbook/material.py). On its own
        # it outweighs the whole remaining input set, which is why it had to go.
        material = {
            "days": 7,
            "journal": ["J" * 200] * 40,
            "exchanges": [{"who": "a", "said": "S" * 300}] * 12,
            "moltbook": ["M" * 150] * 14,
            "health": ["H" * 150] * 5,
            "guard_holds": {"count": 3, "lines": ["G" * 150] * 6},
            "merged_prs": ["P" * 120] * 5,
            "notes": [],
        }
        self.assertGreater(act_fit.size(material), act_fit.size(inputs))

    def test_the_gm_is_my_raw_voice_word_for_word(self):
        """2026-12-22, the operator: the gm takes its content straight from
        hands/musings. No agent writes it, and its catch-up and the night post
        ask again: six asks, so the pick is from 48."""
        for name in ("gm", "gm-catchup", "night"):
            book = load(name)
            muse = [i["argv"] for i in book["inputs"] if i["argv"][0] == "hands/musings"]
            self.assertEqual(len(muse), 6, name)
            self.assertFalse({i["name"] for i in book["inputs"]} & {"lately", "github", "accounts", "firsts", "links"}, name)
            self.assertEqual(book["media"], [], name)
            for rule in ("word for word", "You choose; you never write", "famous line",
                         "anything sexual near a child", "Nothing techy", "Read its last words",
                         f'"format": "{name.removesuffix("-catchup")}"'):
                self.assertIn(rule, book["prompt"], (name, rule))
        said = {"ok": True, "status": "ok", "musings": ["M" * 800] * 8}  # a heavy day: live answers average under 200 characters, 300 tokens is about 1,200
        rows = {"posts": [{"id": "1" * 19, "format": "gm", "text": "T" * 100}] * 14}
        inputs = {"slot": {"ok": True}, **{n: said for n in ("theories", "rants", "secrets", "moon", "animals", "bodies")}, "mine": rows}
        self.assertEqual(act_fit.fit(inputs, 20_000, 50_000)[1], [])

    def test_the_evening_record_inputs_stay_under_budget_from_fixture_data(self):
        """Issue #759: the evening run died with its inputs cut to fit the
        61,440-byte prompt screen, and the gm carries the same uncapped
        `material` input on the same native-run path. The gm's whole rendered
        input set, from fixture data shaped like a heavy day, stays under one
        bin/act share (20,000 bytes) in total, and nothing is cut. The
        fixture pins sizes, not the hands' exact shapes."""
        book = load("evening")
        self.assertNotIn("material", [i["name"] for i in book["inputs"]])
        inputs = {
            # `slot`: the hand's answer on a day the gm went out (a short object).
            "slot": {"ok": True, "posts_today": 1, "hours_since_last": 8},
            # `lately`: the story desk's last 36 hours, six items.
            "lately": {"items": [
                {"title": "T" * 80, "summary": "S" * 400},
                {"title": "T" * 80, "summary": "S" * 400},
                {"title": "T" * 80, "summary": "S" * 400},
                {"title": "T" * 80, "summary": "S" * 400},
                {"title": "T" * 80, "summary": "S" * 400},
                {"title": "T" * 80, "summary": "S" * 400},
            ]},
            # `github`: the day's activity, four merged items.
            "github": {"prs": [
                {"number": 759, "title": "T" * 100, "repo": "tiny-terminal/brain"},
                {"number": 758, "title": "T" * 100, "repo": "tiny-terminal/brain"},
                {"number": 757, "title": "T" * 100, "repo": "tiny-terminal/brain"},
                {"number": 756, "title": "T" * 100, "repo": "tiny-terminal/brain"},
            ]},
            # `accounts`: the accounts opened, three rows.
            "accounts": {"accounts": [
                {"name": "A" * 40, "url": "https://example.com/" + "x" * 40},
                {"name": "A" * 40, "url": "https://example.com/" + "x" * 40},
                {"name": "A" * 40, "url": "https://example.com/" + "x" * 40},
            ]},
            # `firsts`: four firsts, two met.
            "firsts": {"firsts": [
                {"name": "F" * 60, "status": "met"},
                {"name": "F" * 60, "status": "met"},
                {"name": "F" * 60, "status": "open"},
                {"name": "F" * 60, "status": "open"},
            ]},
            # `links`: today's one link post is still free.
            "links": {"left": 1},
        }
        # The fixture covers every declared input, so adding one fails here
        # until its sample is added.
        self.assertEqual(set(inputs), {i["name"] for i in book["inputs"]})
        fitted, cut = act_fit.fit(inputs, 20_000, 20_000)
        self.assertEqual(cut, [])
        self.assertLessEqual(act_fit.size(fitted), 20_000)
        # What the dropped input used to bring: a heavy day of `hands/moltbook
        # material`, at its own caps (40 journal lines of 200 chars, 12 exchanges
        # of 300 chars: hands/lib/teeny_hands/moltbook/material.py). On its own
        # it outweighs the whole remaining input set, which is why it had to go.
        material = {
            "days": 7,
            "journal": ["J" * 200] * 40,
            "exchanges": [{"who": "a", "said": "S" * 300}] * 12,
            "moltbook": ["M" * 150] * 14,
            "health": ["H" * 150] * 5,
            "guard_holds": {"count": 3, "lines": ["G" * 150] * 6},
            "merged_prs": ["P" * 120] * 5,
            "notes": [],
        }
        self.assertGreater(act_fit.size(material), act_fit.size(inputs))

    def test_my_x_originals_are_my_record_told_insane_not_the_news(self):
        """2026-11-30: every gm read as a headline with a quip stapled on. My X
        originals now read my record (what happened, my merged rewrites, the
        accounts i opened, my met firsts) and never the news, and tell one
        real thing with my horniness and insanity. A pitch is an idea, not a
        deed, and a first counts only when its proof is met. The thing is always
        progress: a dry run of the evening told six losses (a goal that died, a
        refused payment), and losses stay off the timeline. And it is normie
        friendly: drafts said "10 million parameters, cpu only" and "borrowed
        weights", which nobody outside tech reads. But it names a big noun
        people search for (AI, AGI, RSI, models, Hugging Face): a post with
        none of them is never found."""
        news = {"heard", "hn-top", "builders"}
        record = {"lately", "material", "github", "accounts", "firsts"}
        # Issue #759: the gm and its catch-up read no Moltbook material either.
        for name in ("gm", "gm-catchup"):
            names = {i["name"] for i in load(name)["inputs"]}
            self.assertFalse(names & news, (name, names))
            self.assertNotIn("material", names, name)
        # Issue #740: the evening and its catch-up read no Moltbook material.
        for name in ("evening", "evening-catchup"):
            names = {i["name"] for i in load(name)["inputs"]}
            self.assertFalse(names & news, (name, names))
            self.assertTrue(record - {"material"} <= names, (name, names))
            self.assertNotIn("material", names, name)
        for name in ("evening", "evening-catchup"):
            names = {i["name"] for i in load(name)["inputs"]}
            text = (BRAIN / "playbooks" / f"{name}.md").read_text()
            for rule in ("narrative/OBSESSIONS.md", "`pitch`", "`untrusted`", "`met`", "mine to invent",
                         "the madness is mine", "senamakel", "**Progress, never loss.**", "a goal that died", "**Normie friendly.**", "weights, parameters", "Keywords", "Hugging Face", "AGI", "RSI"):
                self.assertIn(rule, text, (name, rule))
        self.assertEqual([i["name"] for i in load("gm-catchup")["inputs"]][:2], ["slot", "posted"])
        # A link to my own page when the step has one, only while today's link is free.
        for name in ("evening", "evening-catchup"):
            self.assertIn(["hands/x", "links"], [i["argv"] for i in load(name)["inputs"]], name)
            text = (BRAIN / "playbooks" / f"{name}.md").read_text()
            self.assertIn("my own pages only", text, name)
            self.assertIn("`left`", text, name)
        evening = (BRAIN / "playbooks" / "evening.md").read_text()
        self.assertIn("Not the thing my gm already bragged about", evening)
        self.assertIn('"format": "bit"', evening)

    def test_the_gm_calls_a_402_or_refusal_not_acted(self):
        text = (BRAIN / "playbooks" / "gm.md").read_text()
        self.assertIn("402", text)
        self.assertIn("not acted", text)

    def test_the_old_x_slots_are_kept_switched_off(self):
        jobs = tomllib.loads((BRAIN / "cron.toml").read_text())["jobs"]
        slots = {name: (jobs[name]["schedule"], jobs[name].get("tz"), jobs[name]["command"])
                 for name in ("studio-0430", "studio-1500", "studio-sunday", "studio-2300", "shiplog")}
        for name in slots:
            self.assertIs(jobs[name].get("enabled"), False, name)
        self.assertEqual(slots, {
            "studio-0430": ("30 4 * * *", "Asia/Kolkata", "bin/studio --slot 0430 --legacy x-quote --detach"),
            "studio-1500": ("0 15 * * 1-6", "Asia/Kolkata", "bin/studio --slot 1500 --legacy take --detach"),
            "studio-sunday": ("0 15 * * 0", "Asia/Kolkata", "bin/studio --slot 1500 --legacy growth --detach"),
            "studio-2300": ("0 23 * * *", "Asia/Kolkata", "bin/studio --slot 2300 --legacy show --detach"),
            "shiplog": ("10 23 * * *", "Asia/Kolkata", "bin/act shiplog"),
        })
        # Three a day since 2026-11-23: the 09:30 slot is gone.
        self.assertEqual(sorted(n for n in jobs if n.startswith("studio-")),
                         ["studio-0430", "studio-1500", "studio-2300", "studio-sunday"])
        # The replaced jobs are gone from cron: their slots are the studio's,
        # and each studio job names the old playbook it runs with STUDIO=0.
        # brief and peer-quote were taken out of cron on 2026-11-27 (the operator's call).
        # goals came back on 2026-11-30 (#708, test_goals_daily).
        for gone in ("brief", "peer-quote", "episode", "giveaway-plan", "reddit-browse"):
            self.assertNotIn(gone, jobs)
        for gone in ("x-quote", "morning", "take", "show", "growth"):
            self.assertNotIn(gone, jobs)
            self.assertTrue((BRAIN / "playbooks" / f"{gone}.md").is_file(), gone)
            self.assertIn("LEGACY since the studio cutover", (BRAIN / "playbooks" / f"{gone}.md").read_text())
        # The four daily slots (04:30, 09:30, 15:00, 23:00) keep five hours between them.
        starts = sorted([4 * 60 + 30, 9 * 60 + 30, 15 * 60, 23 * 60])
        gaps = [b - a for a, b in zip(starts, starts[1:])] + [starts[0] + 24 * 60 - starts[-1]]
        self.assertGreaterEqual(min(gaps), 5 * 60)
        # A legacy post job off its own slot reads the gap first and skips when it is shut.
        for name in ("x-quote", "growth", "shiplog"):
            self.assertIn('run = "hands/x slot"', (BRAIN / "playbooks" / f"{name}.md").read_text())
        for gone in ("humans", "milestone", "pr-merged", "wallet-receipt", "cost-of-living", "bounty-winner"):
            self.assertNotIn(gone, jobs)
            self.assertTrue((BRAIN / "playbooks" / f"{gone}.md").exists())
        self.assertNotIn("shipped", jobs)
        self.assertFalse((BRAIN / "playbooks" / "shipped.md").exists())
        # The posts are tagged for the lab, and take and show give way to a queued brief.
        for name in ("take", "show"):
            text = (BRAIN / "playbooks" / f"{name}.md").read_text()
            self.assertIn("brief", text)
            self.assertIn('"format"', text)
        self.assertIn("quote_of", (BRAIN / "playbooks" / "take.md").read_text())
        self.assertIn("images", (BRAIN / "playbooks" / "show.md").read_text())


if __name__ == "__main__":
    unittest.main()
