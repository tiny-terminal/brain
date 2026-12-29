"""Tests for teeny_hands.chan_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.chan_skillcheck import (  # noqa: E402
    DEFAULT_BOARDS,
    MAX_CATALOG_THREADS,
    MAX_SEED_LEN,
    MAX_SPARKS,
    MAX_THREAD_NO,
    MAX_THREAD_POSTS,
    SAFE_BOARDS,
    classify_chan_verb,
    interpret_chan_exit,
    normalize_chan_board,
    parse_chan_thread_no,
    validate_chan_command,
)


class ChanSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_board_guards(self) -> None:
        self.assertEqual(DEFAULT_BOARDS, ("x", "lit", "sci", "tv", "g", "diy"))
        self.assertEqual((MAX_CATALOG_THREADS, MAX_THREAD_POSTS, MAX_SPARKS, MAX_SEED_LEN), (50, 100, 20, 128))
        self.assertEqual(MAX_THREAD_NO, 10**12 - 1)
        self.assertNotIn("pol", SAFE_BOARDS)
        self.assertNotIn("b", SAFE_BOARDS)
        for verb in ("boards", "catalog", "thread", "sparks"):
            self.assertEqual(classify_chan_verb(verb), "R")
        with self.assertRaises(ValueError):
            classify_chan_verb("post")

        self.assertEqual(normalize_chan_board("/X/"), "x")
        self.assertIsNone(normalize_chan_board("pol"))
        self.assertIsNone(normalize_chan_board("//x//"))
        self.assertEqual(parse_chan_thread_no("42100"), 42100)
        self.assertIsNone(parse_chan_thread_no("1000000000000"))

    def test_validate_chan_command_enforces_cli_and_shell_fences(self) -> None:
        self.assertTrue(validate_chan_command("hands/chan boards")["ok"])

        cat = validate_chan_command("hands/chan catalog /lit/ --max 30")
        self.assertTrue(cat["ok"])
        self.assertEqual(cat["board"], "lit")
        self.assertEqual(cat["max"], 30)

        thr = validate_chan_command("hands/chan thread sci 987654 --max=40")
        self.assertTrue(thr["ok"])
        self.assertEqual((thr["board"], thr["no"], thr["max"]), ("sci", 987654, 40))

        sp = validate_chan_command("hands/chan sparks --boards x,sci --max 5 --seed night-849")
        self.assertTrue(sp["ok"])
        self.assertEqual(sp["boards"], ["x", "sci"])
        self.assertEqual(sp["max"], 5)
        self.assertEqual(sp["seed"], "night-849")

        self.assertEqual(validate_chan_command("hands/chan catalog pol")["reason"], "invalid_board")
        self.assertEqual(validate_chan_command("hands/chan catalog x --max 05")["reason"], "invalid_max")
        self.assertEqual(validate_chan_command("hands/chan catalog x --max 51")["reason"], "invalid_max")
        self.assertEqual(validate_chan_command("hands/chan thread x 0")["reason"], "invalid_thread_no")
        self.assertEqual(validate_chan_command("hands/chan sparks --boards x,pol")["reason"], "invalid_boards")
        self.assertEqual(validate_chan_command("hands/chan sparks --boards x,")["reason"], "invalid_boards")
        self.assertEqual(validate_chan_command("hands/chan 'boards '")["reason"], "unknown_verb")
        self.assertEqual(validate_chan_command("CHAN_BOARDS=pol hands/chan boards")["reason"], "env_override_forbidden")
        self.assertEqual(validate_chan_command("hands/chan boards | cat")["reason"], "chained_command_forbidden")

    def test_exit_interpreter(self) -> None:
        ok = interpret_chan_exit(0, {"board": "x", "threads": [], "untrusted": True})
        self.assertEqual(ok["outcome"], "ok")
        self.assertTrue(ok["untrusted"])

        err = interpret_chan_exit(1, {"error": "no thread 9 on /x/"})
        self.assertEqual(err["outcome"], "error")
        self.assertEqual(err["reason"], "no thread 9 on /x/")


if __name__ == "__main__":
    unittest.main()
