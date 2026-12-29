"""Safety tests for teeny_hands.media.surplus: host-confusion API key leak
prevention, download scheme/query enforcement, NaN/Inf/surrogate JSON body
handling, multipart header sanitization, and billed/limit/timeout bounds."""

from __future__ import annotations

import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE.parent.parent / "lib") not in sys.path:
    sys.path.insert(0, str(HERE.parent.parent / "lib"))

from teeny_hands.media import surplus  # noqa: E402
from teeny_hands.media.surplus import Surplus, SurplusError  # noqa: E402


class _FakeResponse:
    def __init__(self, body: bytes, headers: dict[str, str] | None = None) -> None:
        self._buf = io.BytesIO(body)
        self.headers = headers or {}

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args) -> None:
        pass


class SurplusSafetyTest(unittest.TestCase):
    def test_host_confusion_and_non_https_downloads_never_leak_api_key(self) -> None:
        api = Surplus(key="inf_secret_key_DO_NOT_LEAK", base="https://api.surplusintelligence.ai")
        for bad in (
            ".attacker.example/v1/steal",
            "@attacker.example/v1/steal",
            "//attacker.example/v1/steal",
            "http://api.surplusintelligence.ai/v1/media/1",
            "http://cdn.attacker.example/clip.mp4",
            "file:///etc/passwd",
            "ftp://cdn.attacker.example/clip.mp4",
            "/v1/media/1\r\nX-Injected: 1",
            "/v1/media/\x00bad",
            "",
        ):
            with self.subTest(bad=bad), self.assertRaises(SurplusError):
                api.download(bad, limit=1024)
        for bad_path in ("v1/models", ".evil.example/x", "//evil.example/x", "/v1/x\nfoo", "/v1/x y"):
            with self.subTest(bad_path=bad_path), self.assertRaises(SurplusError):
                api.call("GET", bad_path)

    def test_same_host_download_preserves_query_and_external_https_strips_key(self) -> None:
        api = Surplus(key="inf_secret_key", base="https://api.surplusintelligence.ai")
        seen: list[tuple[str, dict[str, str]]] = []

        def fake_open(req, timeout=None):
            seen.append((req.full_url, {k.lower(): v for k, v in req.header_items()}))
            return _FakeResponse(b"ok", {"content-length": "2"})

        with mock.patch.object(surplus._OPENER, "open", side_effect=fake_open):
            out1 = api.download("https://api.surplusintelligence.ai/v1/media/artifacts/9?token=abc&v=2", limit=100)
            out2 = api.download("https://cdn.example.com/signed/video.mp4?sig=xyz", limit=100)

        self.assertEqual((out1, out2), (b"ok", b"ok"))
        self.assertEqual(seen[0][0], "https://api.surplusintelligence.ai/v1/media/artifacts/9?token=abc&v=2")
        self.assertEqual(seen[0][1].get("authorization"), "Bearer inf_secret_key")
        self.assertEqual(seen[1][0], "https://cdn.example.com/signed/video.mp4?sig=xyz")
        self.assertNotIn("authorization", seen[1][1])

    def test_malformed_redirect_locations_are_refused(self) -> None:
        api = Surplus(key="inf_secret_key", base="https://api.surplusintelligence.ai")
        for loc in ("https://", "https:///no-host", "http://cdn.example.com/a", "https://cdn.example.com/a\r\nB:1"):
            err = urllib.error.HTTPError("https://api.surplusintelligence.ai/v1/a", 302, "Found", {"location": loc}, None)
            with self.subTest(loc=loc), mock.patch.object(surplus._OPENER, "open", side_effect=err):
                with self.assertRaises(SurplusError):
                    api.download("/v1/a", limit=100)

    def test_nan_inf_huge_billed_and_lone_surrogates_are_handled_safely(self) -> None:
        api = Surplus(key="inf_secret_key", base="https://api.surplusintelligence.ai")
        for bad_body in ({"p": float("nan")}, {"p": float("inf")}, {"p": float("-inf")}, {"p": 1e310 * 10}, {"s": {1}}):
            with self.subTest(bad_body=bad_body), self.assertRaises(SurplusError):
                api.call("POST", "/v1/images/edits", body=bad_body)

        captured: list[bytes] = []

        def fake_open(req, timeout=None):
            captured.append(req.data)
            payload = json.dumps({"text": "clean\ud800out"}).encode("utf-8", "surrogatepass")
            # Valid JSON with escaped lone surrogate returned by upstream:
            raw = b'{"text": "clean\\ud800out"}'
            return _FakeResponse(raw, {"content-length": str(len(raw))})

        with mock.patch.object(surplus._OPENER, "open", side_effect=fake_open):
            ans = api.call("POST", "/v1/chat", body={"prompt": "hi\ud800there"})
        self.assertEqual(json.loads(captured[0].decode("utf-8")), {"prompt": "hi\ufffdthere"})
        self.assertEqual(ans, {"text": "clean\ufffdout"})
        ans["text"].encode("utf-8")

        for bad_cost in ("-50", "-1", "²", "10" + "0" * 400, "NaN", "inf", "", None):
            self.assertIsNone(surplus._billed(bad_cost))  # type: ignore[arg-type]
        self.assertEqual(surplus._billed("72000"), 72000)

    def test_multipart_crlf_quotes_surrogates_and_limit_timeout_bounds(self) -> None:
        body = surplus._multipart(
            "b1",
            {'bad"name\r\nInjected: 1': "val\ud800"},
            ('evil"\r\nX:2.mp3', b"123", "audio/mpeg\r\nY:3"),
        )
        text = body.decode("utf-8")
        self.assertNotIn("\r\nInjected:", text)
        self.assertNotIn("\r\nX:2", text)
        self.assertNotIn("\r\nY:3", text)
        self.assertIn("val\ufffd", text)

        api = Surplus(key="inf_secret_key")
        for bad_timeout in (True, False, 0, -1.0, float("nan"), float("inf")):
            with self.assertRaises(SurplusError):
                api.call("GET", "/v1/ok", timeout=bad_timeout)  # type: ignore[arg-type]
        for bad_limit in (True, False, -1, "100"):
            with self.assertRaises(SurplusError):
                api.download("/v1/ok", limit=bad_limit)  # type: ignore[arg-type]

        resp = _FakeResponse(b"abc", {"content-length": "²"})
        self.assertEqual(surplus._whole(resp, 10), b"abc")


if __name__ == "__main__":
    unittest.main()
