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
        # frozen x-replies pass cannot run a tool either: the line telling
        # a turn to write notes/own-thread.json and run this tool must not
        # be there, or a turn that cannot run anything is told to run it.
        line = ("Before I answer replies under my own X posts, I write them "
                "to `notes/own-thread.json` and run "
                "`home/tools/own-thread-pick/run.py notes/own-thread.json`, "
                "and I answer only the ids in `answer`, in that order.")
        context = (REPO / "brain" / "CONTEXT.md").read_text(encoding="utf-8")
        self.assertNotIn(line, context)

    def test_docs_describes_the_tool_and_its_scores(self):
        docs = (REPO / "docs" / "x.md").read_text(encoding="utf-8")
        self.assertIn("own-thread-pick", docs)
        self.assertIn("3 or more", docs)


if __name__ == "__main__":
    unittest.main()
