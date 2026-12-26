"""Safety tests for hands/meme templates and template (meme/templates.py)."""

from __future__ import annotations

import http.client
import io
import urllib.error
from unittest import mock

from .test_templates import Service
from pillow_support import needs_pillow
from teeny_hands import hand
from teeny_hands.meme import templates


@needs_pillow
class TemplatesSafetyTest(Service):
    def test_listing_rejects_booleans_negatives_non_ints_and_invalid_queries(self):
        for bad_limit in (True, False, 0, -1, 1.5, "5", None, 1e310):
            with self.subTest(limit=bad_limit), self.assertRaises(hand.Refused) as caught:
                templates.listing(None, bad_limit)  # type: ignore[arg-type]
            self.assertEqual(caught.exception.detail["rule"], "limit")

        for bad_query in (123, ["drake"], "drake \ud800", "drake\x00", "drake\x07"):
            with self.subTest(query=repr(bad_query)), self.assertRaises(hand.Refused) as caught:
                templates.listing(bad_query, 10)  # type: ignore[arg-type]
            self.assertEqual(caught.exception.detail["rule"], "query")

    def test_render_rejects_surrogates_and_control_characters_in_alt(self):
        for dry in (0, 1):
            self.env(DRY_RUN=dry)
            for bad_alt in ("drake \ud800", "\udfffmeme", "alt\x00null", "alt\x07bell"):
                with self.subTest(dry=dry, alt=repr(bad_alt)), self.assertRaises(hand.Refused) as caught:
                    templates.render({"template": "drake", "lines": ["a", "b"], "alt": bad_alt})
                self.assertEqual(caught.exception.detail["rule"], "alt")
        self.assertEqual(self.fake.posted, [])

    def test_render_blocks_path_traversal_and_control_chars_in_service_image_url(self):
        for bad_url in (
            "http://localhost:5000/images/../templates/",
            "http://localhost:5000/images/%2e%2e/templates/",
            "http://localhost:5000/images/",
            "http://localhost:5000/images/drake/a.png HTTP/1.1\r\nHost: evil",
            "http://localhost:5000/images/drake/a\x00.png",
            "http://localhost:5000/images/drake/a\ud800.png",
        ):
            with self.subTest(url=repr(bad_url)):
                with mock.patch.object(templates, "_json", side_effect=[
                    (200, {"id": "drake", "name": "Drakeposting", "lines": 2, "overlays": 1}),
                    (201, {"url": bad_url}),
                ]):
                    with self.assertRaises(hand.HandError) as caught:
                        templates.render({"template": "drake", "lines": ["a", "b"]})
                    self.assertIn("not an image's", str(caught.exception))
        self.assertEqual(self.fake.fetched, [])

    def test_non_json_404_still_refuses_unknown_template_rather_than_crashing(self):
        with mock.patch.object(templates, "_open", return_value=(404, "text/html", b"<html>404 Not Found</html>")):
            with self.assertRaises(hand.Refused) as caught:
                templates.render({"template": "missing", "lines": ["a"]})
            self.assertEqual(caught.exception.detail["rule"], "template")

    def test_open_closes_httperror_wraps_httpexception_and_rejects_non_http_url(self):
        fp = mock.MagicMock(spec=io.BytesIO)
        fp.read.return_value = b'{"error": "nope"}'
        err = urllib.error.HTTPError(f"{self.fake.url}/templates/nope", 404, "Not Found", {}, fp)
        with mock.patch.object(templates._OPENER, "open", side_effect=err):
            status, _, raw = templates._open("GET", "/templates/nope")
        self.assertEqual((status, raw), (404, b'{"error": "nope"}'))
        fp.close.assert_called_once()

        with mock.patch.object(templates._OPENER, "open", side_effect=http.client.BadStatusLine("bad")):
            with self.assertRaises(hand.HandError) as caught:
                templates.listing(None, 5)
            self.assertEqual(caught.exception.detail.get("rule"), "service")

        self.env(MEMEGEN_URL="file:///etc")
        with self.assertRaises(hand.HandError) as caught:
            templates.listing(None, 5)
        self.assertEqual(caught.exception.detail.get("rule"), "service")
