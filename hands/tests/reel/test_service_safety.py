"""Safety and boundary tests for teeny_hands.reel.service."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import unittest

from teeny_hands.reel.service import Reel, ReelError

TASK = "0e19deb3-7e54-4a71-b103-2e394ae488be"


class _LoopServer:
    def __init__(self, handler_fn):
        self.paths = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _handle(self):
                outer.paths.append((self.command, self.path))
                length = int(self.headers.get("content-length") or 0)
                if length:
                    self.rfile.read(length)
                handler_fn(self)

            do_GET = do_POST = do_DELETE = _handle

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def _reply(handler, status: int, body: bytes):
    handler.send_response(status)
    handler.send_header("content-type", "application/json")
    handler.send_header("content-length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class ReelServiceSafetyTest(unittest.TestCase):
    def serve(self, fn) -> _LoopServer:
        srv = _LoopServer(fn)
        self.addCleanup(srv.close)
        return srv

    def test_submit_rejects_non_dict_data_envelope_with_reel_error_not_attribute_error(self):
        for bad_data in (["not-a-dict"], "string-data", 123, True, None):
            with self.subTest(bad_data=repr(bad_data)):
                srv = self.serve(lambda h, d=bad_data: _reply(h, 200, json.dumps({"data": d}).encode()))
                with self.assertRaises(ReelError):
                    Reel(srv.url).submit({"prompt": "ok"})

    def test_invalid_limits_and_sub_megabyte_overflow_messages_are_safe_and_accurate(self):
        srv = self.serve(lambda h: _reply(h, 200, b"x" * 2048))
        client = Reel(srv.url)
        # bool and negative/zero limits (including -2 which would otherwise call HTTPResponse.read(-1))
        # are rejected before touching the socket.
        before = len(srv.paths)
        for bad_limit in (True, False, 0, -1, -2, -100, "1024"):
            with self.subTest(bad_limit=repr(bad_limit)):
                with self.assertRaises(ReelError):
                    client.download(TASK, bad_limit)  # type: ignore[arg-type]
        self.assertEqual(len(srv.paths), before)

        # Sub-MB limits report KB or B instead of "0 MB".
        with self.assertRaises(ReelError) as kb_err:
            client.download(TASK, 1024)
        self.assertIn("1 KB", str(kb_err.exception))
        self.assertNotIn("0 MB", str(kb_err.exception))

        with self.assertRaises(ReelError) as byte_err:
            client.cut_file(TASK, "frame-1.jpg", 500)
        self.assertIn("500 B", str(byte_err.exception))

    def test_non_finite_floats_and_lone_surrogates_in_request_or_response_are_rejected_or_scrubbed(self):
        srv = self.serve(
            lambda h: _reply(
                h,
                200,
                b'{"status": 200, "data": {"task_id": "' + TASK.encode() + b'", "state": 1, "note": "bad \\ud800\\u0000 text"}}',
            )
        )
        client = Reel(srv.url)
        for bad_payload in (
            {"seconds": float("nan")},
            {"seconds": float("inf")},
            {"seconds": -1e310 * 1e310},
            {"title": "lone\ud800surrogate"},
        ):
            with self.subTest(bad_payload=repr(bad_payload)):
                with self.assertRaises(ReelError):
                    client.submit(bad_payload)
        self.assertEqual(srv.paths, [])

        # Returned JSON with escaped lone surrogates/NULs is scrubbed to valid UTF-8.
        state = client.status(TASK)
        self.assertNotIn("\x00", state["note"])
        state["note"].encode("utf-8")
        json.dumps(state).encode("utf-8")

        err_srv = self.serve(lambda h: _reply(h, 502, b'{"message": "boom \\ud800\\n\\t end"}'))
        with self.assertRaises(ReelError) as err_ctx:
            Reel(err_srv.url).ping()
        self.assertEqual(err_ctx.exception.status, 502)
        str(err_ctx.exception).encode("utf-8")

    def test_non_http_base_urls_and_non_string_cut_filenames_are_refused(self):
        for bad_base in ("file:///etc/passwd", "ftp://127.0.0.1:21", "javascript:alert(1)", "", "http://"):
            with self.subTest(bad_base=bad_base):
                with self.assertRaises(ReelError):
                    Reel(bad_base)

        srv = self.serve(lambda h: _reply(h, 200, b"{}"))
        with self.assertRaises(ReelError):
            Reel(srv.url).cut_file(TASK, None, 1024)  # type: ignore[arg-type]
        with self.assertRaises(ReelError):
            Reel(srv.url).cut_file(TASK, "../cut.mp4", 1024)
        self.assertEqual(srv.paths, [])


if __name__ == "__main__":
    unittest.main()
