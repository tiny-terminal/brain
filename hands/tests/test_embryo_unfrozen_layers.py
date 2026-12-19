"""UNFROZEN counts the embryo's last blocks: zero is none, never all of them.

train.py picked the trainable blocks with ``layers[-UNFROZEN:]``. In
Python ``layers[-0:]`` is the whole list, so UNFROZEN=0 -- the setting
that should train only the final norm, the cheapest run there is --
silently unfroze all 32 blocks: the full fine-tune the own-model skill
warns measured 9 GB on a spine with a 16 GB limit shared with the
whole core. A negative count was nearly as bad: UNFROZEN=-1 unfroze
31 blocks instead of being refused.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EMBRYO = REPO / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))

import clean  # noqa: E402

LAYERS = list(range(32))


class UnfrozenLayers(unittest.TestCase):
    def test_zero_unfreezes_no_block(self):
        self.assertEqual(clean.unfrozen_layers(LAYERS, 0), [])

    def test_a_positive_count_unfreezes_that_many_last_blocks(self):
        self.assertEqual(clean.unfrozen_layers(LAYERS, 1), [31])
        self.assertEqual(clean.unfrozen_layers(LAYERS, 12), list(range(20, 32)))

    def test_a_count_past_the_top_unfreezes_every_block(self):
        self.assertEqual(clean.unfrozen_layers(LAYERS, 40), LAYERS)

    def test_a_negative_count_is_refused(self):
        with self.assertRaises(ValueError):
            clean.unfrozen_layers(LAYERS, -1)

    def test_a_checkpoint_from_the_old_zero_selection_does_not_fit(self):
        # Before the fix UNFROZEN=0 trained every block, so its checkpoint
        # holds every block's weights under the same fingerprint a
        # zero-block run computes today (the fingerprint hashes the count,
        # not what the count selects). Resuming it would copy all-block
        # weights into a run that records unfrozen=0. The saved names must
        # be exactly the names this run trains: no more, no fewer.
        trainable = ["model.norm.weight"]
        old_zero = [f"model.layers.{i}.self_attn.q_proj.weight" for i in range(32)] + trainable
        self.assertFalse(clean.checkpoint_fits(old_zero, trainable))
        self.assertTrue(clean.checkpoint_fits(trainable, trainable))
        self.assertFalse(clean.checkpoint_fits([], trainable))

    def test_the_trainer_refuses_a_checkpoint_that_does_not_fit(self):
        source = (EMBRYO / "train.py").read_text(encoding="utf-8")
        # assert on the validation call itself, not the import: deleting
        # this predicate from the resume condition must fail this test
        self.assertIn("not checkpoint_fits(s, names)", source)
        # the refusal happens before any saved weight is copied back
        self.assertLess(source.index("not checkpoint_fits(s, names)"),
                        source.index('restore(st["weights"])'))

    def test_the_trainer_uses_it(self):
        source = (EMBRYO / "train.py").read_text(encoding="utf-8")
        self.assertIn("unfrozen_layers(model.model.layers, UNFROZEN)", source)
        self.assertNotIn("layers[-UNFROZEN:]", source)
        # a negative count is refused before the model is built, not after
        self.assertLess(source.index("if UNFROZEN < 0:"), source.index("model = AutoModelForCausalLM"))


if __name__ == "__main__":
    unittest.main()
