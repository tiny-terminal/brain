"""Safety regression tests for hands/lib/teeny_hands/musings/cli.py."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teeny_hands import hand
from teeny_hands.musings import cli


class MusingsCliSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "secrets").mkdir()
        patcher = mock.patch.dict(os.environ, {"TEENY_ROOT": str(self.root), "TEENY_NOW": "1789369200"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(setattr, hand, "_ENV_CACHE", None)
        (self.root / "secrets" / "teeny.env").write_text(
            "TINKER_API_KEY=tml-FAKEkeyFAKEkeyFAKEkeyFAKEkeyFAKEkey0000\n"
            "TINKER_MUSER=tinker://run-9:train:0/sampler_weights/final\n"
            "MUSINGS_PER_DAY=4\n"
        )
        hand._ENV_CACHE = None

    def test_musings_rejects_negative_bool_and_invalid_bounds_without_corrupting_cap(self) -> None:
        conn = hand.open_db(cli.SCHEMA)
        try:
            conn.execute("INSERT INTO musings (at, asked) VALUES (?, 1)", (hand.now(),))
            conn.commit()
        finally:
            conn.close()

        for bad_n in (-5, 0, True, False, 33, 1.5, "2"):
            with self.subTest(n=bad_n), self.assertRaises(hand.HandError):
                cli.musings("hello", bad_n, 0.9, 100)  # type: ignore[arg-type]

        for bad_temp in (True, False, -0.1, 2.1, 10**400, -(10**400), float("nan"), float("inf"), "0.9"):
            with self.subTest(temp=bad_temp), self.assertRaises(hand.HandError):
                cli.musings("hello", 1, bad_temp, 100)  # type: ignore[arg-type]

        for bad_tokens in (True, False, 0, -10, 2001, 10.5):
            with self.subTest(tokens=bad_tokens), self.assertRaises(hand.HandError):
                cli.musings("hello", 1, 0.9, bad_tokens)  # type: ignore[arg-type]

        with self.assertRaises(hand.HandError):
            cli.musings(None, 1, 0.9, 100)  # type: ignore[arg-type]

        # Saved usage rows remain completely untouched after every rejected call
        check = hand.open_db(cli.SCHEMA)
        try:
            rows = check.execute("SELECT asked FROM musings").fetchall()
        finally:
            check.close()
        self.assertEqual([r[0] for r in rows], [1])

        # Valid integer boundary temperatures (0 and 2) are accepted
        with (
            mock.patch.object(cli.jobs, "complete", return_value="raw thought") as complete_mock,
            mock.patch.object(cli.said, "keep"),
        ):
            got = cli.musings("hello", 1, 2, 100)
        self.assertEqual(got["status"], "ok")
        self.assertEqual(complete_mock.call_args[0][2], 2.0)

    def test_model_validation_rejects_dot_segments_and_unicode_identifiers(self) -> None:
        for bad_model in (
            "tinker://../sampler_weights/final",
            "tinker://run-1/sampler_weights/..",
            "tinker://run-1/sampler_weights/.",
            "tinker://run-١/sampler_weights/final",
            "tinker://run-1/sampler_weights/ﬁnal",
        ):
            (self.root / "secrets" / "teeny.env").write_text(f"TINKER_MUSER={bad_model}\n")
            hand._ENV_CACHE = None
            with self.subTest(model=bad_model), self.assertRaises(hand.Refused) as ctx:
                cli.musings("hello", 1, 0.9, 100)
            self.assertEqual(ctx.exception.detail.get("rule"), "model")

    def test_cli_parsers_reject_unicode_digits_and_underscore_literals(self) -> None:
        p = cli.parser()
        for bad_argv in (
            ["hi", "--n", "١"],
            ["hi", "--n", "1_0"],
            ["hi", "--tokens", "1_00"],
            ["hi", "--temperature", "1_0"],
            ["hi", "--temperature", "nan"],
        ):
            with self.subTest(argv=bad_argv), self.assertRaises(SystemExit):
                p.parse_args(bad_argv)


if __name__ == "__main__":
    unittest.main()
