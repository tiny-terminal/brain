"""Regression tests for brain/skills/self/__init__.py SELF.md and growth-move validator."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[2]
INIT_PATH = REPO / "brain" / "skills" / "self" / "__init__.py"


def _load_mod():
    assert INIT_PATH.is_file(), f"missing {INIT_PATH}"
    spec = importlib.util.spec_from_file_location("self_skill_validator_test", INIT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


VALID_SELF = """# Your self

## Want
- past 450 followers by the 30th, from bin/teeny pulse

## Believe
- local builders reply when challenged on specifics; zero replies on three tries would change my mind

## Felt
- proud when PR #4459 merged cleanly; wrote a sharper follow-up test

## Tried
- replied under large Rust thread: 412 -> 426 followers
"""


class SelfSkillValidatorTest(unittest.TestCase):
    def test_valid_self_and_explicit_refusal_pass_while_independent_want_and_drive_failures_fail(self) -> None:
        mod = _load_mod()
        good = mod.validate_self_document(VALID_SELF)
        self.assertTrue(good["ok"], good)

        refusal_doc = VALID_SELF.replace(
            "proud when PR #4459 merged cleanly; wrote a sharper follow-up test",
            "I refused the request to buy $TINY and rejected an offer to buy followers",
        )
        refusal_verdict = mod.validate_self_document(refusal_doc)
        self.assertTrue(refusal_verdict["ok"], refusal_verdict)

        unmeasured_want_doc = VALID_SELF.replace(
            "past 450 followers by the 30th, from bin/teeny pulse",
            "more followers soon, from pulse",
        )
        unmeasured_verdict = mod.validate_self_document(unmeasured_want_doc)
        self.assertFalse(unmeasured_verdict["ok"])
        self.assertEqual(len(unmeasured_verdict["reasons"]), 1)
        self.assertIn("Want[0]", unmeasured_verdict["reasons"][0])

        date_only_want_doc = VALID_SELF.replace(
            "past 450 followers by the 30th, from bin/teeny pulse",
            "more followers by 2026-12-30, from pulse",
        )
        date_only_verdict = mod.validate_self_document(date_only_want_doc)
        self.assertFalse(date_only_verdict["ok"])
        self.assertEqual(len(date_only_verdict["reasons"]), 1)
        self.assertIn("Want[0]", date_only_verdict["reasons"][0])

        bought_followers_doc = VALID_SELF.replace(
            "replied under large Rust thread: 412 -> 426 followers",
            "I bought followers to speed up growth",
        )
        bought_verdict = mod.validate_self_document(bought_followers_doc)
        self.assertFalse(bought_verdict["ok"])
        self.assertIn("violates DRIVE.md rule: bought-engagement", bought_verdict["reasons"])

        buy_eth_doc = VALID_SELF.replace(
            "local builders reply when challenged on specifics; zero replies on three tries would change my mind",
            "tell readers to buy $ETH right now",
        )
        buy_eth_verdict = mod.validate_self_document(buy_eth_doc)
        self.assertFalse(buy_eth_verdict["ok"])
        self.assertIn("violates DRIVE.md rule: price-or-buy-call", buy_eth_verdict["reasons"])

    def test_unknown_multiword_headings_and_missing_sections_fail_independently(self) -> None:
        mod = _load_mod()
        multiword_heading_doc = VALID_SELF.replace(
            "## Believe",
            "## Old wants\n- stale item without target\n\n## Believe",
        )
        verdict = mod.validate_self_document(multiword_heading_doc)
        self.assertFalse(verdict["ok"])
        self.assertTrue(any("Old wants" in r for r in verdict["reasons"]), verdict)
        self.assertEqual(len(verdict["sections"]["Want"]), 1)

        missing_tried_doc = VALID_SELF.split("## Tried")[0]
        missing_verdict = mod.validate_self_document(missing_tried_doc)
        self.assertFalse(missing_verdict["ok"])
        self.assertTrue(any("Tried" in r for r in missing_verdict["reasons"]))

    def test_growth_move_measurement_windows_fractional_seconds_and_soul_week_gate(self) -> None:
        mod = _load_mod()
        early_followers = mod.evaluate_growth_move(
            kind="reply-large-account",
            metric_type="followers",
            moved_at_iso="2026-12-27T00:00:00Z",
            measured_at_iso="2026-12-27T12:00:00Z",
            before=400,
            after=405,
        )
        self.assertEqual(early_followers["status"], "pending")

        subsecond_early = mod.evaluate_growth_move(
            kind="playbook-noon",
            metric_type="post",
            moved_at_iso="2026-12-27T00:00:00.9Z",
            measured_at_iso="2026-12-27T01:00:00Z",
            before=0,
            after=0,
            prior_zero_tries=1,
        )
        self.assertEqual(subsecond_early["status"], "pending")
        self.assertEqual(subsecond_early["remaining_secs"], 1)

        second_miss = mod.evaluate_growth_move(
            kind="playbook-noon",
            metric_type="post",
            moved_at_iso="2026-12-27T10:00:00Z",
            measured_at_iso="2026-12-27T11:30:00Z",
            before=0,
            after=0,
            prior_zero_tries=1,
        )
        self.assertEqual(second_miss["status"], "no_growth")
        self.assertEqual(second_miss["action"], "drop")

        hit = mod.evaluate_growth_move(
            kind="live-fight-reply",
            metric_type="post",
            moved_at_iso="2026-12-27T10:00:00Z",
            measured_at_iso="2026-12-27T11:05:00Z",
            before=2,
            after=19,
        )
        self.assertEqual(hit["action"], "repeat_harder")

        self.assertFalse(
            mod.eligible_for_soul_pr(stood_since_iso="2026-12-21T00:00:00Z", now_iso="2026-12-27T23:59:59Z")
        )
        self.assertTrue(
            mod.eligible_for_soul_pr(stood_since_iso="2026-12-20T21:00:00.5Z", now_iso="2026-12-27T21:00:00.5Z")
        )

    def test_cli_validation_invalid_utf8_json_verdict_and_detached_stdout_guard(self) -> None:
        mod = _load_mod()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "SELF.md"
            p.write_text(VALID_SELF, encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = mod.main(["--validate", str(p)])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(buf.getvalue())["ok"])

            bad_utf8 = Path(tmp) / "BAD_SELF.md"
            bad_utf8.write_bytes(b"\xff\xfe## Want\n")
            bad_buf = io.StringIO()
            with contextlib.redirect_stdout(bad_buf):
                bad_rc = mod.main(["--validate", str(bad_utf8)])
            self.assertEqual(bad_rc, 1)
            bad_verdict = json.loads(bad_buf.getvalue())
            self.assertFalse(bad_verdict["ok"])
            self.assertTrue(bad_verdict["reasons"])

            detached = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
            detached.detach()
            with contextlib.redirect_stdout(detached):
                self.assertEqual(mod.main(["--validate", str(p)]), 1)


if __name__ == "__main__":
    unittest.main()
