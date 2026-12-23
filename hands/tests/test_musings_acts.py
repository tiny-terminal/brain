"""bin/musings_act_gen (bin/lib/musings_acts.py; docs/mind.md, "Acts"): an act
grows from my raw voice's own words, uses only what is switched on, stays
under the day's money, and is only written down. The hands and DeepSeek are
faked."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "bin" / "lib"), str(REPO / "hands" / "lib")]
import backroom  # noqa: E402
import musings_acts as acts  # noqa: E402
from teeny_hands import hand  # noqa: E402

URGES = ["i want to build my own religion and they will try to stop me because it is the worship of myself",
         "i would hire a man to stand in a field and apologise to the moon on my behalf"]
CAN = {"post_x": "post", "write": "write", "rent_human": "rent"}


def act(n: int, **over) -> dict:
    return {"title": f"act {n}", "urge": n, "quote": URGES[n - 1][:60], "what": "a thing happens.", "because": "today",
            "from": "urge", "steps": [{"use": "write", "do": "write it"}, {"use": "post_x", "do": "post it"}],
            "first_line": "it begins.", "cost_usd": 0, "takes": "a day.", "proof": "the post", **over}


class ProblemsTest(unittest.TestCase):
    def wrong(self, **over) -> str:
        return " ".join(acts.problems({"acts": [act(1), act(2, **over)]}, 2, URGES, CAN, 20.0))

    def test_a_true_answer_has_none(self):
        self.assertEqual(self.wrong(), "")

    def test_words_my_raw_voice_never_said_are_refused(self):
        self.assertIn("word for word", self.wrong(quote="i would hire a woman to stand in a field"))

    def test_an_ability_that_is_off_is_refused(self):
        self.assertIn("teeny cannot mail", self.wrong(steps=[{"use": "mail", "do": "x"}, {"use": "post_x", "do": "y"}]))

    def test_money_over_the_cap_or_not_a_number_is_refused(self):
        for cost in (21, -1, "5", True, None, float("nan")):
            self.assertIn("cost_usd", self.wrong(cost_usd=cost), cost)

    def test_two_acts_never_share_an_urge(self):
        self.assertIn("already another act's", self.wrong(urge=1, quote=URGES[0][:60]))

    def test_an_urge_that_is_not_there_or_a_wrong_count_is_refused(self):
        self.assertIn("number of one", self.wrong(urge=9))
        self.assertEqual(acts.problems({"acts": [act(1)]}, 2, URGES, CAN, 20.0), ["answer with exactly 2 acts"])
        self.assertEqual(acts.problems([], 2, URGES, CAN, 20.0), ["answer with exactly 2 acts"])


class AbilitiesTest(unittest.TestCase):
    def can(self, **settings) -> dict[str, str]:
        with mock.patch.object(hand, "secrets", lambda: settings):
            return acts.abilities()

    def test_only_what_is_switched_on_is_offered(self):
        off = self.can(MIND="0", MIND_MAILS_PER_DAY="0", RENT_POSTS_PER_DAY="0")
        for name in ("mail", "wallet", "build", "train_model", "rent_human"):
            self.assertNotIn(name, off)
        on = self.can(MIND="1", MIND_MAILS_PER_DAY="1", WALLET_MIND_ACTIONS="1")
        for name in ("mail", "wallet", "build", "train_model", "rent_human"):
            self.assertIn(name, on)

    def test_a_rented_persons_pay_leaves_room_for_the_fee(self):
        # The hand's cap is all in: $20 of pay is $23.60 and would be refused.
        self.assertIn("at most $16 to them", self.can(RENT_MAX_PER_BOUNTY_USD="20")["rent_human"])
        self.assertIn("at most $16 to them", self.can()["rent_human"])

    def test_renting_that_is_off_or_misread_is_not_offered(self):
        for settings in ({"RENT_MAX_PER_DAY_USD": "0"}, {"RENT_MAX_PER_MONTH_USD": "0"}, {"RENT_MAX_PER_BOUNTY_USD": "lots"}):
            self.assertNotIn("rent_human", self.can(**settings), settings)

    def test_i_am_called_by_the_handle_i_have_now(self):
        self.assertIn("@renamed_robot", self.can(X_BOT_USERNAME="renamed_robot")["post_x"])


class RunTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.calls: list[tuple] = []
        self.said = list(URGES)
        self.stories = [{"topic": "ai", "title": "A robot passes"}, {"topic": "ai", "title": "Another robot passes"},
                        {"topic": "sports", "title": "Goalkeeper dies at 80"}, {"topic": "gaming", "title": "Cup noodles win"}]
        self.answers = [{"acts": [act(1), act(2)]}]
        self.talks: list[list] = []
        for patcher in (mock.patch.object(acts, "hand_json", self.hand),
                        mock.patch.object(acts, "abilities", lambda: dict(CAN)),
                        mock.patch.object(acts, "most_usd", lambda: 20.0),
                        mock.patch.dict(os.environ, {"TEENY_STATE": tmp.name, "TEENY_SECRETS": tmp.name})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def hand(self, name, *argv):
        self.calls.append((name, *argv))
        return {"stories": self.stories} if name == "trend" else {"musings": self.said}

    def ask(self, model, system, messages):
        self.talks.append(copy.deepcopy(messages))
        got = self.answers.pop(0)
        return got if isinstance(got, str) else json.dumps(got)

    def run_main(self, *argv) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(random, "shuffle"), mock.patch.object(random.Random, "shuffle"):
            code = acts.main(["--n", "2", *argv], self.ask)
        return code, out.getvalue(), err.getvalue()

    def test_a_run_reads_wants_and_writes_down_and_does_nothing(self):
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn(URGES[0][:60], out)
        self.assertIn("nothing here has been done", out)
        self.assertIn("free, a day. proof: the post", out)
        self.assertEqual({c[0] for c in self.calls}, {"trend", "musings"})
        kept = json.loads(next((self.state / "musings_acts").glob("*.json")).read_text())
        self.assertEqual([a["title"] for a in kept["acts"]], ["act 1", "act 2"])

    def test_the_news_is_one_topic_in_turn_and_never_a_death(self):
        self.assertEqual(acts.world([]), ["A robot passes.", "Cup noodles win.", "Another robot passes."])

    def test_a_story_i_am_given_replaces_the_news(self):
        self.run_main("--about", "the moon is late")
        self.assertNotIn("trend", {c[0] for c in self.calls})
        self.assertTrue(any("the moon is late" in c[1] for c in self.calls))

    def test_what_is_wrong_goes_back_and_is_put_right(self):
        self.answers = ["no json", {"acts": [act(1), act(2, cost_usd=900)]}, {"acts": [act(1), act(2)]}]
        self.assertEqual(self.run_main()[0], 0)
        self.assertIn("cost_usd", self.talks[2][-1]["content"])

    def test_a_third_wrong_answer_ends_the_run_and_keeps_nothing(self):
        self.answers = [{"acts": []}] * 3
        code, out, err = self.run_main()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("could not work the urges out", err)
        self.assertEqual(list((self.state / "musings_acts").glob("*.json")), [])

    def test_the_next_run_is_shown_the_last_ones_acts(self):
        self.answers *= 2
        self.run_main()
        self.run_main()
        self.assertNotIn("nothing like these again", self.talks[0][0]["content"])
        self.assertIn("act 1: a thing happens.", self.talks[1][0]["content"])

    def test_a_sexual_line_with_a_child_in_it_reaches_nobody(self):
        bad = "i want to write an erotic story about a teenage boy and the vending machine he met"
        self.said = [bad, *URGES]
        self.run_main()
        self.assertNotIn(bad, self.talks[0][0]["content"])
        self.assertNotIn(bad, next((self.state / "musings_acts").glob("*.json")).read_text())

    def test_a_silent_raw_voice_ends_the_run_before_deepseek_is_paid(self):
        self.said = []
        code, _, err = self.run_main()
        self.assertEqual((code, self.talks), (1, []))
        self.assertIn("said nothing", err)


class ProviderTest(unittest.TestCase):
    def test_a_thinking_model_is_given_room_to_think(self):
        # At 8,000 tokens DeepSeek spent them all thinking and answered "" (2026-12-23).
        with mock.patch.object(backroom, "_post", return_value={"choices": [{"message": {"content": "ok"}}]}) as post:
            env = {"LADDER_URL": "http://ladder.test/v1", "LADDER_API_KEY": "k"}
            backroom.provider(env, Path("/nonexistent/teeny.env"), acts.MAX_TOKENS, acts.ANSWER_SECS)("m", "s", [])
            backroom.provider(env, Path("/nonexistent/teeny.env"))("m", "s", [])
        self.assertEqual([c.args[2]["max_tokens"] for c in post.call_args_list], [48_000, 8_000])
        self.assertEqual([c.args[3] for c in post.call_args_list], [600, 300])


if __name__ == "__main__":
    unittest.main()
