"""Regression tests for hands/slopcash/signin.py URL, token, and poll safety."""

from __future__ import annotations

import contextlib
import io
import math
import sys
import unittest
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[1]
_LIB = _TESTS.parent / "lib"
for _p in (str(_LIB), str(_TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from slopcash.support import FLOW_ID, POLL_CAPABILITY, SESSION_TOKEN, Scratch  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.slopcash import signin  # noqa: E402


class SignInSafetyTest(Scratch):
    def test_shown_rejects_malformed_ports_and_ipv6_without_value_error(self):
        for bad in (
            "https://identity.slop.cash:99999/auth",
            "https://identity.slop.cash:abc/auth",
            "https://[invalid/auth",
            "",
            None,
        ):
            with self.assertRaises(hand.HandError, msg=repr(bad)):
                signin._shown(bad)

    def test_seconds_rejects_non_finite_and_bool(self):
        self.assertEqual(signin._seconds(math.inf), signin.DEFAULT_WAIT)
        self.assertEqual(signin._seconds(-math.inf), signin.DEFAULT_WAIT)
        self.assertEqual(signin._seconds(math.nan), signin.DEFAULT_WAIT)
        self.assertEqual(signin._seconds(True), signin.DEFAULT_WAIT)
        self.assertEqual(signin._seconds(-1), signin.DEFAULT_WAIT)
        self.assertEqual(signin._seconds(5.0), 5.0)
        self.assertEqual(signin._seconds(120), signin.MAX_WAIT)

    def test_session_and_cookie_extraction_reject_header_injection_and_handle_dicts(self):
        for bad in ("", "a b", "tok\r\nX-Evil: 1", "tok;other=1", "tok,other", "tok\x00"):
            with self.assertRaises(hand.HandError, msg=repr(bad)):
                signin.Session(bad, "teenydroid")
        for bad in ("", "a b", "tok\r\nX-Evil: 1", "tok,other", "tok\x00"):
            self.assertIsNone(signin._session_token({"Set-Cookie": f"__Host-slop_points={bad}; Path=/"}))
        self.assertEqual(
            signin._session_token({"set-cookie": f"__Host-slop_points={SESSION_TOKEN}; HttpOnly"}),
            SESSION_TOKEN,
        )

    def test_signin_sanitizes_control_char_login_and_rejects_bad_flow_or_poll_leak(self):
        self.signin(login="evil\x1b[31m\r\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            session = signin.sign_in()
        self.assertIsNone(session.login)
        self.assertNotIn("\x1b", err.getvalue())
        self.assertIn("an unnamed account", err.getvalue())

        self.idp.route("POST", "/v1/oauth/start", {
            "flowId": FLOW_ID + "\n", "pollCapability": POLL_CAPABILITY,
            "authorizationUrl": "https://identity.slop.cash/auth", "pollAfterSeconds": 0,
        }, status=201)
        with self.assertRaises(hand.HandError):
            signin.sign_in()

        self.signin()
        self.idp.route("POST", "/v1/oauth/poll", {"error": f"bad_{FLOW_ID}_{POLL_CAPABILITY}"}, status=503)
        err2 = io.StringIO()
        with contextlib.redirect_stderr(err2), self.assertRaises(hand.HandError) as caught:
            signin.sign_in()
        self.assertIn("HTTP 503", str(caught.exception))
        self.assert_no_secret(str(caught.exception), err2.getvalue())


if __name__ == "__main__":
    unittest.main()
