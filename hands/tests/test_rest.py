"""teeny_hands.rest: the JSON-over-HTTPS client every REST hand shares.

An answer nested too deeply is unreadable, not a traceback: `json.loads`
raises RecursionError past the interpreter's limit, and `_parse` used to
let it escape, so a service answering with a 20,000-deep body crashed the
hand instead of the RestError the module promises.
"""

from __future__ import annotations

import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))

from teeny_hands.rest import RestApi, RestError  # noqa: E402

DEPTH = 20000
NESTED = ("[" * DEPTH + "]" * DEPTH).encode()


class _Handler(BaseHTTPRequestHandler):
    routes: dict[str, tuple[int, dict[str, str], bytes]] = {}

    def do_GET(self):
        status, headers, body = self.routes[self.path]
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class RestTest(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.api = RestApi("test-service", f"http://127.0.0.1:{self.server.server_address[1]}",
                           key=None, agent="test/1")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_a_success_answer_nested_too_deeply_is_unreadable_not_a_traceback(self):
        _Handler.routes = {"/deep": (200, {"Content-Type": "application/json"},
                                     b'{"ok": true, "deep": ' + NESTED + b"}")}
        with self.assertRaises(RestError) as caught:
            self.api.call("GET", "/deep", auth=False)
        self.assertIn("sent something unreadable", str(caught.exception))

    def test_a_429_wait_that_is_not_finite_is_no_wait_not_an_endless_one(self):
        # Retry-After: inf (or 1e999) and a body wait that overflows to
        # infinity used to come back as retry_after=inf, a wait no hand
        # can honour. A finite body wait still counts under a bad header.
        for path, headers, body, want in (
            ("/inf-header", {"Retry-After": "inf"}, b'{"error": "slow down"}', None),
            ("/huge-header", {"Retry-After": "1e999"}, b'{"error": "slow down"}', None),
            ("/overflow-body", {}, b'{"error": "slow down", "retry_after_minutes": 1e308}', None),
            ("/huge-int-body", {}, b'{"error": "slow down", "retry_after_seconds": 1' + b"0" * 400 + b"}", None),
            ("/bad-header-good-body", {"Retry-After": "inf"},
             b'{"error": "slow down", "retry_after_seconds": 5}', 5.0),
        ):
            _Handler.routes = {path: (429, headers, body)}
            with self.assertRaises(RestError) as caught:
                self.api.call("GET", path, auth=False)
            self.assertEqual(caught.exception.retry_after, want, path)

    def test_an_error_answer_nested_too_deeply_is_a_plain_rest_error(self):
        _Handler.routes = {"/deep": (429, {"Content-Type": "application/json"},
                                     b'{"error": "slow down", "deep": ' + NESTED + b"}")}
        with self.assertRaises(RestError) as caught:
            self.api.call("GET", "/deep", auth=False)
        self.assertEqual(caught.exception.status, 429)


if __name__ == "__main__":
    unittest.main()
