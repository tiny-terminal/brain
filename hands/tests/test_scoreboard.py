"""The scoreboard in front of Teeny (bin/lib/scoreboard.py): a torn row or
part is left out, so a beat or a dream never fails over its scoreboard."""

import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))

import scoreboard  # noqa: E402

GOOD_EXPERIMENT = {"id": 1, "surface": "x", "format": "take", "metric": "result", "n": 0,
                   "posts": 2, "deadline": "2026-09-20", "hypothesis": "takes beat gm"}
GOOD_LESSON = {"id": 2, "surface": "x", "format": "take", "verdict": "kept",
               "concluded": "2026-09-14", "lesson": "takes beat gm"}


class TornRows(unittest.TestCase):
    def test_block_keeps_the_good_rows_beside_torn_ones(self):
        with mock.patch.object(scoreboard, "_board", return_value={"lines": 123}), \
                mock.patch.object(scoreboard, "_open", return_value=[{"id": 9}, "junk", GOOD_EXPERIMENT]), \
                mock.patch.object(scoreboard, "_lessons", return_value=[None, GOOD_LESSON]):
            text = "\n".join(scoreboard.block())
        self.assertIn("#1 x `take` (result): 0 of 2 posts measured", text)
        self.assertIn("#2 x `take` kept (2026-09-14): takes beat gm", text)

    def test_sections_keep_the_good_parts_beside_torn_ones(self):
        board = {"lines": ["board line"], "x": [], "moltbook": {"formats": [{"format": "take"}]},
                 "audience": [{"metric": "followers"}, "junk",
                              {"metric": "followers", "value": 10, "date": "2026-09-14"}]}
        with mock.patch.object(scoreboard, "_board", return_value=board), \
                mock.patch.object(scoreboard, "_open", return_value=[{"id": 9}, GOOD_EXPERIMENT]), \
                mock.patch.object(scoreboard, "_lessons", return_value="junk"), \
                mock.patch.object(scoreboard, "_moltbook_formats", return_value=None), \
                mock.patch.object(scoreboard, "_x_formats", return_value=123), \
                mock.patch.object(scoreboard, "balances", return_value=["wallet: unread"]):
            text = "\n".join(scoreboard.sections(score=False))
        self.assertIn("board line", text)
        self.assertIn("#1 x `take`", text)
        self.assertIn("followers: 10 (as of 2026-09-14)", text)
        self.assertIn("wallet: unread", text)
        # Torn format/audience rows are left out, not rendered as None
        # facts; lessons that came back unreadable are not "- none".
        self.assertNotIn("None", text)
        self.assertIn("could not be read", text)
        x_section = text.split("## x: what worked and what flopped", 1)[1].split("\n## ", 1)[0]
        self.assertIn("- could not be read", x_section)
        self.assertNotIn("- none", x_section)

    def test_all_torn_experiments_are_not_none(self):
        with mock.patch.object(scoreboard, "_board", return_value={}), \
                mock.patch.object(scoreboard, "_open", return_value=[{"id": 9}]), \
                mock.patch.object(scoreboard, "_lessons", return_value=[]):
            text = "\n".join(scoreboard.block())
        self.assertIn("Open experiments: could not be read.", text)
        self.assertNotIn("Open experiments: none", text)
        with mock.patch.object(scoreboard, "_board", return_value=None), \
                mock.patch.object(scoreboard, "_open", return_value=[]), \
                mock.patch.object(scoreboard, "_lessons", return_value=[]), \
                mock.patch.object(scoreboard, "_moltbook_formats", return_value=None), \
                mock.patch.object(scoreboard, "_x_formats", return_value=None), \
                mock.patch.object(scoreboard, "balances", return_value=[]):
            text = "\n".join(scoreboard.sections(score=False))
        self.assertIn("- none", text)

    def test_a_summary_list_of_non_strings_is_not_none(self):
        # [123] is a torn summary, not a confirmed empty one: filtering it
        # to [] rendered "- none", the claim _summary exists to prevent.
        self.assertEqual(scoreboard._summary([123]), ["could not be read"])
        self.assertEqual(scoreboard._summary(["good line", None]),
                         ["good line", "could not be read"])
        self.assertEqual(scoreboard._summary([]), [])
        self.assertEqual(scoreboard._summary(["good line"]), ["good line"])

    def test_balances_read_a_torn_evm_shape_as_nothing_held(self):
        answers = [{"sol": {"display": "0.42 SOL"}, "evm": {"networks": {"base": ["junk"], "arb": "junk"}}},
                   {"base_usdc": "3.00"}]
        with mock.patch.object(scoreboard, "_run_hand", side_effect=answers):
            out = scoreboard.balances()
        self.assertEqual(out[0], "wallet on Solana: SOL 0.42 SOL")
        self.assertIn("x402 rail", out[-1])


if __name__ == "__main__":
    unittest.main()
