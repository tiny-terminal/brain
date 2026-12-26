"""Safety tests for hands/meme caption, comic, listing, and get (meme/memes.py)."""

from __future__ import annotations

import json
import os
import warnings
from unittest import mock

from .support import Scratch
from pillow_support import needs_pillow
from teeny_hands import hand
from teeny_hands.media import assets
from teeny_hands.meme import memes


@needs_pillow
class MemesSafetyTest(Scratch):
    def test_alt_rejects_lone_surrogates_and_control_characters_in_live_and_dry_run(self):
        pic = self.picture("flat.png")
        for dry in (0, 1):
            self.env(DRY_RUN=dry)
            for bad_alt in ("robot \ud800", "\udfffheart", "robot\x00alt", "bell\x07alt", "line1\x1b[31m"):
                with self.subTest(dry=dry, alt=repr(bad_alt)):
                    with self.assertRaises(hand.Refused) as cap_err:
                        memes.caption({"image": pic, "top": "hello", "alt": bad_alt})
                    self.assertEqual(cap_err.exception.detail["rule"], "alt")
                    with self.assertRaises(hand.Refused) as com_err:
                        memes.comic({"panels": [{"image": pic, "caption": "one"}, {"image": pic, "caption": "two"}],
                                     "alt": bad_alt})
                    self.assertEqual(com_err.exception.detail["rule"], "alt")

    def test_get_and_listing_reject_booleans_negatives_non_ints_and_huge_sqlite_overflow(self):
        pic = self.picture("flat.png")
        made = memes.caption({"image": pic, "top": "hello"})["asset"]
        self.assertEqual(made["id"], 1)

        for bad_id in (True, False, 0, -1, 1.5, "1", None, 10**40, 10**400, -(10**40)):
            with self.subTest(asset_id=bad_id), self.assertRaises(hand.Refused):
                memes.get(bad_id)  # type: ignore[arg-type]

        for bad_limit in (True, False, 0, -1, -50, 2.5, "5", None, 10**40, 10**400):
            with self.subTest(limit=bad_limit), self.assertRaises(hand.Refused) as caught:
                memes.listing(bad_limit)  # type: ignore[arg-type]
            self.assertEqual(caught.exception.detail["rule"], "limit")

    def test_save_cleans_up_part_file_and_marks_row_failed_when_replace_fails(self):
        pic = self.picture("flat.png")
        with mock.patch.object(os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(hand.HandError):
                memes.caption({"image": pic, "top": "hello"})
        self.assertEqual(list((self.root / "state" / "media").glob("*.part")), [])
        self.assertEqual(list((self.root / "state" / "media").glob("meme-*")), [])
        conn = assets._db()
        try:
            row = conn.execute("SELECT status, error FROM media_assets ORDER BY id DESC LIMIT 1").fetchone()
            self.assertEqual(row["status"], "failed")
            self.assertIn("OSError", row["error"])
        finally:
            conn.close()
        self.assertEqual(memes.listing(5)["made_today"], 0)

    def test_animated_image_refusal_leaks_no_unclosed_file_warning(self):
        from PIL import Image

        frames = [Image.new("RGB", (300, 300), c) for c in ((255, 0, 0), (0, 255, 0))]
        frames[0].save(self.root / "state/media/anim.gif", save_all=True, append_images=frames[1:])
        with warnings.catch_warnings(record=True) as caught_warnings:
            warnings.simplefilter("always", ResourceWarning)
            with self.assertRaises(hand.Refused) as caught:
                memes.caption({"image": "state/media/anim.gif", "top": "hi"})
            self.assertEqual(caught.exception.detail["rule"], "source")
        resource_warnings = [w for w in caught_warnings if issubclass(w.category, ResourceWarning)]
        self.assertEqual(resource_warnings, [])

    def test_public_scrubs_lone_surrogates_and_handles_bytes_or_corrupt_detail(self):
        row = {
            "id": 7, "kind": "meme", "status": "done", "purpose": "post",
            "prompt": "bad \ud800 prompt", "model": "compositor", "path": "state/media/meme-7.png",
            "error": None, "alt": "alt \udfff", "cost_micro": 0, "estimated": 0,
            "source_id": None, "detail": b"not-a-str",
        }

        class FakeRow(dict):
            def keys(self):
                return super().keys()

        cleaned = memes.public(FakeRow(row))
        self.assertIsNone(cleaned["detail"])
        self.assertEqual(cleaned["prompt"], "bad \ufffd prompt")
        self.assertEqual(cleaned["alt"], "alt \ufffd")
        json.dumps(cleaned, ensure_ascii=False).encode("utf-8")
