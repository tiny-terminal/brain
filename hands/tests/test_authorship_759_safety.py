"""Safety tests for teeny_hands.authorship: bytes plain-text decoding, direction normalization, and JSON scalar bodies."""

from __future__ import annotations

import json
import unittest

from teeny_hands import authorship
from teeny_hands.babysit import actions

GITHUB_COMMENT = {
    "field": "body",
    "fields": ["body"],
    "number": 368,
    "post_kind": "comment",
    "repo": "tiny-terminal/brain",
    "surface": "github",
}


class AuthorshipSafety759Test(unittest.TestCase):
    def test_plain_bytes_text_column_decodes_utf8_instead_of_bytes_repr(self) -> None:
        report_text = actions.report({"verdict": "waiting", "head_sha": "abcdef123456", "tier": "teeny"})
        raw_bytes = report_text.encode("utf-8")
        self.assertEqual(authorship.fields_of(raw_bytes)["body"], report_text)
        self.assertEqual(authorship.code_wrote(json.dumps(GITHUB_COMMENT).encode("utf-8"), raw_bytes), "babysit_audit")
        self.assertFalse(authorship.teenys_own("outbound", GITHUB_COMMENT, raw_bytes))

    def test_invalid_utf8_bytes_do_not_crash_context_or_fields(self) -> None:
        self.assertEqual(authorship.context_of(b"\xff\xfe"), {})
        body = authorship.fields_of(b"hello \xff")["body"]
        self.assertTrue(body.startswith("hello "))
        self.assertNotIn("b'", body)

    def test_inbound_direction_is_normalized_across_case_whitespace_and_bytes(self) -> None:
        for direction in ("inbound", "INBOUND", " inbound\n", b"inbound", bytearray(b"Inbound")):
            self.assertFalse(authorship.teenys_own(direction, {"surface": "x"}, "hello"), repr(direction))

    def test_falsy_scalar_inputs_preserve_exact_representation(self) -> None:
        self.assertEqual(authorship.fields_of(None), {"body": ""})
        self.assertEqual(authorship.fields_of("0"), {"body": "0"})
        self.assertEqual(authorship.fields_of("false"), {"body": "false"})
        self.assertEqual(authorship.fields_of(0), {"body": "0"})


if __name__ == "__main__":
    unittest.main()
