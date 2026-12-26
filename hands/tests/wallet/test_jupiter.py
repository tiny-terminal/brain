"""Jupiter quote URL validation, redirect refusal, and bounded JSON reading."""

from __future__ import annotations

import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from wallet.support import Scratch
from teeny_hands import hand  # noqa: E402
from teeny_hands.wallet import jupiter  # noqa: E402


class JupiterQuoteTest(Scratch):
    def test_quote_url_refuses_userinfo_query_and_non_loopback_http(self):
        for bad in (
            "http://127.0.0.1:80@evil.example/swap/v1/quote",
            "https://user:pass@api.jup.ag/swap/v1/quote",
            "https://api.jup.ag/swap/v1/quote?amount=1",
            "https://api.jup.ag/swap/v1/quote#frag",
            "https://api.jup.ag/swap/v1/quote?",
            "https://api.jup.ag/swap/v1/quote#",
            "https://[not-an-ip]/swap/v1/quote",
            "http://127.0.0.1:99999/swap/v1/quote",
            "https://",
            "http://example.com/swap/v1/quote",
        ):
            self.configure(JUPITER_QUOTE_URL=bad)
            with self.assertRaises(hand.HandError, msg=bad):
                jupiter.quote_url()
        self.configure(JUPITER_QUOTE_URL="https://api.jup.ag/swap/v1/quote")
        self.assertEqual(jupiter.quote_url(), "https://api.jup.ag/swap/v1/quote")
        self.configure(JUPITER_QUOTE_URL="http://127.0.0.1:8080/swap/v1/quote")
        self.assertEqual(jupiter.quote_url(), "http://127.0.0.1:8080/swap/v1/quote")

    def _serve(self, handler_cls: type[BaseHTTPRequestHandler]):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.configure(JUPITER_QUOTE_URL=f"http://127.0.0.1:{server.server_port}/swap/v1/quote")
        return server

    def test_quote_does_not_follow_redirects(self):
        class RedirectHandler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:1/leak")
                self.end_headers()

        self._serve(RedirectHandler)
        with self.assertRaises(hand.HandError) as caught:
            jupiter.quote("in", "out", 100, 50)
        self.assertIn("HTTP 302", str(caught.exception))

    def test_quote_refuses_oversized_body_and_deep_json(self):
        class OversizedHandler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                body = b"{" + b" " * (jupiter.MAX_RESPONSE_BYTES + 16) + b"}"
                self.send_response(200)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._serve(OversizedHandler)
        with self.assertRaises(hand.HandError) as caught:
            jupiter.quote("in", "out", 100, 50)
        self.assertIn("too large", str(caught.exception))

        class DeepHandler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                body = b"[" * 2000 + b"]" * 2000
                self.send_response(200)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._serve(DeepHandler)
        with self.assertRaises(hand.HandError):
            jupiter.quote("in", "out", 100, 50)


if __name__ == "__main__":
    unittest.main()
