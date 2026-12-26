"""Regression tests for hands/lib/teeny_hands/gh/client.py."""

from __future__ import annotations

import http.client
import io
import json
import unittest
from unittest import mock
import urllib.error
import urllib.request

from . import support  # noqa: F401 - first: it puts hands/lib on sys.path
from teeny_hands import hand
from teeny_hands.gh import client


class Body(io.BytesIO):
    """An answer's body that honours read(n), and keeps what was asked of it
    and how many bytes it gave."""

    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self.asked: list[int | None] = []
        self.given = 0

    def read(self, n: int | None = -1) -> bytes:
        out = super().read(n)
        self.asked.append(n)
        self.given += len(out)
        return out


class GitHubClientSafetyTest(unittest.TestCase):
    def test_validate_base_rejects_plaintext_remote_userinfo_query_and_bad_urls(self):
        for bad in (
            "http://api.github.com",
            "ftp://localhost",
            "https:///repos",
            "https://user:pass@api.github.com",
            "https://@api.github.com",
            "https://api.github.com?x=1",
            "https://api.github.com#frag",
            "https://api.github.com?",
            "https://api.github.com:99999",
            "http://[not-an-ip]",
            "https://api.github.com\n",
        ):
            with self.subTest(url=bad):
                with self.assertRaises(hand.HandError):
                    client.GitHubApi(bad, "tok")
        self.assertEqual(client.GitHubApi("https://api.github.com/", "tok")._base, "https://api.github.com")
        self.assertEqual(client.GitHubApi("http://127.0.0.1:8080/", "tok")._base, "http://127.0.0.1:8080")

    def test_split_repo_rejects_trailing_newlines(self):
        self.assertEqual(client.split_repo("tiny-terminal/brain"), ("tiny-terminal", "brain"))
        with self.assertRaises(hand.HandError):
            client.split_repo("tiny-terminal/brain\n")
        with self.assertRaises(hand.HandError):
            client.split_repo("tiny-terminal\n/brain")

    def test_call_refuses_redirects_bounds_size_and_catches_http_and_recursion_errors(self):
        api = client.GitHubApi("https://api.github.com", "secret-tok")

        # 1. Redirect is not followed (returns 302 GitHubError via _NoRedirect opener)
        redir = urllib.error.HTTPError(
            "https://api.github.com/user", 302, "Found", {"Location": "https://evil.example"}, io.BytesIO(b"")
        )
        fake_opener = mock.MagicMock()
        fake_opener.open.side_effect = redir
        with mock.patch.object(urllib.request, "build_opener", return_value=fake_opener) as bo:
            with self.assertRaises(client.GitHubError) as ctx:
                api.call("GET", "/user")
            self.assertEqual(ctx.exception.status, 302)
            self.assertIs(bo.call_args.args[0], client._NoRedirect)

        # 2. Oversized response (valid JSON, so only the limit can refuse it) is read one byte past the limit, no further
        big_resp = Body(b'"' + b"x" * (client.MAX_RESPONSE_BYTES + 100_000) + b'"')
        fake_opener.open.side_effect = None
        fake_opener.open.return_value = big_resp
        with mock.patch.object(urllib.request, "build_opener", return_value=fake_opener):
            with self.assertRaises(client.GitHubError) as ctx:
                api.call("GET", "/user")
            self.assertIn("over", str(ctx.exception))
        self.assertEqual(big_resp.given, client.MAX_RESPONSE_BYTES + 1)
        for n in big_resp.asked:
            self.assertTrue(n is not None and 0 < n <= 65536, n)

        # 2a. An error's body is read up to its own limit: cut there, this one's message is no longer JSON
        big_error = Body(json.dumps({"message": "x" * client.MAX_ERROR_BYTES}).encode())
        fake_opener.open.side_effect = urllib.error.HTTPError("https://api.github.com/user", 502, "Bad Gateway", {}, big_error)
        with mock.patch.object(urllib.request, "build_opener", return_value=fake_opener):
            with self.assertRaises(client.GitHubError) as ctx:
                api.call("GET", "/user")
        self.assertEqual(str(ctx.exception), "GitHub GET /user answered 502")
        self.assertEqual((big_error.asked, big_error.given), ([client.MAX_ERROR_BYTES], client.MAX_ERROR_BYTES))

        # 2b. Truncated response (EOF with positive remaining Content-Length) raises GitHubError, never returns {}
        short_resp = mock.MagicMock()
        short_resp.__enter__.return_value = short_resp
        short_resp.length = 42
        short_resp.read.return_value = b""
        fake_opener.open.side_effect = None
        fake_opener.open.return_value = short_resp
        with mock.patch.object(urllib.request, "build_opener", return_value=fake_opener):
            with self.assertRaises(client.GitHubError) as ctx:
                api.call("GET", "/user")
            self.assertIn("closed", str(ctx.exception))

        # 3. http.client.HTTPException caught cleanly as GitHubError without URL leak
        fake_opener.open.side_effect = http.client.BadStatusLine("bad")
        with mock.patch.object(urllib.request, "build_opener", return_value=fake_opener):
            with self.assertRaises(client.GitHubError) as ctx:
                api.call("GET", "/user")
            self.assertNotIn("secret-tok", str(ctx.exception))

        # 4. RecursionError from json.loads caught as GitHubError
        ok_resp = mock.MagicMock()
        ok_resp.__enter__.return_value = ok_resp
        ok_resp.length = 0
        ok_resp.read.side_effect = [b"[]", b""]
        fake_opener.open.side_effect = None
        fake_opener.open.return_value = ok_resp
        with mock.patch.object(urllib.request, "build_opener", return_value=fake_opener),              mock.patch.object(json, "loads", side_effect=RecursionError("deep")):
            with self.assertRaises(client.GitHubError):
                api.call("GET", "/user")


if __name__ == "__main__":
    unittest.main()
