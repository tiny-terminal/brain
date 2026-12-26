"""Safety tests for hands/meme gif-search (meme/giphy.py)."""

from __future__ import annotations

import http.client
import io
import json
import urllib.error
from unittest import mock

from .support import Scratch
from .test_giphy import FakeGiphy, KEY, gif
from teeny_hands import hand
from teeny_hands.meme import giphy


class GiphySafetyTest(Scratch):
    def setUp(self):
        super().setUp()
        self.env(GIPHY_API_KEY=KEY)

    def test_limit_rejects_booleans_floats_and_non_integers(self):
        fake = FakeGiphy(data=[gif("abc123")])
        for bad_limit in (True, False, 2.5, "5", None, [3], float("nan"), float("inf"), 10**100):
            with self.subTest(limit=bad_limit), self.assertRaises(hand.Refused) as caught:
                with mock.patch.object(giphy, "_get", fake):
                    giphy.search("robot", bad_limit)  # type: ignore[arg-type]
            self.assertEqual(caught.exception.detail["rule"], "query")
        self.assertEqual(fake.urls, [])

    def test_query_rejects_lone_surrogates_and_control_characters(self):
        fake = FakeGiphy(data=[gif("abc123")])
        for bad_query in ("robot \ud800", "\udfffdance", "robot\x00dance", "beep\x07boop", "test\x1b[31m"):
            with self.subTest(query=repr(bad_query)), self.assertRaises(hand.Refused) as caught:
                with mock.patch.object(giphy, "_get", fake):
                    giphy.search(bad_query, 5)
            self.assertEqual(caught.exception.detail["rule"], "query")
        self.assertEqual(fake.urls, [])

    def test_gif_id_with_trailing_newline_is_rejected_and_titles_scrub_surrogates(self):
        fake = FakeGiphy(data=[
            gif("abc123\n", url="https://giphy.com/gifs/abc123"),
            gif("ok1", title="hello \ud800 world\x00!"),
        ])
        with mock.patch.object(giphy, "_get", fake):
            out = giphy.search("robot", 8)
        self.assertEqual([g["id"] for g in out["gifs"]], ["ok1"])
        self.assertEqual(out["gifs"][0]["title"], "hello world !")
        self.assertEqual(out["dropped"], 1)
        # Returned payload encodes cleanly to UTF-8 JSON with ensure_ascii=False.
        encoded = json.dumps(out, ensure_ascii=False).encode("utf-8")
        self.assertIn(b"hello world !", encoded)

    def test_dropped_counts_only_inspected_items_not_unexamined_tail(self):
        fake = FakeGiphy(data=[gif(f"g{i}") for i in range(10)])
        with mock.patch.object(giphy, "_get", fake):
            out = giphy.search("robot", 3)
        self.assertEqual(len(out["gifs"]), 3)
        self.assertEqual(out["dropped"], 0)

    def test_get_closes_httperror_and_wraps_httpexception_without_leaking_key(self):
        fp = mock.MagicMock(spec=io.BytesIO)
        err = urllib.error.HTTPError(f"https://api.giphy.com/v1/gifs/search?api_key={KEY}", 403, "Forbidden", {}, fp)
        with mock.patch.object(giphy._OPENER, "open", side_effect=err):
            status, body = giphy._get(f"https://api.giphy.com/v1/gifs/search?api_key={KEY}")
        self.assertEqual((status, body), (403, b""))
        fp.close.assert_called_once()

        bad_http = http.client.InvalidURL(f"URL can't contain control characters: api_key={KEY}")
        with mock.patch.object(giphy._OPENER, "open", side_effect=bad_http):
            with self.assertRaises(hand.HandError) as caught:
                giphy.search("robot", 3)
        self.assertIn("could not reach Giphy (InvalidURL)", str(caught.exception))
        self.assertNotIn(KEY, str(caught.exception))

    def test_non_http_base_url_is_rejected(self):
        self.env(GIPHY_API_BASE="file:///etc")
        with self.assertRaises(hand.HandError):
            giphy.search("robot", 3)
