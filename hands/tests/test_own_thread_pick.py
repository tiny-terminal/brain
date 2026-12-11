"""home/tools/own-thread-pick: rank the replies under my own X posts (issue #1024)."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "own-thread-pick" / "run.py"

spec = importlib.util.spec_from_file_location("own_thread_pick", TOOL)
otp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(otp)

ME = "111"
POSTS = {
    "p1": "Tiny drops and tiny terminal updates are shipping this week",
    "p2": "My embryo model learned a new voice today",
    "p3": "Show what you made this week, I want to see it",
}


def reply(rid, text, parent="p1", author="222", at="2026-12-06T08:00:00Z"):
    return {"id": rid, "author_id": author, "parent_id": parent,
            "text": text, "created_at": at}


def payload(replies, posts=None, answered_today=0, me=ME):
    data: dict = {"me": me, "posts": POSTS if posts is None else posts,
                  "replies": replies}
    if answered_today is not None:
        data["answered_today"] = answered_today
    return data


GOOD_QUESTION = (
    "Why does the tiny terminal update change how drops work for everyone here?"
)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def run_tool(self, data=None, raw=None, path=None):
        if path is None:
            path = Path(self.tmp.name) / "in.json"
            if raw is not None:
                path.write_text(raw, encoding="utf-8")
            else:
                path.write_text(json.dumps(data), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = otp.main([str(path)])
        text = out.getvalue().strip()
        return code, json.loads(text) if text else None


class PickTests(Base):
    def test_question_of_ten_words_scores_six_and_is_answered(self):
        code, result = self.run_tool(payload([reply("r1", GOOD_QUESTION)]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"],
                         [{"id": "r1", "parent_id": "p1", "score": 6}])
        self.assertEqual(result["skip"], [])

    def test_emoji_only_reply_skips_too_short(self):
        code, result = self.run_tool(payload([reply("r1", "🙏🔥")]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"], [])
        self.assertEqual(result["skip"],
                         [{"id": "r1", "score": -5, "why": "too_short"}])

    def test_only_a_link_skips_too_short(self):
        code, result = self.run_tool(
            payload([reply("r1", "https://x.com/someone/status/1")]))
        self.assertEqual(code, 0)
        self.assertEqual(result["skip"][0]["why"], "too_short")

    def test_query_string_link_does_not_count_as_a_question(self):
        # A promo link with a query string: 5 words, no question outside the
        # URL, no shared word — 0, not the +3 the "?" in the URL used to give.
        code, result = self.run_tool(
            payload([reply("r1", "gm fam check my coin https://pump.fun/coin?ref=abc")]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"], [])
        self.assertEqual(result["skip"],
                         [{"id": "r1", "score": 0, "why": "below_threshold"}])

    def test_schemeless_link_does_not_count_as_a_question(self):
        # The maintainer's example, without a scheme: the `?` survives
        # strip_urls unless a bare domain with a path or query counts as a
        # link too. 5 words, no question outside the URL, no shared word.
        code, result = self.run_tool(
            payload([reply("r1", "gm fam check my coin pump.fun/coin?ref=abc")]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"], [])
        self.assertEqual(result["skip"],
                         [{"id": "r1", "score": 0, "why": "below_threshold"}])

    def test_trailing_question_mark_after_a_link_is_kept(self):
        # The maintainer's example: `v1.5?` ends the sentence with a
        # question, and so does a link that ends in `?` — the bare-domain
        # branch takes `?` as a query delimiter even with nothing after
        # it, and the scheme branch eats it with the URL, so both used to
        # strip the `?` along with the link and score 0 (below_threshold)
        # instead of 3. `did` is not a question-word starter, so the `?`
        # is the whole +3 in the second case.
        for text in ("Any update on v1.5?",
                     "Did you see https://x.com/a?"):
            code, result = self.run_tool(payload([reply("r1", text)]))
            self.assertEqual(code, 0, text)
            self.assertEqual(result["answer"],
                             [{"id": "r1", "parent_id": "p1", "score": 3}],
                             text)
            self.assertEqual(result["skip"], [], text)

    def test_html_entities_are_not_words(self):
        # The X API escapes & as &amp;, and WORD_RE used to count `amp`
        # as a word, so `gm &amp; gn` was 3 words and not too_short.
        code, result = self.run_tool(payload([reply("r1", "gm &amp; gn")]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"], [])
        self.assertEqual(result["skip"],
                         [{"id": "r1", "score": -5, "why": "too_short"}])

    def test_huge_int_values_are_input_unreadable(self):
        # A 400-digit JSON integer: math.isfinite raises OverflowError
        # instead of returning False, in parse_input (answered_today) and
        # in _created_ts (created_at) alike — main() turns both into
        # input_unreadable (exit 2 with JSON), never a traceback.
        huge = int("9" * 400)
        code, result = self.run_tool(
            payload([reply("r1", GOOD_QUESTION)], answered_today=huge))
        self.assertEqual(code, 2)
        self.assertEqual(result, {"error": "input_unreadable"})
        code, result = self.run_tool(
            payload([reply("r1", GOOD_QUESTION, at=huge)]))
        self.assertEqual(code, 2)
        self.assertEqual(result, {"error": "input_unreadable"})

    def test_ellipsis_is_not_a_link(self):
        # An ellipsis is not a URL: `interesting...?` keeps its word and
        # its question mark, so this is a 3-word question (+3), not a
        # 2-word reply with no question (-5, too_short).
        code, result = self.run_tool(
            payload([reply("r1", "This looks interesting...?")]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"],
                         [{"id": "r1", "parent_id": "p1", "score": 3}])
        self.assertEqual(result["skip"], [])

    def test_contraction_counts_as_one_word(self):
        # "What's up?" is 2 words, not 3: the apostrophe stays inside the
        # word, so it is too_short (-5) despite the "?" (+3).
        self.assertEqual(otp.words("What's up?"), ["What's", "up"])
        code, result = self.run_tool(payload([reply("r1", "What's up?")]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"], [])
        self.assertEqual(result["skip"],
                         [{"id": "r1", "score": -2, "why": "too_short"}])

    def test_contracted_question_starter_without_question_mark(self):
        # The maintainer's examples (review on #1027): WORD_RE keeps a
        # contraction as one word, so "What's" never matched
        # QUESTION_STARTERS and a question that opens with a contracted
        # starter and has no "?" lost its +3. "What's the plan for drops
        # next week" shares "drops" with p1 (7 words, no "?") — 4, not 1
        # — and is answered; the same for "How's the embryo model doing
        # now" under p2 (shares "embryo" and "model").
        code, result = self.run_tool(
            payload([reply("r1", "What's the plan for drops next week")]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"],
                         [{"id": "r1", "parent_id": "p1", "score": 4}])
        self.assertEqual(result["skip"], [])
        code, result = self.run_tool(
            payload([reply("r1", "How's the embryo model doing now", parent="p2")]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"],
                         [{"id": "r1", "parent_id": "p2", "score": 4}])
        self.assertEqual(result["skip"], [])

    def test_contracted_starter_matches_before_the_apostrophe(self):
        # "Who's" is "who" and "Where's" is "where" — and a curly
        # apostrophe (\u2019) splits the same way as a straight one, so
        # the starter is found either way. But "Can't" is NOT "can":
        # "Can't wait ..." is praise, not a question (maintainer review
        # 6271395641), so it does not ask something.
        for text in ("Who's leading the drops work this week",
                     "Where\u2019s the embryo model running now"):
            self.assertTrue(otp.asks_something(text), text)
        self.assertFalse(otp.asks_something("Can't wait to see it"))
        # End to end: "Can't wait to see it" (5 words, no "?") scores 0
        # and is skipped below_threshold — it must not eat an answer slot.
        code, result = self.run_tool(payload(
            [reply("r1", "Can't wait to see it")]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"], [])
        self.assertEqual(result["skip"],
                         [{"id": "r1", "score": 0, "why": "below_threshold"}])

    def test_chained_negative_contraction_is_not_a_starter(self):
        # CodeRabbit review on #1027 (comment 4865714987): "Can't've
        # been easy" splits to ["Can", "t've"], so the old suffix check
        # (parts[1] == "t") missed the n't form and "can" matched a
        # starter — score 3, answered. The first suffix is "t" even when
        # another contraction follows it, so it scores 0 and is skipped
        # below_threshold. Positive starters still match, and the plain
        # "Can't wait to see it" praise case stays below threshold.
        self.assertFalse(otp.asks_something("Can't've been easy"))
        self.assertFalse(otp.asks_something(
            "Can\u2019t\u2019ve been easy"))
        self.assertTrue(otp.asks_something(
            "What's the plan for drops next week"))
        self.assertFalse(otp.asks_something("Can't wait to see it"))
        # End to end: "Can't've been easy" (3 words, no "?") scores 0
        # and is skipped below_threshold.
        code, result = self.run_tool(payload(
            [reply("r1", "Can't've been easy")]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"], [])
        self.assertEqual(result["skip"],
                         [{"id": "r1", "score": 0, "why": "below_threshold"}])

    def test_shared_word_bonus_counts_letters_not_apostrophes(self):
        # CodeRabbit review on #1027: "we're" is 5 characters only
        # because of the apostrophe — neither text has a five-letter
        # word, so the parent "We're live" and the eight-word reply "I
        # hope we're going to see it soon" share nothing: score 2
        # (length only), below_threshold, not 3 in answer. A genuine
        # five-letter word still earns the bonus.
        self.assertFalse(otp.shares_long_word(
            "We're live", "I hope we're going to see it soon"))
        self.assertTrue(otp.shares_long_word(
            "Tiny drops shipping soon", "I love tiny drops shipping"))
        code, result = self.run_tool(payload(
            [reply("r1", "I hope we're going to see it soon")],
            posts={"p1": "We're live"}))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"], [])
        self.assertEqual(result["skip"],
                         [{"id": "r1", "score": 2, "why": "below_threshold"}])

    def test_mixed_created_at_sorts_without_crashing(self):
        # An int epoch and an ISO string in one run used to raise TypeError
        # in the sort and exit 2 with input_unreadable. The int epoch
        # (2024-12-06) is older than the ISO one, and a value that will not
        # parse sorts last among ties.
        replies = [reply("r-new", GOOD_QUESTION, parent="p2",
                         at="2026-12-06T09:00:00Z"),
                   reply("r-old", GOOD_QUESTION, parent="p2", at=1733472000),
                   reply("r-bad", GOOD_QUESTION, parent="p2", at="not-a-date")]
        code, result = self.run_tool(payload(replies))
        self.assertEqual(code, 0)
        self.assertEqual([a["id"] for a in result["answer"]],
                         ["r-old", "r-new", "r-bad"])

    def test_me_must_be_a_non_empty_string(self):
        # Without me, a reply with no author_id is also None, and `!= me`
        # would count it as mine: the input is incomplete, not a self-skip.
        for bad_me in (None, "", "   ", 123):
            code, result = self.run_tool(
                payload([reply("r1", GOOD_QUESTION)], me=bad_me))
            self.assertEqual(code, 2, bad_me)
            self.assertEqual(result, {"error": "input_unreadable"})

    def test_reply_without_author_is_not_mine_once_me_is_known(self):
        code, result = self.run_tool(
            payload([reply("r1", GOOD_QUESTION, author=None)]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"],
                         [{"id": "r1", "parent_id": "p1", "score": 6}])

    def test_answered_today_nonfinite_means_day_cap(self):
        # Infinity/NaN in the JSON used to crash int() with OverflowError
        # (main catches ValueError, not OverflowError) instead of capping.
        for bad in (float("inf"), float("nan")):
            code, result = self.run_tool(
                payload([reply("r1", GOOD_QUESTION)], answered_today=bad))
            self.assertEqual(code, 0, bad)
            self.assertEqual(result["answer"], [])
            self.assertEqual(result["budget_left"], 0)
            self.assertEqual(result["skip"][0]["why"], "day_cap")

    def test_five_worth_answering_under_one_post_returns_three(self):
        replies = [reply(f"r{i}", GOOD_QUESTION, at=f"2026-12-06T08:0{i}:00Z")
                   for i in range(1, 6)]
        code, result = self.run_tool(payload(replies))
        self.assertEqual(code, 0)
        self.assertEqual([a["id"] for a in result["answer"]],
                         ["r1", "r2", "r3"])
        self.assertEqual([(s["id"], s["why"]) for s in result["skip"]],
                         [("r4", "post_cap"), ("r5", "post_cap")])

    def test_answered_today_eleven_returns_at_most_one(self):
        replies = [reply(f"r{i}", GOOD_QUESTION, parent=f"p{i}",
                         at=f"2026-12-06T08:0{i}:00Z") for i in range(1, 4)]
        code, result = self.run_tool(payload(replies, answered_today=11))
        self.assertEqual(code, 0)
        self.assertEqual(len(result["answer"]), 1)
        self.assertEqual(result["budget_left"], 1)
        self.assertEqual([s["why"] for s in result["skip"]],
                         ["day_cap", "day_cap"])

    def test_budget_left_is_twelve_minus_answered_today(self):
        _, result = self.run_tool(payload([], answered_today=4))
        self.assertEqual(result["budget_left"], 8)

    def test_unknown_parent_scores_without_shared_word_point(self):
        code, result = self.run_tool(
            payload([reply("r1", GOOD_QUESTION, parent="nope")]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"],
                         [{"id": "r1", "parent_id": "nope", "score": 5}])

    def test_own_reply_skips_self(self):
        code, result = self.run_tool(
            payload([reply("r1", GOOD_QUESTION, author=ME)]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"], [])
        self.assertEqual(result["skip"][0]["why"], "self")

    def test_answered_today_missing_means_day_cap(self):
        code, result = self.run_tool(
            payload([reply("r1", GOOD_QUESTION)], answered_today=None))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"], [])
        self.assertEqual(result["budget_left"], 0)
        self.assertEqual(result["skip"][0]["why"], "day_cap")

    def test_answered_today_not_a_number_means_day_cap(self):
        code, result = self.run_tool(
            payload([reply("r1", GOOD_QUESTION)], answered_today="four"))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"], [])
        self.assertEqual(result["skip"][0]["why"], "day_cap")

    def test_empty_replies_prints_empty_answer_and_exits_zero(self):
        code, result = self.run_tool(payload([]))
        self.assertEqual(code, 0)
        self.assertEqual(result, {"answer": [], "skip": [],
                                  "budget_left": 12})

    def test_plain_praise_below_threshold(self):
        code, result = self.run_tool(payload(
            [reply("r1", "Nice post, thanks for sharing it with us all today")]))
        self.assertEqual(code, 0)
        self.assertEqual(result["answer"], [])
        self.assertEqual(result["skip"],
                         [{"id": "r1", "score": 2, "why": "below_threshold"}])

    def test_ties_go_to_the_older_reply(self):
        replies = [reply("r-new", GOOD_QUESTION, parent="p2",
                         at="2026-12-06T09:00:00Z"),
                   reply("r-old", GOOD_QUESTION, parent="p2",
                         at="2026-12-06T08:00:00Z")]
        _, result = self.run_tool(payload(replies))
        self.assertEqual([a["id"] for a in result["answer"]],
                         ["r-old", "r-new"])

    def test_missing_input_file_exits_two(self):
        code, result = self.run_tool(
            path=Path(self.tmp.name) / "no-such-file.json")
        self.assertEqual(code, 2)
        self.assertEqual(result, {"error": "input_unreadable"})

    def test_not_json_input_exits_two(self):
        code, result = self.run_tool(raw="{not json")
        self.assertEqual(code, 2)
        self.assertEqual(result, {"error": "input_unreadable"})

    def test_no_arguments_exits_two(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = otp.main([])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out.getvalue().strip()),
                         {"error": "input_unreadable"})


class WiringTests(Base):
    def test_context_does_not_tell_a_tool_less_agent_to_run_the_tool(self):
        # CONTEXT.md reaches only the tool-less SPEAKING agents, and the
        # frozen x-replies pass cannot run a tool either: the tool must not
        # be named there in any words, or a turn that cannot run anything
        # is told to run it. (Checking one exact sentence would still pass
        # if the instruction came back reworded.)
        context = (REPO / "brain" / "CONTEXT.md").read_text(encoding="utf-8")
        self.assertNotIn("own-thread-pick", context)

    def test_docs_describes_the_tool_and_its_scores(self):
        docs = (REPO / "docs" / "x.md").read_text(encoding="utf-8")
        self.assertIn("own-thread-pick", docs)
        self.assertIn("3 or more", docs)


if __name__ == "__main__":
    unittest.main()
