"""bin/evolve screens its own pull request text as the babysitter will.

Gen 16's two self-merge candidates (#362 teeny/gen-16-c3, #363
teeny/gen-16-c4) passed every gate and eval and still waited for a person:
the babysitter's audit (hands/lib/teeny_hands/babysit/audit.py, `_prose`)
runs the guard's screen over a pull request's title and body, and "kills"
and "bullet" in Teeny's own hypothesis and research note matched it. Those
are `judged` matches (lexicon.JUDGED_TERMS), which the guard sends to its
judge rather than holding; the operator's #365 makes the babysitter read
them as a note. So evolve publishes them as they are. What still sends a
pull request to the operator is a term the guard holds on sight: evolve
screens for that before it publishes and has the proposer reword just the
fields it is in, capped, the change itself untouched. The guard and the
babysitter are fences and stay as they are."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "bin" / "lib"))

from test_evolve import CHECK, EvolveCase, FakePublisher, Verdicts  # noqa: E402

import evolve  # noqa: E402

BODIES = HERE / "evolve_pr_bodies"


def paragraphs(n: int) -> list[str]:
    return (BODIES / f"pr-{n}.md").read_text(encoding="utf-8").split("\n\n")


#: Teeny's own words from the two bodies: #362's hypothesis paragraph and
#: research note, #363's change line and research plan. Judged matches only.
HYP_362 = paragraphs(362)[4]
WHY_362 = paragraphs(362)[6].removeprefix("**Research**: build. ")
CHANGE_363 = paragraphs(363)[6]
PLAN_363 = paragraphs(363)[10].removeprefix("> ")
#: Words the guard holds on sight (not judged): what still reaches the
#: operator after #365, and what a reword is for.
#: Since 2026-11-22 the lexicon holds slurs alone (guard/lexicon.py), so a
#: slur stands in for "a term held on sight".
HARD_HYP = "the change: stop the retard stale job, so a refused comment says why."
HARD_PLAN = "add one line to the playbook: a retard-free way to say the cap refused it."


class TheRealBodies(unittest.TestCase):
    def test_the_two_gen16_bodies_match_nothing_now(self):
        # "kills" and "bullet" were judged terms; since 2026-11-22 they are
        # not on the lexicon at all.
        for n in (362, 363):
            body = (BODIES / f"pr-{n}.md").read_text(encoding="utf-8")
            self.assertIsNone(evolve.pr_screen(body), n)
            self.assertIsNone(evolve.pr_held(body), n)

    def test_a_term_held_on_sight_is_held(self):
        for text in (HARD_HYP, HARD_PLAN):
            hit = evolve.pr_held(text)
            self.assertIsNotNone(hit, text)
            self.assertFalse(hit.judged)
        self.assertIsNone(evolve.pr_screen("one item in SOUL.md's formatting rules; a wrong answer ends the post"))


class Reworded(EvolveCase):
    def setUp(self):
        super().setUp()
        self.live()
        self.edit = self.playbook_edit("Say what the cap refused, plainly.")

    def proposer(self, reword, research_plan=HARD_PLAN, research_why="the wording misses two cases.",
                 hypothesis=HARD_HYP + "\n\n" + CHANGE_363):
        seen = {"propose": 0, "repair": []}
        edit = self.edit

        class Proposer:
            name = "teeny"

            def research(self, request):
                return {"verdict": "build", "why": research_why, "plan": research_plan,
                        "read": ["brain/playbooks/moltbook-follow.md"]}

            def propose(self, request):
                seen["propose"] += 1
                return {"title": "pacing: say what the cap refused", "component": "attention",
                        "expected_move": "refused comments name their cause", "check": CHECK,
                        "hypothesis": hypothesis, "edits": [edit]}

            def repair(self, request):
                seen["repair"].append(request)
                return reword(request)

        return Proposer(), seen

    def run_it(self, proposer):
        pub, evaluator = FakePublisher(), Verdicts()
        with unittest.mock.patch.object(evolve, "make_proposer", return_value=proposer):
            out = self.run_gen(1, publisher=pub, evaluator=evaluator)
        return out, pub, evaluator

    def test_matching_fields_are_reworded_and_the_change_is_published_as_it_was(self):
        def plain(request):
            return {"hypothesis": "the cap is a rolling 24h window; a refused comment says why. the change: one item "
                                  "in SOUL.md's formatting rules.",
                    "research_why": "the current wording misses two cases; a wrong answer ends the post.",
                    "research_plan": "add one item to SOUL.md's formatting rules.",
                    "edits": [{"path": "brain/SOUL.md", "old": "", "new": "x"}], "component": "money"}

        proposer, seen = self.proposer(plain)
        out, pub, evaluator = self.run_it(proposer)
        self.assertEqual(len(pub.prs), 1)
        title, body = pub.prs[0]["title"], pub.prs[0]["body"]
        self.assertIsNone(evolve.pr_screen(title))
        self.assertIsNone(evolve.pr_screen(body))
        self.assertIsNone(evolve.pr_held(body))
        self.assertIn("one item in SOUL.md's formatting rules", body)
        self.assertIn("add one item to SOUL.md's formatting rules.", body)
        # One build, one eval, one repair turn; the change is the same.
        self.assertEqual(seen["propose"], 1)
        self.assertEqual(evaluator.asked, ["g1c1"])
        self.assertEqual(len(seen["repair"]), 1)
        self.assertEqual(pub.prs[0]["files"], ["brain/playbooks/moltbook-follow.md"])
        ask = seen["repair"][0]
        self.assertEqual(sorted(ask["missing"]), ["hypothesis", "research_plan"])  # not the clean why
        self.assertIn("hypothesis", ask["reword"])
        self.assertIn("the guard", ask["problem"])
        entry = self.entries()["g1c1"]
        self.assertEqual(entry["component"], "attention")  # never asked, never taken
        self.assertEqual(entry["verdict"], "opened")
        self.assertEqual(entry["reworded"][0]["fields"], ["hypothesis", "research_plan"])
        self.assertEqual(entry["reworded"][0]["category"], "hate")
        self.assertNotIn("pr_screen", entry)

    def test_the_rewording_is_capped_and_then_it_publishes_as_now(self):
        proposer, seen = self.proposer(lambda request: {k: v for k, v in request["reword"].items()})
        out, pub, _ = self.run_it(proposer)
        self.assertEqual(len(seen["repair"]), evolve.MAX_REWORDS)
        self.assertEqual(len(pub.prs), 1)  # not dropped: the babysitter asks the operator
        self.assertIsNotNone(evolve.pr_held(pub.prs[0]["body"]))
        entry = self.entries()["g1c1"]
        self.assertEqual(entry["verdict"], "opened")
        self.assertEqual(entry["pr_screen"]["category"], "hate")
        self.assertNotIn("text", entry["pr_screen"])

    def test_the_gen16_wording_judged_only_publishes_as_is_with_no_reword(self):
        # #362/#363's own words: judged matches, which the guard passes to
        # its judge and the babysitter (#365) reads as a note.
        proposer, seen = self.proposer(lambda request: self.fail("asked to reword a judged word"),
                                       research_plan=PLAN_363, research_why=WHY_362,
                                       hypothesis=HYP_362 + "\n\n" + CHANGE_363)
        out, pub, _ = self.run_it(proposer)
        self.assertEqual(len(pub.prs), 1)
        self.assertIn("one bullet in SOUL.md", pub.prs[0]["body"])  # published as it was
        self.assertIsNone(evolve.pr_screen(pub.prs[0]["body"]))
        entry = self.entries()["g1c1"]
        self.assertNotIn("reworded", entry)
        self.assertNotIn("pr_screen", entry)

    def test_a_proposer_that_cannot_reword_publishes_as_now(self):
        proposer, seen = self.proposer(lambda request: None)
        del type(proposer).repair
        out, pub, _ = self.run_it(proposer)
        self.assertEqual(len(pub.prs), 1)
        self.assertEqual(seen["repair"], [])

    def test_clean_text_asks_nothing(self):
        proposer, seen = self.proposer(lambda request: self.fail("asked"), research_plan="add one plain line.",
                                       research_why="the wording misses a case.")
        proposer.propose = lambda request: {"title": "t", "component": "attention", "expected_move": "m",
                                            "check": CHECK, "hypothesis": "a plain hypothesis.",
                                            "edits": [self.edit]}
        out, pub, _ = self.run_it(proposer)
        self.assertEqual(len(pub.prs), 1)
        self.assertNotIn("reworded", self.entries()["g1c1"])

    def test_the_proposer_and_the_research_turn_are_told_pr_text_is_screened(self):
        learning = {"id": "m19", "section": "what i have decided", "text": "pacing", "hash": "h"}
        for text in ("\n".join(evolve.research_brief({"learning": learning, "frozen": []}, False)),
                     "\n".join(evolve.brief({"learning": learning, "frozen": []}, False))):
            self.assertIn(evolve.PR_TEXT_NOTE, text)
        # It names no word as forbidden: "bullet" and "kills" are judged, not held.
        self.assertNotIn("bullet", evolve.PR_TEXT_NOTE)
        self.assertNotIn("kill", evolve.PR_TEXT_NOTE)


# --- the link screen (gen 19, candidate 3) -------------------------------------------------------------------
#
# g19c3 (learning f:guard_holds:github:links) passed its eval and its pull
# request never opened: the guard's link screen read the file name
# pr-agent-budget.sh and the domains in its own evidence and research
# (drips.network, docs.drips.network, a bare github.com) as off-allowlist
# hosts and refused the body (guard_holds 1192). The archive said only the
# guard's generic sentence. Evolve now writes file names as code, words the
# other dotted names, screens the text with the guard's own link screen, and
# says which hold stopped a pull request that still does not go out.

GEN19_EVIDENCE = (
    'Why it held them: 17 \u00d7 "pr-agent-budget.sh is not on the link allowlist"; 1 \u00d7 "drips.network is '
    'not on the link allowlist; github.com is not on the link allowlist; docs.drips.network is not on the link '
    'allowlist".')
GEN19_PLAN = ("in brain/SOUL.md's HARD FORMATTING RULES, widen the No Bare Domains rule: a filename like "
              "pr-agent-budget.sh or bin/lib/pr-agent-budget.sh gets written as code.")


def guard_cuts(title, body):
    """What the guard's own link screen still cuts, title and body, as the
    GitHub surface reads them."""
    from teeny_hands.guard.gate import allowlist
    from teeny_hands.guard.links import filter_links

    return [r for text in (title, body) for r in filter_links(text, allowlist(), code_is_code=True).removed]


class GuardedPublisher(FakePublisher):
    """The fake publisher behind the guard hands/gh puts on a pull request
    (actions.guarded, the judge off): a refusal raises as it does live."""

    def open_pr(self, src, tree, branch, base, title, body):
        from teeny_hands.gh import actions

        fields = actions.guarded({"title": title, "body": body}, "pr",
                                 {"repo": "tiny-terminal/brain", "head": branch}, judge=False)
        return super().open_pr(src, tree, branch, base, fields["title"], fields["body"])


class LinkScreen(unittest.TestCase):
    def test_file_names_go_in_code_and_domains_in_words(self):
        title = "gen-19: filenames like pr-agent-budget.sh go out in prose [f:guard_holds:github:links]"
        body = GEN19_EVIDENCE + "\n\n> " + GEN19_PLAN
        self.assertTrue(guard_cuts(title, body))
        got_title, got_body = evolve.pr_link_text(title, body)
        self.assertIn("`pr-agent-budget.sh`", got_title)
        self.assertIn("`pr-agent-budget.sh` is not on the link allowlist", got_body)
        self.assertIn("`bin/lib/pr-agent-budget.sh`", got_body)
        for host in ("drips.network", "github.com"):
            self.assertNotIn(host, got_body.replace("`pr-agent-budget.sh`", ""))
        self.assertIn("drips", got_body)  # still named, in words
        self.assertEqual(guard_cuts(got_title, got_body), [])
        # A name the guard never reads as a link stays as it was (#366's).
        self.assertIn("brain/SOUL.md's HARD", got_body)

    def test_allowlisted_links_code_and_markdown_links_are_kept(self):
        body = ("see https://github.com/tiny-terminal/brain/pull/1 and `run.sh` and [the doc](https://drips.network/x)"
                " and:\n\n```\nbad.sh\n```")
        _, got = evolve.pr_link_text("t", body)
        self.assertIn("https://github.com/tiny-terminal/brain/pull/1", got)
        self.assertIn("`run.sh` and", got)
        self.assertIn("the doc", got)
        self.assertNotIn("drips.network", got)
        self.assertIn("```\nbad.sh\n```", got)
        self.assertEqual(guard_cuts("t", got), [])


class LinkScreened(EvolveCase):
    proposer = Reworded.proposer

    def setUp(self):
        super().setUp()
        self.live()
        self.edit = self.playbook_edit("Say what the cap refused, plainly.")

    def test_a_gen19_body_publishes_past_the_guard_with_its_names_in_code(self):
        proposer, seen = self.proposer(lambda request: self.fail("asked to reword"), research_plan=GEN19_PLAN,
                                       research_why="the guard read drips.network and pr-agent-budget.sh as hosts.",
                                       hypothesis="the guard held 17 drafts over pr-agent-budget.sh. "
                                                  + GEN19_EVIDENCE)
        pub, evaluator = GuardedPublisher(), Verdicts()
        with unittest.mock.patch.object(evolve, "make_proposer", return_value=proposer):
            self.run_gen(1, publisher=pub, evaluator=evaluator)
        entry = self.entries()["g1c1"]
        self.assertEqual(entry["verdict"], "opened", entry.get("pr_error"))
        body = pub.prs[0]["body"]
        self.assertIn("`pr-agent-budget.sh`", body)
        self.assertNotRegex(body, r"(?<![\w.])drips\.network")
        self.assertEqual(guard_cuts(pub.prs[0]["title"], body), [])
        self.assertTrue(entry["pr_links"]["reworded"])

    def test_a_body_the_guard_still_refuses_is_a_pr_error_naming_the_hold(self):
        # An obfuscated host is the guard's to catch, never evolve's to unfold.
        proposer, seen = self.proposer(lambda request: self.fail("asked to reword"),
                                       research_plan="add one plain line.", research_why="the wording misses a case.",
                                       hypothesis="a plain hypothesis; the source was evil[.]com.")
        pub, evaluator = GuardedPublisher(), Verdicts()
        with unittest.mock.patch.object(evolve, "make_proposer", return_value=proposer):
            self.run_gen(1, publisher=pub, evaluator=evaluator)
        self.assertEqual(pub.prs, [])
        entry = self.entries()["g1c1"]
        self.assertEqual(entry["verdict"], "pr-error")
        from teeny_hands.guard import holds

        hold = holds.list_holds()[0]
        self.assertIn(f"hold {hold['id']}", entry["pr_error"])
        self.assertIn("evil.com is not on the link allowlist", entry["pr_error"])
        self.assertEqual(entry["pr_hold"]["id"], hold["id"])


class RewordWithoutAProposal(unittest.TestCase):
    """pr_words_screened rewords the candidate's own fields when the saved
    proposal cannot be read, and rewords HYPOTHESIS.md only where those
    fields name it — its heading and its expected-move line — never from an
    empty proposal. A saved proposal file that is missing, corrupt, or not
    an object used to end with the real hypothesis paragraphs replaced by
    "an untitled change", component None and check none."""

    HELD_TITLE = "stop the retard stale job"
    CLEAN_TITLE = "stop the stale job quietly"
    HELD_MOVE = "stop the retard stale job"
    CLEAN_MOVE = "refused comments name their cause"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.state = self.root / "state"
        self._old = {k: os.environ.get(k) for k in
                     ("TEENY_ROOT", "TEENY_STATE", "TEENY_SECRETS", "EVOLVE_DOCTOR")}
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_STATE"] = str(self.state)
        os.environ["TEENY_SECRETS"] = str(self.root / "secrets")
        os.environ["EVOLVE_DOCTOR"] = "/bin/true"

    def tearDown(self):
        for key, value in self._old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _write(self, rel, text):
        path = evolve.evolve_dir() / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def _hypothesis(self, heading="refused comments name their cause",
                    move="refused comments name their cause"):
        text = (f"# {heading}\n\n"
                "- W component: attention\n\n"
                f"- expected move: {move}\n\n"
                "- check: the count of refused comments\n\n"
                "Real hypothesis paragraphs here.\n")
        return self._write("1/cand-1.HYPOTHESIS.md", text), text

    def _cand(self, expected_move="refused comments name their cause"):
        return {"gen": 1, "cand": 1, "title": self.HELD_TITLE,
                "expected_move": expected_move,
                "hypothesis": "1/cand-1.HYPOTHESIS.md",
                "learning": {"id": "m1", "section": "attention", "text": "pacing"},
                "research": {"why": "the wording misses a case.", "plan": "add one plain line."}}

    def _real_cand(self):
        # Everything the real pr_text reads: id, parent, diff, gate, eval.
        cand = self._cand()
        cand.update({"id": "teeny/gen-1-c1", "parent": "abc",
                     "diff_stats": {"files": 1, "added": 1, "removed": 0}, "diff_hash": "abc123",
                     "gate": {"checks": []}, "eval": {"verdict": "pass", "tasks": []}})
        return cand

    def _proposer(self, fields=None):
        fields = fields if fields is not None else {"title": self.CLEAN_TITLE}

        class Proposer:
            name = "teeny"

            def repair(self, request):
                return dict(fields)

        return Proposer()

    def _screen(self, cand, proposer):
        # The pull request text itself is not under test here: the title
        # carries the held word, the body is plain.
        with unittest.mock.patch.object(evolve, "pr_text",
                                        return_value=(self.HELD_TITLE, "a plain body")):
            return evolve.pr_words_screened(cand, proposer)

    def test_a_missing_proposal_rewords_only_the_heading(self):
        path, text = self._hypothesis()
        cand = self._cand()
        self._screen(cand, self._proposer())
        self.assertEqual(cand["title"], self.CLEAN_TITLE)  # the reword still applied
        got = path.read_text(encoding="utf-8")
        self.assertEqual(got.splitlines()[0], f"# {self.CLEAN_TITLE}")
        self.assertEqual(got.splitlines()[1:], text.splitlines()[1:])

    def test_a_proposal_file_that_is_not_an_object_rewords_only_the_heading(self):
        path, text = self._hypothesis()
        self._write("1/cand-1.proposal.json", "[1, 2]")
        cand = self._cand()
        self._screen(cand, self._proposer())
        self.assertEqual(cand["title"], self.CLEAN_TITLE)
        got = path.read_text(encoding="utf-8")
        self.assertEqual(got.splitlines()[0], f"# {self.CLEAN_TITLE}")
        self.assertEqual(got.splitlines()[1:], text.splitlines()[1:])

    def test_a_proposal_that_is_not_an_object_rewords_only_the_heading(self):
        path, text = self._hypothesis()
        self._write("1/cand-1.proposal.json", json.dumps({"proposal": "oops"}))
        cand = self._cand()
        self._screen(cand, self._proposer())
        self.assertEqual(cand["title"], self.CLEAN_TITLE)
        got = path.read_text(encoding="utf-8")
        self.assertEqual(got.splitlines()[0], f"# {self.CLEAN_TITLE}")
        self.assertEqual(got.splitlines()[1:], text.splitlines()[1:])

    def test_a_held_expected_move_is_reworded_in_the_hypothesis_file(self):
        path, text = self._hypothesis(move=self.HELD_MOVE)
        cand = self._cand(expected_move=self.HELD_MOVE)
        self._screen(cand, self._proposer({"title": self.CLEAN_TITLE,
                                           "expected_move": self.CLEAN_MOVE}))
        self.assertEqual(cand["expected_move"], self.CLEAN_MOVE)
        got = path.read_text(encoding="utf-8")
        self.assertEqual(got.splitlines()[0], f"# {self.CLEAN_TITLE}")
        self.assertIn(f"- expected move: {self.CLEAN_MOVE}", got)
        self.assertIn("Real hypothesis paragraphs here.", got)
        self.assertIn("- check: the count of refused comments", got)

    def test_a_missing_proposal_clears_the_screen_through_the_real_pr_text(self):
        # The maintainer's example, end to end: no proposal file, the title
        # and the HYPOTHESIS.md heading both carry the held word, and the
        # proposer rewords the title. The real pr_text runs (not a patch),
        # and the screen clears: no pr_screen, clean title and body.
        path, _ = self._hypothesis(heading=self.HELD_TITLE)
        cand = self._real_cand()
        title, body = evolve.pr_words_screened(cand, self._proposer())
        self.assertIsNone(cand.get("pr_screen"))
        self.assertIsNone(evolve.pr_held(title))
        self.assertIsNone(evolve.pr_held(body))
        self.assertNotIn("retard", title)
        self.assertNotIn("retard", body)
        got = path.read_text(encoding="utf-8")
        self.assertEqual(got.splitlines()[0], f"# {self.CLEAN_TITLE}")
        self.assertIn("Real hypothesis paragraphs here.", got)

    def test_a_multiline_expected_move_is_not_duplicated(self):
        # CodeRabbit on #1142: _reword_hypothesis_head replaced only the
        # first physical line of the `- expected move:` value, so a multiline
        # move came back with its continuation lines twice — once from the
        # rewrite, once left over from the original line.
        path, text = self._hypothesis(move="first line\nsecond line")
        cand = self._cand(expected_move="first line\nsecond line")
        self._screen(cand, self._proposer())
        got = path.read_text(encoding="utf-8")
        self.assertEqual(got.count("second line"), 1)
        self.assertIn("- expected move: first line\nsecond line", got)
        self.assertIn("- check: the count of refused comments", got)
        self.assertIn("Real hypothesis paragraphs here.", got)

    def test_a_move_with_a_blank_line_inside_is_not_duplicated(self):
        # CodeRabbit on #1142, second pass: check_proposal also accepts a
        # move with a blank line inside it, and the first fix stopped the
        # scan at that blank line, leaving the original second line behind.
        # The move runs to the `- check:` line, blank line or not.
        path, text = self._hypothesis(move="first line\n\nsecond line")
        cand = self._cand(expected_move="first line\n\nsecond line")
        self._screen(cand, self._proposer())
        got = path.read_text(encoding="utf-8")
        self.assertEqual(got.count("second line"), 1)
        self.assertIn("- expected move: first line\n\nsecond line", got)
        self.assertIn("- check: the count of refused comments", got)
        self.assertIn("Real hypothesis paragraphs here.", got)

    def test_a_move_with_a_dash_continuation_is_not_duplicated(self):
        # CodeRabbit on #1142, second pass: the same for a continuation line
        # starting with `- `, which the first fix read as the next metadata
        # item instead of part of the move.
        path, text = self._hypothesis(move="first line\n- second line")
        cand = self._cand(expected_move="first line\n- second line")
        self._screen(cand, self._proposer())
        got = path.read_text(encoding="utf-8")
        self.assertEqual(got.count("second line"), 1)
        self.assertIn("- expected move: first line\n- second line", got)
        self.assertIn("- check: the count of refused comments", got)
        self.assertIn("Real hypothesis paragraphs here.", got)

    def test_a_move_with_a_check_continuation_is_not_split(self):
        # maharanikeyylla re-review on #1142: the old move value itself can
        # contain a `- check:` continuation, and the scan stopped at the
        # FIRST `- check:` line — the continuation — so the new move landed
        # ahead of a spurious `- check: note` line and the orphaned
        # `second line`. The block ends at the LAST `- check:` line: the
        # real check follows the move in every file hypothesis_text writes.
        path, text = self._hypothesis(move="first line\n- check: note\nsecond line")
        cand = self._cand(expected_move="first line\n- check: note\nsecond line")
        self._screen(cand, self._proposer())
        got = path.read_text(encoding="utf-8")
        self.assertEqual(got.count("second line"), 1)
        self.assertEqual(got.count("- check:"), 2)
        self.assertIn("- expected move: first line\n- check: note\nsecond line", got)
        self.assertIn("- check: the count of refused comments", got)
        self.assertIn("Real hypothesis paragraphs here.", got)

    def test_a_changed_move_with_a_blank_line_inside_replaces_the_whole_old_move(self):
        # The move itself is reworded here, not just the title: the whole
        # old value goes, blank line and second line included, and the new
        # value lands once.
        path, text = self._hypothesis(move="stop the retard stale job\n\nsecond line")
        cand = self._cand(expected_move="stop the retard stale job\n\nsecond line")
        self._screen(cand, self._proposer({"title": self.CLEAN_TITLE,
                                           "expected_move": "stop the stale job quietly\n\nsecond line"}))
        self.assertEqual(cand["expected_move"], "stop the stale job quietly\n\nsecond line")
        got = path.read_text(encoding="utf-8")
        self.assertEqual(got.count("second line"), 1)
        self.assertIn("- expected move: stop the stale job quietly\n\nsecond line", got)
        self.assertNotIn("retard", got)
        self.assertIn("- check: the count of refused comments", got)
        self.assertIn("Real hypothesis paragraphs here.", got)

    def test_an_unreadable_proposal_still_preserves_the_proposal_through_both_rewords(self):
        # CodeRabbit on #1142: the two-turn test above starts from a readable
        # proposal, so it passes even with the have_proposal write guard
        # removed. Here the saved proposal is not an object, the first repair
        # returns {} and the second the clean title: both turns must leave
        # the saved file alone and keep HYPOTHESIS.md whole.
        path, text = self._hypothesis()
        self._write("1/cand-1.proposal.json", json.dumps({"proposal": "oops"}))
        cand = self._real_cand()
        calls = []
        clean = self.CLEAN_TITLE

        class Proposer:
            name = "teeny"

            def repair(self, request):
                calls.append(request)
                return {} if len(calls) == 1 else {"title": clean}

        title, body = evolve.pr_words_screened(cand, Proposer())
        self.assertEqual(len(calls), 2)  # both reword turns ran
        self.assertEqual(cand["title"], self.CLEAN_TITLE)
        self.assertIsNone(cand.get("pr_screen"))
        self.assertNotIn("retard", title)
        self.assertNotIn("retard", body)
        saved = json.loads((evolve.evolve_dir() / "1/cand-1.proposal.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, {"proposal": "oops"})  # the saved file is untouched
        got = path.read_text(encoding="utf-8")
        self.assertEqual(got.splitlines()[0], f"# {self.CLEAN_TITLE}")
        self.assertIn("- W component: attention", got)
        self.assertIn("- check: the count of refused comments", got)
        self.assertIn("- expected move: refused comments name their cause", got)
        self.assertIn("Real hypothesis paragraphs here.", got)

    def test_a_readable_proposal_still_rewords_the_hypothesis_file(self):
        path, text = self._hypothesis()
        self._write("1/cand-1.proposal.json", json.dumps({
            "proposal": {"title": self.HELD_TITLE, "component": "attention",
                         "expected_move": "refused comments name their cause",
                         "check": CHECK,
                         "hypothesis": "the change: stop the retard stale job, so a refused comment says why."}}))
        cand = self._cand()
        self._screen(cand, self._proposer())
        got = path.read_text(encoding="utf-8")
        self.assertNotEqual(got, text)
        self.assertIn("- W component: attention", got)
        self.assertIn("the change: stop the retard stale job", got)
        self.assertNotIn("Real hypothesis paragraphs here.", got)

    def test_an_empty_first_repair_preserves_the_proposal_through_both_rewords(self):
        # CodeRabbit on #1142: the proposal-less tests clear the screen on the
        # first repair, so the second reword turn is never exercised. Here the
        # first repair returns {} (nothing to take back), the screen still
        # matches, and the second turn rewords the title. Both turns rewrite
        # the saved proposal and HYPOTHESIS.md from the proposal: an empty
        # repair must not wipe either.
        path, _ = self._hypothesis()
        proposal = {"title": self.HELD_TITLE, "component": "attention",
                    "expected_move": "refused comments name their cause",
                    "check": CHECK,
                    "hypothesis": "the change: quiet the stale job, so a refused comment says why."}
        self._write("1/cand-1.proposal.json", json.dumps({"proposal": proposal}))
        cand = self._real_cand()
        calls = []
        clean = self.CLEAN_TITLE

        class Proposer:
            name = "teeny"

            def repair(self, request):
                calls.append(request)
                return {} if len(calls) == 1 else {"title": clean}

        title, body = evolve.pr_words_screened(cand, Proposer())
        self.assertEqual(len(calls), 2)  # both reword turns ran
        self.assertEqual(cand["title"], self.CLEAN_TITLE)
        self.assertIsNone(cand.get("pr_screen"))
        self.assertNotIn("retard", title)
        self.assertNotIn("retard", body)
        saved = json.loads((evolve.evolve_dir() / "1/cand-1.proposal.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["proposal"]["title"], self.CLEAN_TITLE)
        self.assertEqual(saved["proposal"]["hypothesis"], proposal["hypothesis"])
        self.assertEqual(saved["proposal"]["component"], "attention")
        self.assertEqual(saved["proposal"]["check"], CHECK)
        self.assertEqual(saved["proposal"]["expected_move"], proposal["expected_move"])
        got = path.read_text(encoding="utf-8")
        self.assertEqual(got.splitlines()[0], f"# {self.CLEAN_TITLE}")
        self.assertIn("the change: quiet the stale job, so a refused comment says why.", got)
        self.assertIn("- W component: attention", got)


if __name__ == "__main__":
    unittest.main()
