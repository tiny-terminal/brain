"""Safety tests for hands/lib/teeny_hands/babysit/ledger.py (#757)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from teeny_hands import hand  # noqa: E402
from teeny_hands.babysit import ledger  # noqa: E402

T0 = 1_795_000_000.0
REPO = "tiny-terminal/brain"


class BabysitLedgerSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("SAFETY_JUDGE=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_sitter_decision_matches_none_head_sha(self) -> None:
        ledger.record_action("sitter_wait", REPO, 7, None)
        self.assertTrue(ledger.acted("sitter_wait", REPO, 7, None))
        self.assertEqual(ledger.sitter_decision(REPO, 7, None), "wait")

    def test_bool_and_64bit_overflow_numbers_do_not_match_or_crash(self) -> None:
        ledger.record_action("sitter_merge", REPO, 1, "a" * 40)
        for bad_num in (True, False, 10**30, -(10**30)):
            with self.subTest(number=bad_num):
                self.assertFalse(ledger.acted("sitter_merge", REPO, bad_num, "a" * 40))  # type: ignore[arg-type]
                self.assertIsNone(ledger.sitter_decision(REPO, bad_num, "a" * 40))  # type: ignore[arg-type]
                self.assertEqual(ledger.sitter_rows(REPO, bad_num), [])  # type: ignore[arg-type]

    def test_negative_zero_bool_and_huge_limits_do_not_dump_tables_or_overflow(self) -> None:
        ledger.record_audit(
            {"repo": REPO, "number": 7, "head_sha": "a" * 40, "verdict": "ready", "findings": []},
            [{"rule": "override", "where": "body", "digest": "0" * 16}],
        )
        for bad_max in (0, -1, -100, False):
            with self.subTest(max_rows=bad_max):
                self.assertEqual(ledger.audits(bad_max), [])  # type: ignore[arg-type]
                self.assertEqual(ledger.injections(7, bad_max), [])  # type: ignore[arg-type]
        self.assertEqual(len(ledger.audits(10**30)), 1)
        self.assertEqual(len(ledger.injections(7, 10**30)), 1)
        self.assertEqual(ledger.injections(-1, 10), [])
        self.assertEqual(ledger.injections(False, 10), [])  # type: ignore[arg-type]

    def test_empty_verbs_return_zero_and_empty_list(self) -> None:
        self.assertEqual(ledger.count_since((), T0 - 60), 0)
        self.assertEqual(ledger.actions_since((), T0 - 60), [])
        self.assertFalse((self.root / "state" / "hands.db").exists())

    def test_corrupted_or_non_collection_json_columns_degrade_safely(self) -> None:
        conn = ledger.connect()
        try:
            for idx, bad_detail in enumerate(("{bad", "null", "[]", "5"), 1):
                conn.execute(
                    "INSERT INTO babysit_actions (at, verb, repo, number, head_sha, detail) VALUES (?, 'sitter_job', ?, ?, 'h', ?)",
                    (T0, REPO, idx, bad_detail),
                )
            for idx, bad_findings in enumerate(("{bad", "null", "{}", '"str"'), 1):
                conn.execute(
                    "INSERT INTO babysit_audits (at, repo, number, head_sha, verdict, findings) VALUES (?, ?, ?, 'h', 'ready', ?)",
                    (T0, REPO, idx, bad_findings),
                )
        finally:
            conn.close()

        for idx in range(1, 5):
            with self.subTest(sitter_idx=idx):
                rows = ledger.sitter_rows(REPO, idx)
                self.assertEqual(rows[0]["detail"], {})
        actions = ledger.actions_since("sitter_job", T0 - 10)
        self.assertEqual([r["detail"] for r in actions], [{}, {}, {}, {}])
        audits = ledger.audits(10)
        self.assertEqual([r["findings"] for r in audits], [[], [], [], []])


    def test_corrupt_deploy_bad_detail_preserves_rollback_global_hold(self) -> None:
        from unittest import mock
        from teeny_hands.babysit import policy, rollback
        conn = ledger.connect()
        try:
            with hand.transaction(conn):
                conn.execute(
                    "INSERT INTO babysit_actions (at, verb, repo, number, head_sha, detail) VALUES (?, 'deploy_bad', 'tiny-terminal/brain', 10, 'abc', '{bad-json')",
                    (T0,),
                )
        finally:
            conn.close()
        self.assertEqual(ledger.actions_since("deploy_bad", T0 - 10)[0]["detail"], {"paths_cut": True})
        with mock.patch.object(policy, "self_merge_all_on", return_value=True), \
             mock.patch("teeny_hands.hand.dry_run", return_value=False):
            self.assertTrue(rollback.holds_everything())


if __name__ == "__main__":
    unittest.main()
