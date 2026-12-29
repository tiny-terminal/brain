"""Safety tests for hands/lib/teeny_hands/babysit/asks.py (#757)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from teeny_hands import hand, requests, workarounds  # noqa: E402
from teeny_hands.babysit import asks  # noqa: E402

T0 = 1_789_369_200.0


class FakePulls:
    def __init__(self, pulls: dict, closer: object = None, comments: list = (), merged: list | None = None) -> None:
        self.pulls = pulls
        self.closer = closer
        self._comments = list(comments)
        self._merged = merged

    def pull(self, owner: str, name: str, number: int) -> object:
        return self.pulls.get(number)

    def closed_by(self, owner: str, name: str, number: int) -> object:
        return self.closer

    def comments(self, owner: str, name: str, number: int) -> list:
        return self._comments

    def merged_pulls(self, owner: str, name: str) -> list:
        if self._merged is not None:
            return self._merged
        return [p for p in self.pulls.values() if isinstance(p, dict) and p.get("merged_at")]

    def files(self, owner: str, name: str, number: int) -> tuple[list, bool]:
        raw = self.pulls[number].get("files", [])
        return [f if not isinstance(f, str) else {"filename": f} for f in raw], False


class BabysitAsksSafetyTest(unittest.TestCase):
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

    def in_pr(self, number: int, sid: str = "1") -> int:
        rid = requests.ask("x:mentions", sid, "fren", "build me a bot")
        requests.outcome(rid, "in_pr", f"opened as pull request #{number}", pr=number, by="broker")
        return rid

    def test_reason_guards_non_dict_null_body_case_insensitive_closer_and_surrogates_independently(self) -> None:
        cases = (
            ("non_dict_comment", [None], "senamakel", "closed unmerged by senamakel, with no comment"),
            ("null_body_comment", [{"kind": "comment", "user": "senamakel", "body": None}], "senamakel",
             "closed unmerged by senamakel, with no comment"),
            ("case_insensitive_closer", [{"kind": "comment", "user": "senamakel", "body": "not yet"}], "SenaMakel",
             'closed unmerged by SenaMakel, who last said (their words): "not yet"'),
            ("surrogate_and_bidi", [{"kind": "comment", "user": "senamakel", "body": "no\x00\u202e\ud800 way"}],
             "senamakel", 'closed unmerged by senamakel, who last said (their words): "no way"'),
        )
        for idx, (label, comments, closer, expected) in enumerate(cases, 1):
            with self.subTest(case=label):
                rid = self.in_pr(100 + idx, sid=f"c-{idx}")
                api = FakePulls({100 + idx: {"number": 100 + idx, "state": "closed", "merged": False}},
                                closer=closer, comments=comments)
                asks.settle(api)
                note = requests.get(rid)["request"]["note"]
                self.assertEqual(note, expected)
                note.encode("utf-8")

    def test_hand_fixes_rejects_bool_zero_and_non_dict_entries_independently(self) -> None:
        (self.root / "state" / "home" / "skills" / "id-gate").mkdir(parents=True)
        (filed,) = workarounds.run()["filed"]
        rid = filed["id"]
        hand_file = "hands/lib/teeny_hands/moltbook/dispatch.py"
        for label, bad_merged in (
            ("non_dict_pr", [None]),
            ("bool_pr_number", [{"number": True, "body": f"Ledger ask: {rid} (build_requests)"}]),
            ("zero_pr_number", [{"number": 0, "body": f"Ledger ask: {rid} (build_requests)"}]),
        ):
            with self.subTest(case=label):
                api = FakePulls({1: {"files": [hand_file]}}, merged=bad_merged)
                self.assertIsNone(asks.settle(api))

        api_ok = FakePulls(
            {30: {"files": [None, {"filename": hand_file}]}},
            merged=[{"number": 30, "body": f"Ledger ask: {rid} (build_requests)"}],
        )
        out = asks.settle(api_ok)
        self.assertEqual(out, {"settled": [{"id": rid, "pr": 30, "status": "merged"}]})

    def test_settle_isolates_invalid_pr_numbers_and_normalizes_merged_by(self) -> None:
        for idx, bad_pr in enumerate(("not-an-int", True, 0, None), 1):
            with self.subTest(bad_pr=bad_pr):
                good = self.in_pr(200 + idx, sid=f"g-{idx}")
                bad_row = {"id": 900 + idx, "source": "x:mentions", "pr": bad_pr}
                real_by_pr = requests.by_pr
                with mock.patch.object(requests, "by_pr", side_effect=lambda st, b=bad_row: [b, *real_by_pr(st)]):
                    out = asks.settle(
                        FakePulls(
                            {200 + idx: {"number": 200 + idx, "state": "closed", "merged": True,
                                         "merged_by": {"login": "senamakel"}}}
                        )
                    )
                self.assertIn({"id": good, "pr": 200 + idx, "status": "merged"}, out["settled"])
                self.assertTrue(any(e.get("id") == 900 + idx for e in out["errors"]))
                self.assertEqual(requests.get(good)["request"]["note"], f"pull request #{200 + idx} merged by senamakel")


if __name__ == "__main__":
    unittest.main()
