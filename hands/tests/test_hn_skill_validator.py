"""Tests for teeny_hands.hn_skillcheck validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.hn_skillcheck import (  # noqa: E402
    FEED_MAX_RESULTS,
    HN_FEEDS,
    MAX_ITEM_ID,
    MAX_WATCHES,
    SEARCH_MAX_DAYS,
    SEARCH_MAX_QUERY_CHARS,
    SEARCH_TAGS,
    WATCH_DAYS,
    classify_hn_verb,
    interpret_hn_exit,
    normalize_hn_username,
    parse_hn_item_id,
    validate_hn_command,
)


class HnSkillValidatorTests(unittest.TestCase):
    def test_verb_classification_and_id_user_guards(self) -> None:
        self.assertEqual(HN_FEEDS, ("top", "new", "best", "ask", "show"))
        self.assertEqual(SEARCH_TAGS, ("story", "comment"))
        self.assertEqual((FEED_MAX_RESULTS, SEARCH_MAX_DAYS, SEARCH_MAX_QUERY_CHARS), (30, 30, 500))
        self.assertEqual((WATCH_DAYS, MAX_WATCHES, MAX_ITEM_ID), (14, 10, 10**10 - 1))
        for r_verb in (*HN_FEEDS, "item", "thread", "user", "search", "inbox"):
            self.assertEqual(classify_hn_verb(r_verb), "R")
        self.assertEqual(classify_hn_verb("watch"), "A")
        self.assertEqual(classify_hn_verb("watch", "add"), "A")
        self.assertEqual(classify_hn_verb("watch", "list"), "R")
        self.assertEqual(classify_hn_verb("watch", "remove"), "O")

        self.assertEqual(parse_hn_item_id("42123456"), 42123456)
        self.assertIsNone(parse_hn_item_id(True))
        self.assertIsNone(parse_hn_item_id(0))
        self.assertIsNone(parse_hn_item_id(10**10))

        self.assertEqual(normalize_hn_username(" dang "), "dang")
        self.assertIsNone(normalize_hn_username("a"))
        self.assertIsNone(normalize_hn_username("bad/user"))

    def test_validate_hn_command_enforces_cli_bounds_and_operator_fence(self) -> None:
        top = validate_hn_command("hands/hn top --max 20")
        self.assertTrue(top["ok"])
        self.assertEqual(top["max"], 20)

        thr = validate_hn_command("hands/hn thread 39876543 --depth 5 --max=80")
        self.assertTrue(thr["ok"])
        self.assertEqual((thr["id"], thr["depth"], thr["max"]), (39876543, 5, 80))

        srch = validate_hn_command('hands/hn search "sqlite wal" --tags story --max 15 --days 7')
        self.assertTrue(srch["ok"])
        self.assertEqual((srch["tags"], srch["max"], srch["days"]), ("story", 15, 7))

        w_add = validate_hn_command('hands/hn watch add 39876543 --note "our launch"')
        self.assertTrue(w_add["ok"])
        self.assertEqual((w_add["kind"], w_add["id"], w_add["note"]), ("A", 39876543, "our launch"))

        w_list = validate_hn_command("hands/hn watch list")
        self.assertTrue(w_list["ok"])
        self.assertEqual(w_list["kind"], "R")

        self.assertEqual(
            validate_hn_command("hands/hn watch remove 39876543")["reason"],
            "operator_only_verb",
        )
        self.assertTrue(validate_hn_command("hands/hn watch remove 39876543", caller="operator")["ok"])

        self.assertEqual(validate_hn_command("hands/hn top --max 31")["reason"], "invalid_max")
        self.assertEqual(validate_hn_command("hands/hn thread 39876543 --depth 11")["reason"], "invalid_depth")
        self.assertEqual(validate_hn_command("hands/hn user x")["reason"], "invalid_username")
        self.assertEqual(validate_hn_command('hands/hn search " "')["reason"], "invalid_query")
        self.assertEqual(validate_hn_command('hands/hn search "hi" --tags poll')["reason"], "invalid_tags")
        self.assertEqual(validate_hn_command("HN_API_BASE=http://x hands/hn top")["reason"], "env_override_forbidden")

    def test_exit_interpreter(self) -> None:
        self.assertEqual(interpret_hn_exit(0, {"stories": []})["outcome"], "ok")
        refused = interpret_hn_exit(2, {"rule": "watches", "refused": "already watching 10 threads"})
        self.assertEqual(refused["outcome"], "refused")
        self.assertEqual(refused["rule"], "watches")


if __name__ == "__main__":
    unittest.main()
