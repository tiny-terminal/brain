"""Regression tests for hands/slopcash/actions.py file, link, and manifest safety."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

_TESTS = Path(__file__).resolve().parents[1]
_LIB = _TESTS.parent / "lib"
for _p in (str(_LIB), str(_TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from slopcash.support import PROJECT, Scratch  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.slopcash import actions, reads  # noqa: E402


class ActionsSafetyTest(Scratch):
    def _edit_file(self, payload) -> str:
        path = self.root / "edit.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return str(path)

    def test_load_bounds_size_and_rejects_invalid_utf8_and_empty_path(self):
        bad_utf8 = self.root / "bad_utf8.json"
        bad_utf8.write_bytes(b"\xff\xfe")
        with self.assertRaises(hand.HandError):
            actions._load(str(bad_utf8))

        # Valid JSON, so only the size cap can refuse it.
        big = b'{"headline":"' + b"a" * (actions._MAX_EDIT_BYTES + 10) + b'"}'
        self.assertEqual(list(json.loads(big)), ["headline"])
        oversized = self.root / "big.json"
        oversized.write_bytes(big)
        with self.assertRaises(hand.HandError) as caught:
            actions._load(str(oversized))
        self.assertIn("exceeds", str(caught.exception))
        # And the file is never read whole: one read, of one byte past the cap.
        opened = mock.mock_open(read_data=big)
        with mock.patch.object(actions.Path, "open", opened), self.assertRaises(hand.HandError) as caught:
            actions._load(str(oversized))
        self.assertIn("exceeds", str(caught.exception))
        opened.return_value.read.assert_called_once_with(actions._MAX_EDIT_BYTES + 1)

        for bad_path in ("", "   ", None):
            with self.assertRaises(hand.HandError):
                actions._load(bad_path)  # type: ignore[arg-type]

    def test_checked_validates_links_urls_and_contribution_nul(self):
        for bad_links in (
            {"": "https://slop.cash"},
            {"site": "javascript:alert(1)"},
            {"site": "https://user:pass@slop.cash"},
            {"site": "https://slop.cash:99999/x"},
            {"site": "https://exa<mple.com/"},
            {"site": "https://example%00.com/"},
            {"site": "https://slop.cash/x\r\n"},
            {"site\n": "https://slop.cash"},
        ):
            with self.assertRaises(hand.HandError, msg=repr(bad_links)):
                actions._checked({"links": bad_links})

        with self.assertRaises(hand.HandError):
            actions._checked({"contribution": {"requiredTests": "ok\x00bad"}})

        ok = actions._checked({"links": {
            "repository": "https://github.com/tiny-terminal/brain",
            "fqdn": "https://example.com./docs",
            "idn": "https://b\u00fccher.de/",
        }})
        self.assertEqual(ok["links"]["repository"], "https://github.com/tiny-terminal/brain")

    def test_post_job_rejects_non_string_or_control_char_reason(self):
        self.a_project()
        edit_path = self._edit_file({"headline": "clean"})
        for bad_reason in (123, True, "   ", "bad\nline", "bad\x00reason"):
            with self.assertRaises(hand.HandError, msg=repr(bad_reason)):
                actions.post_job(edit_path, bad_reason, False)  # type: ignore[arg-type]

    def test_base_and_apply_reject_malformed_upstream_manifest(self):
        with mock.patch.object(reads, "fetch", return_value={"revision": 3, "project": "not-a-dict"}):
            with self.assertRaises(hand.HandError):
                actions._base(PROJECT)
        with mock.patch.object(reads, "fetch", return_value=["not-a-dict"]):
            with self.assertRaises(hand.HandError):
                actions._base(PROJECT)
        with self.assertRaises(hand.HandError):
            actions.apply({"contribution": "corrupt"}, {"contribution": {"requiredTests": "t"}})
        with self.assertRaises(hand.HandError):
            actions.apply("not-a-dict", {"headline": "x"})  # type: ignore[arg-type]

    def test_setup_coerces_non_list_payload_fields_safely(self):
        self.signin()
        self.slop.route("GET", "/api/v1/project-setup", {"projects": "corrupt", "applications": 42})
        out = actions.setup()
        self.assertEqual(out["projects"], [])
        self.assertEqual(out["applications"], [])


if __name__ == "__main__":
    unittest.main()
