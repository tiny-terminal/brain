"""Regression tests for brain/skills/own-model/embryo/train.py helpers and loop logic."""
from __future__ import annotations

import importlib.util
import math
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EMBRYO = REPO / "brain" / "skills" / "own-model" / "embryo"


def _load_train():
    if str(EMBRYO) not in sys.path:
        sys.path.insert(0, str(EMBRYO))
    spec = importlib.util.spec_from_file_location("embryo_train_edge", EMBRYO / "train.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class EmbryoTrainEdgeTest(unittest.TestCase):
    def test_unfrozen_layers_handles_zero_and_refuses_negative(self):
        train = _load_train()
        layers = ["L0", "L1", "L2", "L3"]
        self.assertEqual(train.unfrozen_layers(layers, 0), [])
        self.assertEqual(train.unfrozen_layers(layers, 2), ["L2", "L3"])
        self.assertEqual(train.unfrozen_layers(layers, 10), layers)
        with self.assertRaises(ValueError):
            train.unfrozen_layers(layers, -1)

    def test_row_weight_clamps_negative_likes_and_guards_bool(self):
        train = _load_train()
        self.assertEqual(train.row_weight({"likes": -5}), 1.0)
        self.assertEqual(train.row_weight({"likes": -5, "spicy": True}), 2.0)
        self.assertEqual(train.row_weight({"likes": True}), 1.0)
        self.assertEqual(train.row_weight({"likes": ""}), 1.0)
        self.assertEqual(train.row_weight({"likes": None}), 1.0)
        self.assertAlmostEqual(train.row_weight({"likes": 3, "spicy": False}), 2.0)

    def test_parse_chat_lines_skips_blank_lines_and_strips_bom(self):
        train = _load_train()
        lines = [
            "\ufeff" + '{"task": "post", "prompt": "hi", "response": "the rack is warm today"}\n',
            "\n",
            "   \n",
            '{"task": "post", "prompt": "hi", "response": "thanks @someone for the cake"}\n',
        ]
        rows, dropped = train.parse_chat_lines(lines)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["response"], "the rack is warm today")
        self.assertEqual(dropped, 1)

    def test_book_window_max_start_refuses_short_corpora(self):
        train = _load_train()
        self.assertEqual(train.book_window_max_start(100, 16), 83)
        for length, seq in ((0, 512), (512, 512), (513, 512), (100, 0)):
            with self.assertRaises(ValueError):
                train.book_window_max_start(length, seq)

    def test_should_eval_step_triggers_on_final_step_even_when_not_multiple_of_50(self):
        train = _load_train()
        self.assertTrue(train.should_eval_step(25, 25))
        self.assertTrue(train.should_eval_step(50, 120))
        self.assertTrue(train.should_eval_step(120, 120))
        self.assertFalse(train.should_eval_step(24, 25))
        src = (EMBRYO / "train.py").read_text(encoding="utf-8")
        # Both stage 1 and stage 2 must evaluate on their final step.
        self.assertIn("should_eval_step(st[\"step\"], STEPS1)", src)
        self.assertIn("should_eval_step(st[\"step\"], STEPS2)", src)

    def test_safe_mean_loss_avoids_zero_division(self):
        train = _load_train()
        self.assertTrue(math.isnan(train.safe_mean_loss(0.0, 0.0)))
        self.assertEqual(train.safe_mean_loss(10.0, 4.0), 2.5)



    def test_resume_weights_match_rejects_mismatched_unfrozen_zero_checkpoint(self):
        train = _load_train()
        expected = ["model.norm.weight"]
        self.assertTrue(train.resume_weights_match({"model.norm.weight": 1}, expected))
        self.assertFalse(train.resume_weights_match({"model.layers.0.weight": 1, "model.norm.weight": 1}, expected))
        self.assertFalse(train.resume_weights_match(None, expected))

    def test_eval_runs_before_out_of_time_pause_and_no_list_concat_in_max_id(self):
        src = (EMBRYO / "train.py").read_text(encoding="utf-8")
        self.assertNotIn("train_ids + hold_ids", src)
        s2 = src.split("# ---- stage 2:", 1)[1]
        self.assertLess(s2.index('should_eval_step(st["step"], STEPS2)'), s2.index("stop_for_now(opt)"))
        self.assertIn("if out_of_time():", s2)
        self.assertIn('if st["step"] < STEPS2:', s2)


if __name__ == "__main__":
    unittest.main()
