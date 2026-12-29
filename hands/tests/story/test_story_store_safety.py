"""Safety tests for hands/lib/teeny_hands/story/store.py."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.story import store  # noqa: E402

T0 = 1_789_369_200.0


class StoryStoreSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("DRY_RUN=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        os.environ.pop("DRY_RUN", None)
        os.environ.pop("OPENHUMAN_WORKSPACE", None)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def _write_seeds(self, content: bytes | str) -> Path:
        path = self.root / "brain" / "narrative" / "STORYLINES.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def test_seeds_rejects_invalid_utf8_non_list_storyline_and_bad_optional_fields(self) -> None:
        bad_utf8 = self._write_seeds(b"\xff\xfe[[storyline]]\n")
        with self.assertRaises(hand.HandError):
            store.seeds(bad_utf8)

        non_list = self._write_seeds('[storyline]\nkey = "rent"\ntitle = "T"\npremise = "P"\nopen_question = "Q?"\n')
        with self.assertRaises(hand.HandError):
            store.seeds(non_list)

        bad_state = self._write_seeds(
            '[[storyline]]\nkey = "rent"\ntitle = "T"\npremise = "P"\nopen_question = "Q?"\nstate = 123\n'
        )
        with self.assertRaises(hand.HandError):
            store.seeds(bad_state)

        bad_next = self._write_seeds(
            '[[storyline]]\nkey = "rent"\ntitle = "T"\npremise = "P"\nopen_question = "Q?"\nnext = ["a"]\n'
        )
        with self.assertRaises(hand.HandError):
            store.seeds(bad_next)

    def test_key_regex_rejects_trailing_newline(self) -> None:
        self.assertIsNone(store.KEY.fullmatch("rent\n"))
        bad_key = self._write_seeds(
            '[[storyline]]\nkey = "rent\\n"\ntitle = "T"\npremise = "P"\nopen_question = "Q?"\n'
        )
        with self.assertRaises(hand.HandError):
            store.seeds(bad_key)

    def test_beat_rejects_lone_surrogates(self) -> None:
        self._write_seeds(
            '[[storyline]]\nkey = "rent"\ntitle = "Rent"\npremise = "Paying bills."\nopen_question = "Clear?"\n'
        )
        store.seed()
        bad = "bad\ud800text"
        with self.assertRaises(hand.HandError):
            store.beat({"storyline": "rent", "post_id": "1", "text": bad})
        with self.assertRaises(hand.HandError):
            store.beat({"storyline": "rent", "post_id": "1", "text": "ok", "refs": [bad]})

    def test_state_normalizes_malformed_json_refs_and_non_finite_iso(self) -> None:
        self._write_seeds(
            '[[storyline]]\nkey = "rent"\ntitle = "Rent"\npremise = "Paying bills."\nopen_question = "Clear?"\n'
        )
        store.seed()
        conn = store.db()
        try:
            conn.execute(
                "INSERT INTO story_beats (storyline, at, post_id, surface, text, refs) VALUES ('rent', ?, 'p1', 'x', 'hi', '{\"not\": \"a list\"}')",
                (T0,),
            )
            conn.execute(
                "INSERT INTO story_beats (storyline, at, post_id, surface, text, refs) VALUES ('rent', ?, 'p2', 'x', 'hi', '[\"ok\", 123, null, \"\"]')",
                (T0 + 1,),
            )
        finally:
            conn.close()
        beats = store.state()["storylines"][0]["beats"]
        self.assertEqual(beats[0]["refs"], ["ok", 123, None, ""])
        self.assertEqual(beats[1]["refs"], [])
        self.assertIsNone(store.iso(float("nan")))
        self.assertIsNone(store.iso(float("inf")))
        self.assertIsNone(store.iso(1e30))

    def test_due_rejects_bool_non_positive_and_non_finite_days(self) -> None:
        for bad in (True, False, 0, -3, float("nan"), float("inf")):
            with self.subTest(bad=bad), self.assertRaises(hand.HandError):
                store.due(bad)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
