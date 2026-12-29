"""Safety tests for hands/lib/teeny_hands/babysit/ended.py (#757)."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from teeny_hands import hand  # noqa: E402
from teeny_hands.babysit import ended, ledger  # noqa: E402

T0 = 1_789_369_200.0
OLD_REPO = "teenydroid/brain"
NEW_REPO = "tiny-terminal/brain"


class FakePulls:
    def __init__(self, pulls: dict, closers: dict | None = None) -> None:
        self.pulls = pulls
        self.closers = closers or {}
        self.asked: list[tuple[str, str, int]] = []

    def pull(self, owner: str, name: str, number: int) -> object:
        self.asked.append((owner, name, number))
        return self.pulls.get(number)

    def closed_by(self, owner: str, name: str, number: int) -> object:
        return self.closers.get(number)


class BabysitEndedSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text(
            "SAFETY_JUDGE=0\nGITHUB_USER=tiny-terminal\n",
            encoding="utf-8",
        )
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def audited(self, number: int, repo: str = NEW_REPO, head: str = "h1", at: float = T0 - 600) -> None:
        conn = ledger.connect()
        try:
            conn.execute(
                "INSERT INTO babysit_audits (at, repo, number, head_sha, verdict) VALUES (?, ?, ?, ?, 'ready')",
                (at, repo, number, head),
            )
            conn.commit()
        finally:
            conn.close()

    def test_renamed_repo_matches_actions_open_now_and_deduplicates_history(self) -> None:
        # PR #10 audited under old slug and merged under new slug must not be asked again.
        self.audited(10, repo=OLD_REPO)
        ledger.record_action("self_merge", NEW_REPO, 10, "h1")
        # PR #11 audited under old slug and open under new slug must not be asked.
        self.audited(11, repo=OLD_REPO)
        # PR #12 audited under both old and new slugs at same timestamp picks newest row once.
        self.audited(12, repo=OLD_REPO, head="old_h", at=T0 - 300)
        self.audited(12, repo=NEW_REPO, head="new_h", at=T0 - 300)
        api = FakePulls({12: None})
        got = ended.record(api, [{"repo": NEW_REPO, "number": 11}])
        self.assertEqual(got, {"pr_ended": [12]})
        self.assertEqual(api.asked, [("tiny-terminal", "brain", 12)])

    def test_record_ignores_non_dict_and_bool_numbers_in_listed(self) -> None:
        for idx, bad_item in enumerate((None, {"repo": NEW_REPO, "number": True}), 1):
            with self.subTest(bad_item=bad_item):
                conn = ledger.connect()
                try:
                    conn.execute("DELETE FROM babysit_audits")
                    conn.execute("DELETE FROM babysit_actions")
                    conn.commit()
                finally:
                    conn.close()
                self.audited(1)
                api = FakePulls({1: {"state": "closed", "merged": True, "merged_by": "senamakel"}})
                got = ended.record(api, [bad_item])  # type: ignore[list-item]
                self.assertEqual(got, {"person_merge": [1]})

    def test_when_treats_naive_iso_as_utc_and_bad_closed_at_falls_back_to_merged_at(self) -> None:
        self.assertEqual(ended._when("2026-09-14T07:00:00"), T0)
        self.audited(20)
        stale = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(T0 - ended.FRESH_SECS - 120))
        api = FakePulls(
            {
                20: {
                    "state": "closed",
                    "merged": True,
                    "merged_by": "senamakel",
                    "closed_at": "unparseable",
                    "merged_at": stale,
                }
            }
        )
        self.assertEqual(ended.record(api, []), {"pr_ended": [20]})

    def test_actor_login_normalizes_dicts_and_whitespace(self) -> None:
        self.audited(31)
        self.audited(32)
        api = FakePulls(
            {
                31: {"state": "closed", "merged": True, "merged_by": {"login": "senamakel"}},
                32: {"state": "closed", "merged": True, "merged_by": "   "},
            }
        )
        got = ended.record(api, [])
        self.assertEqual(got, {"person_merge": [31], "pr_ended": [32]})


if __name__ == "__main__":
    unittest.main()
