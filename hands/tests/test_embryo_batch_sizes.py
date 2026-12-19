"""A batch size of zero or less is refused before any training.

train.py read BS and CHAT_BS with a bare int(). BS=0 made stage 1 stack
an empty book batch, and a negative BS made its randint refuse the size.
CHAT_BS=0 was worse: stage 1 trained and saved its state, then stage 2's
first chat batch padded an empty list and crashed on max(), so every
resumed wake crashed the same way after the reading was already done.
A batch holds at least one row, so both sizes are refused up front,
naming the knob, while every positive size trains exactly as before.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EMBRYO = REPO / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))

import clean  # noqa: E402


class BatchSizes(unittest.TestCase):
    def test_positive_batches_fit(self):
        self.assertTrue(clean.batches_fit(8, 16))
        self.assertTrue(clean.batches_fit(1, 1))
        self.assertTrue(clean.batches_fit(4, 2))

    def test_an_empty_or_negative_book_batch_does_not_fit(self):
        self.assertFalse(clean.batches_fit(0, 16))
        self.assertFalse(clean.batches_fit(-2, 16))

    def test_an_empty_or_negative_chat_batch_does_not_fit(self):
        self.assertFalse(clean.batches_fit(8, 0))
        self.assertFalse(clean.batches_fit(8, -1))
        # CHAT_BS defaults to twice BS, so BS=0 empties both at once
        self.assertFalse(clean.batches_fit(0, 0))

    def test_the_trainer_refuses_before_building_the_model(self):
        source = (EMBRYO / "train.py").read_text(encoding="utf-8")
        self.assertIn("if not batches_fit(BS, CHAT_BS):", source)
        self.assertLess(source.index("if not batches_fit(BS, CHAT_BS):"),
                        source.index("model = AutoModelForCausalLM"))


if __name__ == "__main__":
    unittest.main()
