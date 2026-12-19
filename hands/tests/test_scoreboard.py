"""bin/lib/scoreboard.py: I promise my scoreboard never stops a beat or a
dream, so a part that comes back torn is left out or says so, not raised
through the rendering."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1].parent
spec = importlib.util.spec_from_file_location("scoreboard", REPO / "bin" / "lib" / "scoreboard.py")
scoreboard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoreboard)  # type: ignore[union-attr]


class TornPartTest(unittest.TestCase):
    def test_a_torn_experiment_is_left_out_of_the_block(self):
        with mock.patch.object(scoreboard, "_board", return_value={"lines": ["board line"]}), \
                mock.patch.object(scoreboard, "_open", return_value=[{"id": 1}]), \
                mock.patch.object(scoreboard, "_lessons", return_value=[]):
            lines = scoreboard.block()
        self.assertIn("board line", lines)
        self.assertNotIn("Open experiments:", lines)

    def test_board_lines_that_are_not_a_list_are_not_read_letter_by_letter(self):
        with mock.patch.object(scoreboard, "_board", return_value={"lines": "abc"}), \
                mock.patch.object(scoreboard, "_open", return_value=[]), \
                mock.patch.object(scoreboard, "_lessons", return_value=[]):
            lines = scoreboard.block()
        self.assertNotIn("a", lines)
        self.assertIn("Open experiments: none. Propose one with `propose_experiment`.", lines)

    def test_a_torn_board_and_experiment_say_so_in_the_dream(self):
        board = {"lines": [], "x": None, "audience": [{"metric": "followers"}]}
        with mock.patch.object(scoreboard, "_board", return_value=board), \
                mock.patch.object(scoreboard, "_open", return_value=[{"id": 1}]), \
                mock.patch.object(scoreboard, "_lessons", return_value=[]), \
                mock.patch.object(scoreboard, "_moltbook_formats", return_value=None), \
                mock.patch.object(scoreboard, "_x_formats", return_value=[]), \
                mock.patch.object(scoreboard, "balances", return_value=[]):
            sections = scoreboard.sections(score=False)
        self.assertTrue(any("could not be read just now" in section for section in sections))

    def test_a_torn_evm_network_and_a_nonfinite_rail_do_not_raise(self):
        wallet = {"sol": {"display": "1"}, "evm": {"networks": {
            "base": "torn", "main": {"eth": {"display": "2"}}}}}
        with mock.patch.object(scoreboard, "_run_hand",
                               side_effect=[wallet, {"base_usdc": float("inf")}]):
            lines = scoreboard.balances()
        self.assertIn("wallet on Solana: SOL 1", lines)
        self.assertIn("wallet on main: ETH 2", lines)
        self.assertIn("x402 rail: could not be read just now; say nothing about it", lines)


if __name__ == "__main__":
    unittest.main()
