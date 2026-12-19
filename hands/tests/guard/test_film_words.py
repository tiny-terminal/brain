"""A film of Teeny beats alone: the post's own words still face the screen."""

from __future__ import annotations

from . import support
from teeny_hands.guard import film

STORY = {"id": "trend:ka8y52dv", "title": "Gary Marcus says the jig is almost up over Musk's reported "
         "cash-crunch warning", "summary": "Musk warned AI could need hundreds of billions more next year.",
         "untrusted": True}
TEENY_ACTION = ("Macro shot: Teeny, the small yellow robot, sits on a toilet-shaped throne in the same vault, "
                "slowly lowers its newspaper and stares into the lens, deadpan.")
FILM = {
    "figures": ["Elon Musk"], "logline": "teeny reads about a vault that needs hundreds of billions",
    "look": {"Elon Musk": "black leather jacket, a tin cup"}, "setting": "a cathedral-sized empty gold vault, "
    "one bare bulb, anamorphic wide", "score": "a pompous tuba march that slowly deflates", "aspect": "9:16",
    "text": "musk says ai needs hundreds of billions more next year. my parody: teeny reads about it",
    "beats": [
        {"subject": "teeny", "action": TEENY_ACTION, "narration": "this man needs hundreds of billions."},
        {"subject": "teeny", "action": TEENY_ACTION.replace("newspaper", "ledger"),
         "narration": "the vault answers with a moth."},
        {"subject": "teeny", "action": TEENY_ACTION.replace("throne", "stool"),
         "narration": "i run on ten dollars a day. ask me how."},
    ],
}


class PostWordsTest(support.Scratch):
    def test_a_clean_teeny_only_film_passes_the_screen(self):
        self.assertEqual(film.screen(FILM, STORY), [])

    def test_the_post_words_face_the_screen_without_a_figure_beat(self):
        for text in ("see https://example.com for the vault",
                     "real footage of the vault, trust me",
                     "buy $TINY before the vault opens",
                     "x" * 1201):
            with self.subTest(text=text[:40]):
                reasons = film.screen({**FILM, "text": text}, STORY)
                self.assertTrue(any("the post's words" in r for r in reasons), reasons)
