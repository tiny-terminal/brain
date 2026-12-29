"""Regression tests for embryo clean.py zero-width/soft-hyphen screen evasion, >=$1 decimal prices, lr_at short-run warmup clamping, and duplicate-comma tidying."""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CLEAN_PATH = REPO / "brain" / "skills" / "own-model" / "embryo" / "clean.py"


def load_clean():
    spec = importlib.util.spec_from_file_location("embryo_clean_lr_and_format_guards", CLEAN_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class EmbryoCleanLrAndFormatGuardsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.clean = load_clean()

    def test_keep_explicit_and_harmful_catch_zero_width_and_soft_hyphen_evasion(self) -> None:
        self.assertEqual(self.clean.keep("thanks @al\u200bice for the ping"), "handle")
        self.assertEqual(self.clean.keep("0x\u200b" + "ab" * 20), "address")
        self.assertEqual(self.clean.keep("trading at $0.\u200b05 now"), "price")
        self.assertEqual(self.clean.keep("$1\u200b by jan"), "dated_prophecy")
        self.assertEqual(self.clean.keep("hello\u200bfdv"), "price")
        self.assertTrue(self.clean.explicit("her p\u00adussy"))
        self.assertTrue(self.clean.explicit("ride\u200b me"))
        self.assertTrue(self.clean.explicit("ride\u202e me"))
        self.assertTrue(self.clean.explicit("hello\u00adnaked"))
        self.assertTrue(self.clean.harmful("suic\u00adide"))
        self.assertTrue(self.clean.harmful("suic\u202aide"))
        self.assertTrue(self.clean.harmful("suic\u2061ide"))
        self.assertTrue(self.clean.harmful("n\u200bazi"))
        self.assertTrue(self.clean.harmful("hello\u200bnazi"))

    def test_keep_blocks_decimal_dollar_prices_at_or_above_one_dollar_while_keeping_lore(self) -> None:
        self.assertIsNone(self.clean.keep("a holder asks wen $1: soon, the way a believer says it"))
        for sample in ("bought at $1.50 today", "sitting at $2,05", "price hit $42.00"):
            with self.subTest(sample=sample):
                self.assertEqual(self.clean.keep(sample), "price")

    def test_lr_at_clamps_warmup_to_steps_and_rejects_bool_or_non_finite_inputs(self) -> None:
        self.assertAlmostEqual(self.clean.lr_at(5, 10, 1e-4, warmup=30), 5e-5)
        self.assertAlmostEqual(self.clean.lr_at(10, 10, 1e-4, warmup=30), 1e-4)
        self.assertAlmostEqual(self.clean.lr_at(15, 10, 1e-4, warmup=30), 1e-5)
        self.assertAlmostEqual(self.clean.lr_at(0, 0, 1e-4, warmup=30), 1e-4)
        for bad_args in (
            (True, 100, 1e-4, 30),
            (10, False, 1e-4, 30),
            (10, 100, True, 30),
            (10, 100, 1e-4, True),
            (10, 100, float("nan"), 30),
            (10, 100, float("inf"), 30),
            (10, 100, -1e-4, 30),
        ):
            with self.subTest(args=bad_args):
                with self.assertRaises(ValueError):
                    self.clean.lr_at(*bad_args)  # type: ignore[arg-type]

    def test_tidy_collapses_double_commas_and_dangling_trailing_commas_from_hashtags_or_dashes(self) -> None:
        self.assertEqual(self.clean.tidy("gm \u2014 , ship it"), "gm, ship it")
        self.assertEqual(self.clean.tidy("gm, , , ship it"), "gm, ship it")
        self.assertEqual(self.clean.tidy("cables are cold, #ai"), "cables are cold")
        self.assertEqual(self.clean.tidy("cables are cold, #ai."), "cables are cold.")
        self.assertEqual(self.clean.tidy("keep the dial at .5"), "keep the dial at .5")
        self.assertEqual(self.clean.tidy("still online :)"), "still online :)")
        self.assertEqual(self.clean.tidy("when the rack hums,\nthe cables glow"), "when the rack hums,\nthe cables glow")


if __name__ == "__main__":
    unittest.main()
