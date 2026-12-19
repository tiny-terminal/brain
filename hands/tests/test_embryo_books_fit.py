"""A books folder too small for one SEQ window is refused before training.

Stage 1 draws book windows with randint(0, len(books) - SEQ - 1) and
evaluates on starts from linspace(0, len(books_hold) - SEQ - 1). An
empty BOOKS folder (or one small book, whose 5% holdout is under SEQ)
makes the randint bound non-positive and the eval starts negative, so
the run crashed in eval_books/book_batch only after the tokenizer and
model were built -- and a resumed run crashed the same way every wake.
The run refuses the dataset up front instead, naming the counts.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EMBRYO = REPO / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))

import clean  # noqa: E402


class BooksFit(unittest.TestCase):
    def test_empty_or_tiny_books_do_not_fit(self):
        self.assertFalse(clean.books_fit(0, 0, 512))
        # one 10k-token book: train side fits, its 5% holdout does not
        self.assertFalse(clean.books_fit(9501, 501, 512))
        # holdout of exactly SEQ still gives a negative last eval start
        self.assertFalse(clean.books_fit(100000, 512, 512))
        # train of exactly SEQ + 1 gives randint a bound of zero
        self.assertFalse(clean.books_fit(513, 100000, 512))
        self.assertFalse(clean.books_fit(100000, 100000, 0))
        self.assertFalse(clean.books_fit(100000, 100000, -1))

    def test_books_that_hold_a_window_fit(self):
        self.assertTrue(clean.books_fit(514, 513, 512))
        self.assertTrue(clean.books_fit(100000, 5000, 512))
        # lowering SEQ is the remedy the refusal names, and it works
        self.assertTrue(clean.books_fit(9501, 501, 256))

    def test_the_trainer_refuses_before_building_the_model(self):
        source = (EMBRYO / "train.py").read_text(encoding="utf-8")
        self.assertIn("if not books_fit(len(books), len(books_hold), SEQ):", source)
        self.assertLess(source.index("if not books_fit(len(books), len(books_hold), SEQ):"),
                        source.index("model = AutoModelForCausalLM"))


if __name__ == "__main__":
    unittest.main()
