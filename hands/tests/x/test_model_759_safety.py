"""Safety tests for teeny_hands.x.model: malformed attachments/includes, boolean IDs, negative metrics, and lone UTF-16 surrogates."""

from __future__ import annotations

import unittest

from . import support  # noqa: F401
from teeny_hands.x import model


class XModelSafety759Test(unittest.TestCase):
    def test_to_posts_survives_non_mapping_attachments_and_unhashable_ids(self) -> None:
        posts = model.to_posts(
            [
                {
                    "id": "10",
                    "text": "hello",
                    "author_id": ["unhashable"],
                    "attachments": ["not-a-dict"],
                    "public_metrics": {"like_count": -5, "reply_count": True, "repost_count": 4},
                },
                {
                    "id": "11",
                    "text": "with media",
                    "attachments": {"media_keys": [{"bad": 1}, "m1"]},
                },
            ],
            {
                "users": [{"id": {"bad": 1}, "username": "x"}, {"id": "42", "username": "alice"}],
                "media": [{"media_key": ["bad"], "type": "photo"}, {"media_key": "m1", "type": "photo", "url": "https://img/1.png"}],
            },
        )
        self.assertEqual(len(posts), 2)
        self.assertNotIn("authorId", posts[0])
        self.assertEqual(posts[0]["metrics"], {"id": "10", "likes": 0, "replies": 0, "reposts": 4, "quotes": 0})
        self.assertEqual(posts[1]["media"], [{"type": "photo", "url": "https://img/1.png"}])

    def test_user_and_identity_converters_reject_boolean_or_container_ids(self) -> None:
        for bad_id in (True, False, "", [], {"id": "1"}):
            self.assertIsNone(model.to_user({"id": bad_id}, "fallback"))
            self.assertIsNone(model.to_looked_up_user({"id": bad_id}))
            self.assertIsNone(model.to_identity({"id": bad_id}, "fallback"))
        self.assertEqual(model.to_user({"id": "7", "username": 123}, "fallback"), {"id": "7", "username": "fallback"})

    def test_utf16_length_counts_lone_surrogates_without_unicode_encode_error(self) -> None:
        self.assertEqual(model.utf16_length("hi"), 2)
        self.assertEqual(model.utf16_length("🦀"), 2)
        self.assertEqual(model.utf16_length("a\ud800b"), 3)


if __name__ == "__main__":
    unittest.main()
