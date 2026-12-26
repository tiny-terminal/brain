"""Safety tests for hands/lib/teeny_hands/moltbook/retell.py."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from teeny_hands import hand
from teeny_hands.moltbook import retell, rules

T0 = 1_789_369_200.0


class MoltbookRetellSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("SAFETY_JUDGE=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_compare_handles_huge_numeric_strings_and_non_string_titles_without_overflow(self) -> None:
        n_small_400 = "1" + "0" * 399
        n_mid_400 = "1" + "0" * 398 + "7"
        n_nine_400 = "9" * 400
        n_401 = "1" + "0" * 400
        n_450 = "9" * 450
        t_a = f"Counts {n_450}, {n_nine_400}, {n_401}, 42, and {n_mid_400} vs {n_small_400}"
        t_b = f"Earlier {n_small_400}, {n_mid_400}, 42, {n_401}, {n_nine_400}, and {n_450}"
        got = retell.compare(t_a, "alpha one two", t_b, "beta three four")
        self.assertTrue(got["retold"])
        self.assertEqual(got["counts"], ["42", n_small_400, n_mid_400, n_nine_400, n_401, n_450])
        non_str = retell.compare(None, "alpha beta gamma", 123, "delta epsilon zeta")  # type: ignore[arg-type]
        self.assertFalse(non_str["retold"])

    def test_ago_and_lately_tolerate_non_finite_or_huge_timestamps(self) -> None:
        self.assertEqual(retell._ago(float("nan")), "1 min ago")
        self.assertEqual(retell._ago(float("-inf")), "1 min ago")
        self.assertEqual(retell._ago(10**400), "1 min ago")
        conn = rules.db()
        try:
            with hand.transaction(conn):
                conn.execute(
                    "INSERT INTO moltbook_posts (at, submolt, title, body, status) VALUES (?, 'general', 'Valid story', 'body', 'verified')",
                    (float("inf"),),
                )
        finally:
            conn.close()
        lines = retell.lately()
        self.assertTrue(any("1 min ago, m/general: Valid story" in ln for ln in lines))


if __name__ == "__main__":
    unittest.main()
