"""hands/x's OAuth 2.0 user token for DMs: seeded once, refreshed and rotated,
sealed at rest, and never in an answer or an error."""

from __future__ import annotations

import base64
import os
import sqlite3
import sys
import urllib.parse
from unittest import mock

from .support import Scratch

from teeny_hands import hand
from teeny_hands.x import oauth2

SEAL = base64.b64encode(b"s" * 32).decode()
NOW = 1_800_000_000.0


class Post:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, url, form, authorization):
        self.calls.append((url, dict(form), authorization))
        return self.answers.pop(0)


class OAuth2Test(Scratch):
    settings = {"X_OAUTH2_CLIENT_ID": "cid-FAKE", "X_OAUTH2_CLIENT_SECRET": "csec-FAKE",
                "X_OAUTH2_REDIRECT_URI": "https://example.test/cb"}

    def setUp(self):
        super().setUp()
        os.environ["TEENY_NOW"] = str(NOW)
        (self.root / "secrets" / "xchat.env").write_text(f"X_DM_SEAL_KEY={SEAL}\n")
        (self.root / "secrets" / "x-oauth2.env").write_text("X_OAUTH2_ACCESS_TOKEN=at-OLD\nX_OAUTH2_REFRESH_TOKEN=rt-ONE\n")
        hand._ENV_CACHE = None

    def stored(self):
        conn = sqlite3.connect(self.root / "state" / "hands.db")
        try:
            return conn.execute("SELECT name, sealed, expires_at FROM x_oauth2").fetchall()
        finally:
            conn.close()

    def test_the_seed_is_refreshed_at_once_and_the_rotated_pair_kept_sealed(self):
        post = Post((200, {"access_token": "at-NEW", "refresh_token": "rt-TWO", "expires_in": 7200}))
        self.assertEqual(oauth2.access_token(post), "at-NEW")
        url, form, auth = post.calls[0]
        self.assertEqual((url, form["grant_type"], form["refresh_token"]), (oauth2.TOKEN_URL, "refresh_token", "rt-ONE"))
        self.assertEqual(auth, "Basic " + base64.b64encode(b"cid-FAKE:csec-FAKE").decode())
        [(name, sealed, expires_at)] = self.stored()
        self.assertEqual((name, expires_at), ("token", NOW + 7200))
        for secret in (b"at-NEW", b"rt-TWO", b"rt-ONE"):
            self.assertNotIn(secret, sealed)

    def test_a_live_token_is_used_without_a_call_and_refreshed_near_its_end(self):
        oauth2.access_token(Post((200, {"access_token": "at-NEW", "refresh_token": "rt-TWO", "expires_in": 7200})))
        self.assertEqual(oauth2.access_token(Post()), "at-NEW")
        os.environ["TEENY_NOW"] = str(NOW + 7200 - 100)
        post = Post((200, {"access_token": "at-3", "refresh_token": "rt-THREE", "expires_in": 7200}))
        self.assertEqual(oauth2.access_token(post), "at-3")
        self.assertEqual(post.calls[0][1]["refresh_token"], "rt-TWO")

    def test_a_refused_refresh_says_what_to_do_and_never_shows_a_token(self):
        with self.assertRaises(hand.HandError) as caught:
            oauth2.access_token(Post((400, {"error": "invalid_grant", "error_description": "rt-ONE is revoked"})))
        message = str(caught.exception)
        self.assertIn("dm-connect", message)
        self.assertNotIn("rt-ONE", message)
        self.assertNotIn("at-OLD", message)

    def test_another_seal_key_will_not_open_the_token(self):
        oauth2.access_token(Post((200, {"access_token": "at-NEW", "refresh_token": "rt-TWO", "expires_in": 7200})))
        (self.root / "secrets" / "xchat.env").write_text("X_DM_SEAL_KEY=" + base64.b64encode(b"t" * 32).decode() + "\n")
        with self.assertRaises(hand.HandError) as caught:
            oauth2.access_token(Post())
        self.assertIn("dm-connect", str(caught.exception))

    def test_missing_cryptography_is_said_plainly_not_as_a_changed_key(self):
        oauth2.access_token(Post((200, {"access_token": "at-NEW", "refresh_token": "rt-TWO", "expires_in": 7200})))
        with mock.patch.dict(sys.modules, {"cryptography.hazmat.primitives.ciphers.aead": None}):
            with self.assertRaises(hand.HandError) as caught:
                oauth2.access_token(Post())
        self.assertIn("python3-cryptography", str(caught.exception))
        self.assertNotIn("dm-connect", str(caught.exception))

    def test_no_seal_key_no_token(self):
        (self.root / "secrets" / "xchat.env").write_text("")
        with self.assertRaises(hand.HandError):
            oauth2.access_token(Post())

    def test_connect_and_callback(self):
        started = oauth2.connect()
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(started["open"]).query))
        self.assertEqual((query["scope"], query["code_challenge_method"]), (oauth2.SCOPES, "S256"))
        with self.assertRaises(hand.Refused):
            oauth2.callback("https://example.test/cb?code=c1&state=forged", Post())
        post = Post((200, {"access_token": "at-C", "refresh_token": "rt-C", "expires_in": 7200, "scope": oauth2.SCOPES}))
        self.assertEqual(oauth2.callback(f"https://example.test/cb?code=c1&state={query['state']}", post),
                         {"connected": True, "scopes": oauth2.SCOPES})
        form = post.calls[0][1]
        self.assertEqual((form["grant_type"], form["code"]), ("authorization_code", "c1"))
        self.assertEqual([r[0] for r in self.stored()], ["token"])
        self.assertEqual(oauth2.access_token(Post()), "at-C")


    def test_expires_in_rejects_bool_non_finite_and_overflow(self):
        for bad in (True, float("inf"), float("nan"), 10**400):
            (self.root / "state" / "hands.db").unlink(missing_ok=True)
            post = Post((200, {"access_token": "at-B", "refresh_token": "rt-B", "expires_in": bad}))
            self.assertEqual(oauth2.access_token(post), "at-B")
            [(_, _, expires_at)] = self.stored()
            self.assertEqual(expires_at, NOW + 7200.0)

    def test_callback_refuses_malformed_url_and_non_ascii_state(self):
        oauth2.connect()
        with self.assertRaises(hand.Refused):
            oauth2.callback("http://[bad/?code=c1&state=s1", Post())
        with self.assertRaises(hand.Refused):
            oauth2.callback("https://example.test/cb?code=c1&state=%C3%A9", Post())

    def test_post_refuses_301_302_303_redirects_without_hitting_target(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread

        target_hits: list[str] = []

        class TargetHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                target_hits.append("GET")
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")
            def do_POST(self):
                target_hits.append("POST")
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")

        target = HTTPServer(("127.0.0.1", 0), TargetHandler)
        t_target = Thread(target=target.serve_forever, daemon=True)
        t_target.start()
        target_url = f"http://127.0.0.1:{target.server_address[1]}/steal"
        try:
            for code in (301, 302, 303):
                with self.subTest(status=code):
                    class RedirectHandler(BaseHTTPRequestHandler):
                        def log_message(self, *args):
                            pass
                        def do_POST(self):
                            n = int(self.headers.get("Content-Length", "0"))
                            if n:
                                self.rfile.read(n)
                            self.send_response(code)
                            self.send_header("Location", target_url)
                            self.end_headers()

                    srv = HTTPServer(("127.0.0.1", 0), RedirectHandler)
                    t = Thread(target=srv.serve_forever, daemon=True)
                    t.start()
                    try:
                        status, body = oauth2._post(f"http://127.0.0.1:{srv.server_address[1]}/token", {"a": "b"}, "Basic secret")
                        self.assertEqual(status, code)
                        self.assertEqual(body, {})
                    finally:
                        srv.shutdown()
                        srv.server_close()
            self.assertEqual(target_hits, [])
        finally:
            target.shutdown()
            target.server_close()

    def test_post_rejects_oversized_success_and_error_responses(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread

        for code in (200, 400):
            with self.subTest(status=code):
                class HugeHandler(BaseHTTPRequestHandler):
                    def log_message(self, *args):
                        pass
                    def do_POST(self):
                        n = int(self.headers.get("Content-Length", "0"))
                        if n:
                            self.rfile.read(n)
                        body = b"{" + b" " * (oauth2.MAX_TOKEN_RESPONSE + 16) + b"}"
                        self.send_response(code)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        try:
                            self.wfile.write(body)
                        except OSError:
                            pass

                srv = HTTPServer(("127.0.0.1", 0), HugeHandler)
                t = Thread(target=srv.serve_forever, daemon=True)
                t.start()
                try:
                    with self.assertRaises(hand.HandError) as caught:
                        oauth2._post(f"http://127.0.0.1:{srv.server_address[1]}/token", {"a": "b"}, "Basic secret")
                    self.assertIn("exceeded", str(caught.exception))
                finally:
                    srv.shutdown()
                    srv.server_close()

    def test_truncated_sealed_blob_raises_hand_error(self):
        with self.assertRaises(hand.HandError):
            oauth2._open("token", b"short")
