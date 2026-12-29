"""Safety regressions for media/figures.py: malformed Wikipedia/Wikidata JSON
shapes, non-string figure names, corrupt or path-traversing cache notes, and
stale extension cleanup in keep_stylised()."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teeny_hands import hand
from teeny_hands.media import figures

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 32


class FiguresSafetyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("DRY_RUN=0\n")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = "1789369200"
        hand._ENV_CACHE = None

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_malformed_wikidata_and_wikipedia_shapes_return_clean_miss(self):
        summary = {"type": "standard", "wikibase_item": "Q42", "thumbnail": "not-a-dict"}
        bad_entities = [
            [],
            {"entities": []},
            {"entities": {"Q42": {"claims": {"P31": [{"mainsnak": {"datavalue": {"value": None}}}]}}}},
            {"entities": {"Q42": {"claims": {"P31": [{"mainsnak": {"datavalue": {"value": "Q5"}}}]}}}},
            {"entities": {"Q42": {"claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": ["Q5"]}}}}]}}}},
        ]
        for entity_payload in bad_entities:
            def fake_get(url, limit, timeout=30.0, payload=entity_payload):
                if "wikipedia.org" in url:
                    return json.dumps(summary).encode()
                return json.dumps(payload).encode()

            with mock.patch.object(figures, "_get", fake_get):
                out = figures._look_up("Douglas Adams")
            self.assertIn("why", out)

        human_entity = {"entities": {"Q42": {"claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}]}}}}

        def fake_get_bad_thumb(url, limit, timeout=30.0):
            if "wikipedia.org" in url:
                return json.dumps(summary).encode()
            return json.dumps(human_entity).encode()

        with mock.patch.object(figures, "_get", fake_get_bad_thumb):
            out2 = figures._look_up("Douglas Adams")
        self.assertEqual(out2["why"], "has no photo on Wikipedia")

    def test_non_string_names_and_corrupt_or_traversing_cache_notes_are_safe(self):
        calls = []
        with mock.patch.object(figures, "_get", lambda *a, **k: calls.append(a) or b"{}"):
            self.assertEqual(figures.portrait(None), {"name": "", "why": "is no name"})  # type: ignore[arg-type]
            self.assertIsNone(figures.stylised(None))  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                figures.keep_stylised(None, PNG_BYTES)  # type: ignore[arg-type]
        self.assertEqual(calls, [])

        folder = self.root / "state" / "media" / "figures"
        folder.mkdir(parents=True, exist_ok=True)
        note = folder / f"{figures._key('Ada Lovelace')}.json"
        for bad_note in (
            {"at": "not-a-number", "file": "../../secrets/teeny.env"},
            {"at": "inf", "file": "../../secrets/teeny.env"},
            {"at": hand.now(), "file": "../../secrets/teeny.env"},
            {"at": hand.now(), "file": 123},
        ):
            note.write_text(json.dumps(bad_note))
            with mock.patch.object(figures, "_look_up", lambda n: {"name": n, "why": "offline", "retry": True}):
                got = figures.portrait("Ada Lovelace")
            self.assertEqual(got, {"name": "Ada Lovelace", "why": "offline"})

    def test_keep_stylised_removes_stale_other_extensions(self):
        jpg_path = figures.keep_stylised("Ada Lovelace", JPG_BYTES)
        self.assertEqual(figures.stylised("Ada Lovelace"), jpg_path)
        png_path = figures.keep_stylised("Ada Lovelace", PNG_BYTES)
        self.assertEqual(figures.stylised("Ada Lovelace"), png_path)
        self.assertFalse(jpg_path.exists())


if __name__ == "__main__":
    unittest.main()
