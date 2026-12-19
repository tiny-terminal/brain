"""Jupiter's quote transport: a redirect is not followed (it would carry
the x-api-key header to whatever host it names), an answer too large to
be a quote is refused without reading it all, and an answer nested too
deeply is unreadable, not a crash."""

from __future__ import annotations

import unittest
import urllib.error
import urllib.request
from unittest import mock

from teeny_hands import hand
from teeny_hands.wallet import jupiter


class _Answer:
    def __init__(self, body: bytes):
        self.body = body
        self.read_sizes: list[int] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size: int = -1) -> bytes:
        self.read_sizes.append(size)
        return self.body if size < 0 else self.body[:size]


class _Opener:
    def __init__(self, answer=None, error=None):
        self.answer, self.error = answer, error
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return self.answer


def quote_with(opener):
    settings = {"JUPITER_QUOTE_URL": None, "JUPITER_API_KEY": "fake-key"}
    with mock.patch.object(jupiter.hand, "setting", side_effect=lambda name, default=None: settings.get(name, default)), \
            mock.patch.object(jupiter, "_OPENER", opener):
        return jupiter.quote("inputMint", "outputMint", 1000, 50)


class QuoteTransport(unittest.TestCase):
    def test_a_redirect_is_not_followed_with_the_key(self):
        handlers = [h for h in jupiter._OPENER.handlers
                    if isinstance(h, urllib.request.HTTPRedirectHandler)]
        self.assertTrue(handlers)
        for handler in handlers:
            self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "https://elsewhere.example/"))
        opener = _Opener(error=urllib.error.HTTPError(
            jupiter.QUOTE_URL, 302, "Found", {}, None))
        with self.assertRaises(hand.HandError) as caught:
            quote_with(opener)
        self.assertIn("HTTP 302", str(caught.exception))
        self.assertNotIn("fake-key", str(caught.exception))

    def test_an_answer_too_large_to_be_a_quote_is_refused_bounded(self):
        answer = _Answer(b"x" * (jupiter.MAX_ANSWER_BYTES + 10))
        with self.assertRaises(hand.HandError) as caught:
            quote_with(_Opener(answer=answer))
        self.assertIn("too large", str(caught.exception))
        self.assertEqual(answer.read_sizes, [jupiter.MAX_ANSWER_BYTES + 1])

    def test_an_answer_nested_too_deeply_is_unreadable_not_a_crash(self):
        answer = _Answer(b"[" * 10000 + b"]" * 10000)
        with self.assertRaises(hand.HandError):
            quote_with(_Opener(answer=answer))

    def test_a_plain_quote_still_reads(self):
        answer = _Answer(b'{"outAmount": "42"}')
        self.assertEqual(quote_with(_Opener(answer=answer)), {"outAmount": "42"})


if __name__ == "__main__":
    unittest.main()
