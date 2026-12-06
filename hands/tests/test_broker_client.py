"""bin/lib/broker_client.py (teeny): a body nested too deeply is a clean
error, not a traceback — whether it is my own argument or the broker's answer."""

import contextlib
import io
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import broker_client  # noqa: E402

DEEP = "[" * 20000 + "]" * 20000


class DeepHandler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(DEEP.encode())

    def log_message(self, *args):  # noqa: D102
        pass


class BrokerClientTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self._home = broker_client.HOME
        broker_client.HOME = self.home

    def tearDown(self):
        broker_client.HOME = self._home
        self.tmp.cleanup()

    def test_a_deeply_nested_argument_is_a_usage_error_not_a_crash(self):
        with self.assertRaises(ValueError):
            broker_client._object(DEEP)

    def test_a_deeply_nested_do_argument_exits_1_with_an_error(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = broker_client.main(["do", DEEP])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.getvalue())["status"], "error")

    def test_a_deeply_nested_broker_answer_is_an_error_not_a_crash(self):
        server = HTTPServer(("127.0.0.1", 0), DeepHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        (self.home / ".broker-url").write_text(f"http://127.0.0.1:{server.server_address[1]}")
        (self.home / ".broker-token").write_text("t")
        got = broker_client._call("/do", {"do": "wakes"})
        self.assertEqual(got["status"], "error")
        self.assertIn("too deeply", got["error"])
