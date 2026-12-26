"""Safety regression tests for wallet/paywall.py."""

from __future__ import annotations

import base64
import http.client
import io
import json
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest import mock

from teeny_hands import hand
from teeny_hands.wallet import paywall


class _HugeHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        if n:
            self.rfile.read(n)
        body = b"{" + b" " * (paywall.MAX_FACILITATOR_BODY + 16) + b"}"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass


class PaywallSafetyTest(unittest.TestCase):
    def test_payment_rejects_boolean_x402_version(self):
        hdr = base64.b64encode(json.dumps({"x402Version": True, "scheme": "exact"}).encode()).decode()
        with self.assertRaises(hand.Refused):
            paywall._payment(hdr)

    def test_payment_rejects_deeply_nested_and_oversized_headers(self):
        deep = base64.b64encode((b"[" * 2000) + (b"]" * 2000)).decode()
        with self.assertRaises(hand.Refused):
            paywall._payment(deep)
        with self.assertRaises(hand.Refused):
            paywall._payment("A" * (paywall.MAX_PAYMENT_HEADER + 4))

    def test_read_body_rejects_5000_digit_content_length_as_413(self):
        with self.assertRaises(paywall.BodyRefused) as caught:
            paywall.read_body({"Content-Length": "9" * 5000}, io.BytesIO(b""))
        self.assertEqual(caught.exception.status, 413)

    def test_read_body_accepts_leading_zero_content_length_within_limit(self):
        data = paywall.read_body({"Content-Length": "0" * 5000 + "4"}, io.BytesIO(b"abcd"))
        self.assertEqual(data, b"abcd")

    def test_facilitator_refuses_301_302_303_redirects_without_hitting_target(self):
        target_hits: list[str] = []

        class TargetHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                target_hits.append(f"GET {self.path}")
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"isValid":true}')
            def do_POST(self):
                target_hits.append(f"POST {self.path}")
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"isValid":true}')

        target = HTTPServer(("127.0.0.1", 0), TargetHandler)
        t_target = Thread(target=target.serve_forever, daemon=True)
        t_target.start()
        target_url = f"http://127.0.0.1:{target.server_address[1]}/followed"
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
                    t_srv = Thread(target=srv.serve_forever, daemon=True)
                    t_srv.start()
                    try:
                        url = f"http://127.0.0.1:{srv.server_address[1]}"
                        with mock.patch("teeny_hands.hand.setting", return_value=url):
                            with self.assertRaises(hand.HandError) as caught:
                                paywall._facilitator("/verify", {"ok": True})
                        self.assertIn("HTTPError", str(caught.exception))
                    finally:
                        srv.shutdown()
                        srv.server_close()
            self.assertEqual(target_hits, [])
        finally:
            target.shutdown()
            target.server_close()

    def test_facilitator_rejects_oversized_response_and_http_exception(self):
        srv = HTTPServer(("127.0.0.1", 0), _HugeHandler)
        t = Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{srv.server_address[1]}"
            with mock.patch("teeny_hands.hand.setting", return_value=url):
                with self.assertRaises(hand.HandError) as caught:
                    paywall._facilitator("/verify", {"ok": True})
            self.assertIn("more than", str(caught.exception))
        finally:
            srv.shutdown()
            srv.server_close()

        with (
            mock.patch("teeny_hands.hand.setting", return_value="http://127.0.0.1:1"),
            mock.patch.object(paywall._FACILITATOR_OPENER, "open", side_effect=http.client.BadStatusLine("bad")),
        ):
            with self.assertRaises(hand.HandError) as caught:
                paywall._facilitator("/verify", {"ok": True})
            self.assertIn("BadStatusLine", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
