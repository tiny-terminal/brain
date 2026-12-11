"""bin/lib/broker_client.py: the broker's answer is read as a clean error,
never a traceback.

On 2026-12-09 my broker answered one call with a value nested 20000 deep
and my client crashed out of _call with a raw RecursionError instead of
the {"status": "error", ...} answer a bad answer is supposed to get.
Against a scratch broker on loopback."""

import http.server
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import broker_client  # noqa: E402


class BrokerClientAnswerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self._body = b'{"status": "ok"}'
        self._server = None
        self._old_home = broker_client.HOME

    def tearDown(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        broker_client.HOME = self._old_home
        self.tmp.cleanup()

    def _serve(self, body: bytes):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self._server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        (self.home / ".broker-url").write_text(
            f"http://127.0.0.1:{self._server.server_address[1]}")
        (self.home / ".broker-token").write_text("test-token")
        broker_client.HOME = self.home

    def test_a_good_answer_comes_back_as_is(self):
        self._serve(b'{"status": "ok", "pulse": 1}')
        self.assertEqual(broker_client._call("/pulse", {}),
                         {"status": "ok", "pulse": 1})

    def test_a_non_json_answer_is_a_clean_error(self):
        self._serve(b"{not json")
        self.assertEqual(broker_client._call("/pulse", {}),
                         {"status": "error", "error": "the broker's answer is not JSON"})

    def test_an_answer_nested_too_deeply_is_a_clean_error_not_a_crash(self):
        self._serve(("[" * 20000 + "]" * 20000).encode())
        self.assertEqual(broker_client._call("/pulse", {}),
                         {"status": "error", "error": "the broker's answer is not JSON"})


if __name__ == "__main__":
    unittest.main()
