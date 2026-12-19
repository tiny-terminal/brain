"""hands/rent evidence download: a Content-Length that is not a plain number.

`_download` reads the file host's Content-Length to check the download
arrived whole. `str.isdigit()` is wider than `int()`: "²" passes it and
then raises, as does a digit string past Python's conversion limit, so a
host answering either made a fully-downloaded evidence file get thrown away
and recorded as an error. A declared length that is not plain ASCII digits
is unknown, not a failure: the bytes that arrived are the file.
"""

from __future__ import annotations

import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from rent.support import Scratch
from teeny_hands import hand
from teeny_hands.rent import actions


class _FileHost:
    """A loopback host answering one body under a chosen Content-Length."""

    def __init__(self, declared: str, body: bytes = b"hello") -> None:
        self.body = body
        declared_value = declared

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # noqa: ANN001, ANN202, D102
                pass

            def do_GET(self):  # noqa: ANN202, D102
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", declared_value)
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class DownloadTest(Scratch):
    def _download(self, declared: str, body: bytes = b"hello") -> tuple[int | None, Path, str | None]:
        host = _FileHost(declared, body)
        self.addCleanup(host.close)
        self.configure(RENTAHUMAN_API_BASE=host.base)
        dest = self.root / "evidence.bin"
        try:
            return actions._download(host.base + "/file", dest), dest, None
        except Exception as exc:  # noqa: BLE001 - the test names what escaped
            return None, dest, f"{type(exc).__name__}: {exc}"

    def test_a_superscript_content_length_is_unknown_not_an_error(self) -> None:
        size, dest, error = self._download("\u00b2")
        self.assertIsNone(error, error)
        self.assertEqual(size, 5)
        self.assertEqual(dest.read_bytes(), b"hello")

    def test_a_non_numeric_content_length_is_unknown(self) -> None:
        size, dest, error = self._download("abc")
        self.assertIsNone(error, error)
        self.assertEqual(size, 5)
        self.assertEqual(dest.read_bytes(), b"hello")

    def test_a_short_body_against_a_plain_declared_length_still_refuses(self) -> None:
        size, dest, error = self._download("100")
        self.assertIsNone(size)
        self.assertEqual(error, "HandError: an evidence file ended before its declared length")
        self.assertFalse(dest.exists())

    def test_evidence_keeps_a_file_whose_host_answers_a_superscript_length(self) -> None:
        host = _FileHost("\u00b2")
        self.addCleanup(host.close)
        self.configure(RENTAHUMAN_API_BASE=host.base)
        saved = actions._evidence({"id": 1}, {"id": "s1", "attempt": {"used": 0}, "files": [
            {"url": host.base + "/file", "type": "screenshot", "contentType": "image/png"}]})
        self.assertEqual(len(saved), 1)
        self.assertNotIn("error", saved[0])
        self.assertEqual(saved[0]["bytes"], 5)


if __name__ == "__main__":
    unittest.main()
