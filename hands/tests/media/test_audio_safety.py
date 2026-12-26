"""Safety regressions for media/audio.py: huge integers in alignment/transcript
timestamps, multi-word v3 [tags] and decreasing character times in words_of(),
non-finite FILM_VOICE_STABILITY settings, and tag-only narration prompts."""

from __future__ import annotations

import unittest

from .test_audio import AudioCase, MP3, alignment
from teeny_hands import hand
from teeny_hands.media import audio


class AudioSafetyTest(AudioCase):
    def test_huge_integer_timestamps_do_not_raise_overflow_error(self):
        al = alignment("hi")
        al["character_end_times_seconds"][0] = 10**400
        self.assertEqual(audio.words_of(al), [])

        self.api.transcript = [
            {"text": "bad", "start": 0, "end": 10**400, "type": "word"},
            {"text": "good", "start": 0.1, "end": 0.4, "type": "word"},
        ]
        got = audio.transcribe(MP3, api=self.api)
        self.assertEqual(got["words"], [{"text": "good", "start": 0.1, "end": 0.4}])

    def test_multi_word_tags_and_decreasing_character_times_in_words_of(self):
        tagged = audio.words_of(alignment("[clears throat] hello there"))
        self.assertEqual([w["text"] for w in tagged], ["hello", "there"])

        backwards_chars = {
            "characters": ["a", "b"],
            "character_start_times_seconds": [0.5, 0.2],
            "character_end_times_seconds": [0.6, 0.3],
        }
        self.assertEqual(audio.words_of(backwards_chars), [])

    def test_non_finite_stability_falls_back_and_tag_only_text_is_refused(self):
        for raw in ("nan", "inf", "-inf"):
            (self.tmp_root() / "secrets" / "teeny.env").write_text(
                f"DRY_RUN=0\nFILM_VOICE_STABILITY={raw}\n"
            )
            hand._ENV_CACHE = None
            self.assertEqual(audio.stability("eleven_multilingual_v2"), audio.STABILITY_DEFAULT)

        with self.assertRaises(hand.Refused) as ctx:
            audio.speak("[laughs] [sighs]", api=self.api)
        self.assertEqual(ctx.exception.detail["rule"], "body")
        self.assertEqual(self.api.sent, [])

    def tmp_root(self):
        from pathlib import Path
        import os

        return Path(os.environ["TEENY_ROOT"])


if __name__ == "__main__":
    unittest.main()
