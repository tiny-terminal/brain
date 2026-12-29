"""Tests for teeny_hands.chart_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.chart_skillcheck import (  # noqa: E402
    MAX_CANDLE_DAYS,
    SOURCE_FLAGS,
    SOURCE_VERBS,
    classify_chart_verb,
    interpret_chart_exit,
    validate_chart_command,
)


class ChartSkillValidatorTests(unittest.TestCase):
    def test_verb_classifier_and_metadata(self):
        self.assertEqual(MAX_CANDLE_DAYS, 365)
        self.assertEqual(SOURCE_VERBS, ("read",))
        self.assertEqual(SOURCE_FLAGS, ("--coin", "--days"))
        self.assertEqual(classify_chart_verb("read"), "A")
        self.assertEqual(classify_chart_verb("read", verified_read_only=True), "R")
        with self.assertRaises(ValueError):
            classify_chart_verb("write")

    def test_validate_chart_command_checks_coin_days_and_shell_safety(self):
        res = validate_chart_command("hands/chart read --coin TINY --days 30")
        self.assertTrue(res["ok"])
        self.assertEqual(res["coin"], "TINY")
        self.assertEqual(res["days"], 30)

        self.assertEqual(validate_chart_command("hands/chart read --coin 'bad;coin'")["reason"], "invalid_coin_symbol")
        self.assertEqual(validate_chart_command("hands/chart read --days 0")["reason"], "invalid_days_window")
        self.assertEqual(validate_chart_command("hands/chart read --days 400")["reason"], "invalid_days_window")
        self.assertEqual(validate_chart_command("DRY_RUN=0 hands/chart read")["reason"], "env_override_forbidden")
        self.assertEqual(validate_chart_command("hands/chart read && ls")["reason"], "chained_command_forbidden")

    def test_interpret_chart_exit_counts_candles_and_refusals(self):
        ok = interpret_chart_exit(0, {"candles": [{"t": 1}, {"t": 2}]})
        self.assertEqual(ok["outcome"], "ok")
        self.assertEqual(ok["candle_count"], 2)

        refused = interpret_chart_exit(2, {"rule": "rate_limit", "refused": "too many requests"})
        self.assertEqual(refused["outcome"], "refused")
        self.assertEqual(refused["reason"], "too many requests")
        with self.assertRaises(TypeError):
            interpret_chart_exit(True)


if __name__ == "__main__":
    unittest.main()
