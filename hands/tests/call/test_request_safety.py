"""Safety regression tests for call/request.py depth and value guards."""

from __future__ import annotations

import unittest

from teeny_hands import hand
from teeny_hands.call import request


def _nested_dict(levels: int) -> dict:
    # A body dict starts at depth 0; leaf string at depth == levels.
    cur: object = "ok"
    for _ in range(levels):
        cur = {"a": cur}
    return cur  # type: ignore[return-value]


def _nested_list(levels: int) -> dict:
    # Top-level body is a dict (depth 0), inner lists add (levels - 1) levels,
    # putting the leaf string at depth == levels.
    cur: object = "ok"
    for _ in range(levels - 1):
        cur = [cur]
    return {"a": cur}


class RequestSafetyTest(unittest.TestCase):
    def test_depth_boundary_accepts_max_depth_and_refuses_one_deeper(self):
        for builder in (_nested_dict, _nested_list):
            with self.subTest(builder=builder.__name__):
                parsed = request.parse({
                    "service": "svc", "method": "POST", "path": "/notes",
                    "body": builder(request.MAX_DEPTH),
                })
                self.assertEqual(parsed.texts, ("ok",))
                with self.assertRaises(hand.Refused) as caught:
                    request.parse({
                        "service": "svc", "method": "POST", "path": "/notes",
                        "body": builder(request.MAX_DEPTH + 1),
                    })
                self.assertEqual(caught.exception.detail["rule"], "shape")
                self.assertIn("nested", caught.exception.reason)

    def test_non_string_body_key_and_huge_int_are_refused(self):
        with self.assertRaises(hand.Refused) as caught:
            request.parse({"service": "svc", "method": "POST", "path": "/notes", "body": {1: "v"}})
        self.assertEqual(caught.exception.detail["rule"], "shape")
        with self.assertRaises(hand.Refused) as caught:
            request.parse({"service": "svc", "method": "POST", "path": "/notes", "body": {"n": 10**5000}})
        self.assertEqual(caught.exception.detail["rule"], "shape")


if __name__ == "__main__":
    unittest.main()
