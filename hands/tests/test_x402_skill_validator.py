"""Tests for teeny_hands.x402_skillcheck reference validator."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.x402_skillcheck import (  # noqa: E402
    ALLOWED_FLAGS,
    check_mind_x402_fence,
    classify_x402_subcommand,
    validate_contents_urls,
    validate_x402_search_options,
)


class X402SkillValidatorTests(unittest.TestCase):
    def test_classify_subcommands_distinguishes_fund_and_fund_status(self):
        self.assertIn("--scrape", ALLOWED_FLAGS)
        self.assertEqual(classify_x402_subcommand(["fund"]), "J")
        self.assertEqual(classify_x402_subcommand(["fund", "status"]), "R")
        self.assertEqual(classify_x402_subcommand(["log", "--max", "5"]), "R")
        self.assertEqual(classify_x402_subcommand(["search", "solana"]), "A")
        self.assertEqual(classify_x402_subcommand(["contents", "https://example.com"]), "A")
        self.assertEqual(classify_x402_subcommand(["crawl", "agents"]), "A")
        with self.assertRaises(ValueError):
            classify_x402_subcommand(["bridge"])

    def test_mind_x402_fence_blocks_direct_chained_and_env_prefixed_calls(self):
        res = check_mind_x402_fence("hands/x402 search 'exa query'")
        self.assertFalse(res["allowed"])
        self.assertEqual(res["reason"], "exec_fence_blocked")

        env_res = check_mind_x402_fence("DRY_RUN=1 hands/x402 fund status")
        self.assertFalse(env_res["allowed"])
        self.assertEqual(env_res["reason"], "env_prefix_forbidden")

        pipe_res = check_mind_x402_fence("true; /app/hands/x402 log --max 3")
        self.assertFalse(pipe_res["allowed"])
        self.assertEqual(pipe_res["reason"], "exec_fence_blocked")

        safe = check_mind_x402_fence("hands/firsts due")
        self.assertTrue(safe["allowed"])

    def test_validate_search_options_and_contents_url_bounds(self):
        self.assertTrue(validate_x402_search_options("teeny", n=5, search_type="deep", contents="summary")["ok"])
        bad_opt = validate_x402_search_options(" ", n=True, search_type="turbo", contents="raw")
        self.assertFalse(bad_opt["ok"])
        self.assertEqual(
            bad_opt["errors"],
            ["empty_query", "invalid_n", "invalid_search_type", "invalid_contents_mode"],
        )

        self.assertTrue(validate_contents_urls(["https://tiny.terminal/docs", "http://example.org/a"])["ok"])
        self.assertFalse(validate_contents_urls([])["ok"])
        self.assertFalse(validate_contents_urls([f"https://example.com/{i}" for i in range(11)])["ok"])
        ftp_res = validate_contents_urls(["ftp://example.com/file"])
        self.assertFalse(ftp_res["ok"])
        self.assertIn("non_http_url_0", ftp_res["errors"])


if __name__ == "__main__":
    unittest.main()
