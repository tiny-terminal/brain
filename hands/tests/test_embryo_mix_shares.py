"""MIX shares I write as whole numbers are shares, not a crash.

train.py built the task probabilities with
``np.array([MIX.get(t, 0.02) for t in tasks]); task_p /= task_p.sum()``.
When MIX named every task with an integer share the array was int64 and
the in-place divide crashed; when the shares summed to zero, or held a
negative or NaN, the NaNs passed silently and only crashed inside
chat_batch in stage 2, after stage 1 had already trained -- and the
fingerprint includes MIX, so fixing MIX then refused the resume.
"""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EMBRYO = REPO / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))

import clean  # noqa: E402

TASKS = ["post", "reply", "rewrite"]


class MixShares(unittest.TestCase):
    def test_integer_shares_normalise(self):
        shares = clean.task_shares({"rewrite": 2, "post": 1, "reply": 1}, TASKS)
        self.assertEqual(shares, [0.25, 0.25, 0.5])

    def test_a_zero_share_excludes_only_that_task(self):
        shares = clean.task_shares({"rewrite": 3, "post": 0, "reply": 1}, TASKS)
        self.assertEqual(shares, [0.0, 0.25, 0.75])

    def test_an_unmentioned_task_keeps_its_small_default(self):
        shares = clean.task_shares({"rewrite": 0.96}, TASKS)
        self.assertEqual(shares, [0.02, 0.02, 0.96])

    def test_shares_that_cannot_sample_are_refused(self):
        for mix in (
            {"rewrite": 0, "post": 0, "reply": 0},
            {"rewrite": -1, "post": 2},
            {"rewrite": math.nan},
            {"rewrite": math.inf},
            {"rewrite": "2"},
            {"rewrite": True},
            {"rewrite": None},
            ["rewrite", "post"],
            "rewrite",
        ):
            self.assertIsNone(clean.task_shares(mix, TASKS), mix)

    def test_huge_shares_do_not_overflow(self):
        # A share too large for a float is refused, not an OverflowError
        # escaping past the MIX diagnostic; two huge finite shares are
        # still equal shares, not a zero distribution from an inf total.
        self.assertIsNone(clean.task_shares({"rewrite": 10 ** 309}, TASKS))
        shares = clean.task_shares({"post": 1e308, "rewrite": 1e308, "reply": 0}, TASKS)
        self.assertEqual(shares, [0.5, 0.0, 0.5])

    def test_a_falsey_non_object_mix_is_not_the_default(self):
        default = {"rewrite": 1}
        for mix in (None, False, 0, [], ""):
            parsed = clean.mix_or_default(mix, default)
            self.assertIsNone(clean.task_shares(parsed, TASKS), mix)
        self.assertEqual(clean.mix_or_default({}, default), default)

    def test_train_refuses_before_the_model_is_built(self):
        source = (EMBRYO / "train.py").read_text()
        self.assertIn("task_shares(MIX, tasks)", source)
        self.assertLess(source.index("task_shares(MIX, tasks)"),
                        source.index("AutoModelForCausalLM.from_pretrained"))


if __name__ == "__main__":
    unittest.main()
