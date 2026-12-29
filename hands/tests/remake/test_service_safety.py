"""Safety and boundary tests for teeny_hands.remake.service."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import unittest

from .support import FETCH_ID
from teeny_hands.remake.service import Ingest, IngestError, clean_text


class _LoopServer:
    def __init__(self, fn):
        self.paths = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _go(self):
                outer.paths.append((self.command, self.path))
                length = int(self.headers.get("content-length") or 0)
                if length:
                    self.rfile.read(length)
                fn(self)

            do_GET = do_POST = do_DELETE = _go

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def _send(handler, status: int, body: bytes):
    handler.send_response(status)
    handler.send_header("content-length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class RemakeServiceSafetyTest(unittest.TestCase):
    def serve(self, fn) -> _LoopServer:
        srv = _LoopServer(fn)
        self.addCleanup(srv.close)
        return srv

    def test_clean_text_handles_bool_non_positive_limits_surrogates_and_bidi_marks(self):
        self.assertEqual(clean_text("hello world", 0), "")
        self.assertEqual(clean_text("hello world", -3), "")
        self.assertEqual(clean_text("hello world", True), "")
        self.assertEqual(clean_text("hello world", "5"), "")  # type: ignore[arg-type]
        cleaned = clean_text("hi\u202e\u200b\ud800\x00  there", 40)
        self.assertEqual(cleaned, "hi there")
        cleaned.encode("utf-8")

    def test_invalid_download_and_listing_bounds_and_sub_kilobyte_413_messages(self):
        srv = self.serve(lambda h: _send(h, 200, b"x" * 300))
        client = Ingest(srv.url)
        for bad_limit in (True, False, 0, -1, -2, -50, "100"):
            with self.subTest(bad_limit=repr(bad_limit)):
                with self.assertRaises(IngestError):
                    client.file(FETCH_ID, "audio.m4a", bad_limit)  # type: ignore[arg-type]
        for bad_max in (True, False, 0, -5, "10"):
            with self.subTest(bad_max=repr(bad_max)):
                with self.assertRaises(IngestError):
                    client.listing("https://www.tiktok.com/@alice", max=bad_max)  # type: ignore[arg-type]
        self.assertEqual(srv.paths, [])

        with self.assertRaises(IngestError) as small_err:
            client.file(FETCH_ID, "audio.m4a", 100)
        self.assertEqual(small_err.exception.status, 413)
        self.assertIn("100 B", str(small_err.exception))
        self.assertNotIn("0 KB", str(small_err.exception))

    def test_non_finite_floats_and_lone_surrogates_in_payloads_and_responses(self):
        srv = self.serve(
            lambda h: _send(
                h,
                200,
                b'{"status": 200, "data": {"title": "clip \\ud800\\u0000 title", "entries": [{"id": "1", "by": "bob\\udfff"}]}}',
            )
        )
        client = Ingest(srv.url)
        for bad_body in (
            {"url": "https://youtu.be/abc", "start": float("nan")},
            {"url": "https://youtu.be/abc", "start": float("inf")},
            {"url": "https://youtu.be/abc", "start": -1e310 * 1e310},
            {"url": "https://youtu.be/abc\ud800"},
        ):
            with self.subTest(bad_body=repr(bad_body)):
                with self.assertRaises(IngestError):
                    client.fetch(bad_body)
        self.assertEqual(srv.paths, [])

        probed = client.probe("https://youtu.be/dQw4w9WgXcQ")
        self.assertNotIn("\x00", probed["title"])
        probed["title"].encode("utf-8")
        entries = client.listing("https://www.tiktok.com/@alice", max=5)
        entries[0]["by"].encode("utf-8")
        json.dumps(probed).encode("utf-8")

        err_srv = self.serve(lambda h: _send(h, 500, b'{"message": "bad \\ud800\\u0000 msg"}'))
        with self.assertRaises(IngestError) as err_ctx:
            Ingest(err_srv.url).ping()
        self.assertEqual(err_ctx.exception.status, 500)
        str(err_ctx.exception).encode("utf-8")

    def test_non_http_base_urls_and_non_string_filenames_are_rejected(self):
        for bad_base in ("file:///etc/passwd", "ftp://127.0.0.1", "", "http://"):
            with self.subTest(bad_base=bad_base):
                with self.assertRaises(IngestError):
                    Ingest(bad_base)

        srv = self.serve(lambda h: _send(h, 200, b"{}"))
        with self.assertRaises(IngestError):
            Ingest(srv.url).file(FETCH_ID, None, 100)  # type: ignore[arg-type]
        self.assertEqual(srv.paths, [])

    def test_invalid_ingest_url_does_not_break_youtube_charts_when_tiktok_off_or_on(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest import mock
        from teeny_hands import hand
        from teeny_hands.remake import charts

        yt_payload = {
            "items": [
                {
                    "id": "dQw4w9WgXcQ",
                    "snippet": {
                        "title": "A joyful dance tutorial",
                        "channelTitle": "StudioOne",
                        "publishedAt": "2026-12-25T10:00:00Z",
                        "categoryId": "24",
                        "liveBroadcastContent": "none",
                    },
                    "contentDetails": {"duration": "PT30S", "contentRating": {}},
                    "statistics": {"viewCount": "50000"},
                }
            ]
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "secrets").mkdir()
            for accounts, expected_tt_reason in (("", "off"), ("alice", "ingest")):
                (root / "secrets" / "teeny.env").write_text(
                    "INGEST_URL=ftp://ingest:8090\n"
                    "YOUTUBE_API_KEY=yt-fake-key\n"
                    f"REMAKE_TIKTOK_ACCOUNTS={accounts}\n",
                    encoding="utf-8",
                )
                with mock.patch.dict(os.environ, {"TEENY_ROOT": str(root), "TEENY_NOW": "1798196400"}):
                    hand._ENV_CACHE = None
                    try:
                        got = charts.top(slot=f"slot-{expected_tt_reason}", limit=5, fresh=True, get_json=lambda _u: yt_payload)
                    finally:
                        hand._ENV_CACHE = None
                self.assertEqual(len(got["candidates"]), 1)
                self.assertEqual(got["candidates"][0]["provider"], "youtube")
                tt_unavail = [u for u in got["unavailable"] if u["provider"] == "tiktok"]
                self.assertEqual(len(tt_unavail), 1)
                self.assertEqual(tt_unavail[0]["reason"], expected_tt_reason)


if __name__ == "__main__":
    unittest.main()
