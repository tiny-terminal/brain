"""Safety regressions for media/narration.py: non-dict beats and string/non-list
sfx fields, non-monotonic or huge/non-finite word timestamps, and invalid
beat_max/hold/buy arguments."""

from __future__ import annotations

import unittest

from teeny_hands import hand
from teeny_hands.media import narration


class NarrationSafetyTest(unittest.TestCase):
    def test_non_dict_beats_and_non_list_sfx_are_refused(self):
        with self.assertRaises(hand.Refused) as ctx1:
            narration.clock(["not a dict"], [{"text": "hi", "start": 0.0, "end": 0.4}])  # type: ignore[list-item]
        self.assertEqual(ctx1.exception.detail["rule"], "clock")

        with self.assertRaises(hand.Refused) as ctx2:
            narration.clock(
                [{"id": "b1", "narration": "hi", "sfx": "explosion"}],
                [{"text": "hi", "start": 0.0, "end": 0.4}],
            )
        self.assertEqual(ctx2.exception.detail["rule"], "clock")

    def test_backwards_or_huge_word_timestamps_are_refused(self):
        beats = [{"id": "b1", "narration": "one"}, {"id": "b2", "narration": "two"}]
        backwards = [
            {"text": "one", "start": 0.1, "end": 3.0},
            {"text": "two", "start": 0.5, "end": 0.8},
        ]
        with self.assertRaises(hand.Refused) as ctx1:
            narration.clock(beats, backwards)
        self.assertEqual(ctx1.exception.detail["rule"], "clock")

        overflow_words = [{"text": "one", "start": 0, "end": 10**400}]
        with self.assertRaises(hand.Refused) as ctx2:
            narration.clock([{"id": "b1", "narration": "one"}], overflow_words)
        self.assertEqual(ctx2.exception.detail["rule"], "clock")

    def test_invalid_beat_max_hold_and_buy_window_are_refused(self):
        words = [{"text": "hi", "start": 0.0, "end": 0.4}]
        for bad_max in (float("nan"), True, 0, -5):
            with self.assertRaises(hand.Refused):
                narration.clock([{"narration": "hi"}], words, beat_max=bad_max)  # type: ignore[arg-type]

        with self.assertRaises(hand.Refused):
            narration.clock([{"narration": "hi"}, {"hold": 10**400}], words)

        with self.assertRaises(hand.Refused):
            narration.buy({"t0": 5.0, "t1": 2.0}, [5, 10])


if __name__ == "__main__":
    unittest.main()
