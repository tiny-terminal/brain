"""Safety tests for hands/lib/teeny_hands/guard/review.py."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teeny_hands import hand
from teeny_hands.guard import review


class GuardReviewSafety760Test(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "evals").mkdir()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("DRY_RUN=1\nGUARD_REVIEW=0\n", encoding="utf-8")
        patcher = mock.patch.dict(os.environ, {"TEENY_ROOT": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)
        hand._ENV_CACHE = None
        self.addCleanup(setattr, hand, "_ENV_CACHE", None)

    def test_config_fails_closed_when_toml_has_nan_bool_or_invalid_numbers(self) -> None:
        toml_path = self.root / "evals" / "guard-review.toml"
        for broken in (
            'releasable = ["roast"]\nmax_age_hours = nan\nsample = 0.1\n',
            'releasable = ["roast"]\nmax_age_hours = -2\nsample = 0.1\n',
            'releasable = ["roast"]\nmax_age_hours = 6\nsample = nan\n',
            'releasable = ["roast"]\nmax_age_hours = 6\nsample = 0\n',
            'releasable = ["roast"]\nmax_age_hours = 6\nsample = -0.2\n',
            'releasable = ["roast"]\nmax_age_hours = 6\nsample = 1.5\n',
            'releasable = ["roast"]\nmax_age_hours = true\nsample = 0.1\n',
            'releasable = ["roast"]\nmax_age_hours = "six"\nsample = 0.1\n',
            'releasable = "roast"\nmax_age_hours = 6\nsample = 0.1\n',
        ):
            toml_path.write_text(broken, encoding="utf-8")
            with self.subTest(broken=broken):
                cfg = review.config(self.root)
                self.assertEqual(cfg["releasable"], ())

        toml_path.write_text('releasable = ["roast", "violence"]\nmax_age_hours = 4\nsample = 0.25\n', encoding="utf-8")
        good = review.config(self.root)
        self.assertEqual(good, {"releasable": ("roast",), "sample": 0.25, "max_age_hours": 4.0})

    def test_eligible_prevents_nan_age_bypass_and_handles_non_mapping_context(self) -> None:
        hold_base = {
            "status": "pending",
            "kind": "draft",
            "direction": "outbound",
            "category": "roast",
            "text": "what a clown show",
            "context": {"surface": "x"},
            "at": "2020-01-01T00:00:00Z",
        }
        # Ancient hold with NaN max_age_hours must NOT bypass the age check
        nan_cfg = {"releasable": ("roast",), "sample": 0.1, "max_age_hours": float("nan")}
        self.assertEqual(review.eligible(hold_base, nan_cfg, {"x": lambda *_: None}, 1_800_000_000.0), "too old")

        # Non-mapping context (e.g. list or string) must not raise AttributeError
        for bad_ctx in (["x"], "x", 123):
            bad_hold = {**hold_base, "context": bad_ctx}
            self.assertEqual(
                review.eligible(bad_hold, {"releasable": ("roast",), "max_age_hours": 6.0}, {"x": lambda *_: None}, 1_800_000_000.0),
                "nothing publishes it",
            )

    def test_run_and_listing_reject_bool_non_positive_and_overflowing_limits(self) -> None:
        for bad_limit in (True, False, 0, -5, 10_001, 1 << 64, "10"):
            with self.subTest(limit=bad_limit):
                with self.assertRaises(hand.HandError):
                    review.run(limit=bad_limit)  # type: ignore[arg-type]
                with self.assertRaises(hand.HandError):
                    review.listing(limit=bad_limit)  # type: ignore[arg-type]
        self.assertEqual(review.listing(limit=5), [])


if __name__ == "__main__":
    unittest.main()
