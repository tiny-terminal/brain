"""Safety tests for hands/lib/teeny_hands/telegram/{actions,inbox}.py."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.rest import RestError  # noqa: E402
from teeny_hands.telegram import actions, inbox  # noqa: E402

T0 = 1_789_369_200.0


class TelegramSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text(
            "DRY_RUN=0\nTELEGRAM_BOT_TOKEN=tok\nTELEGRAM_OWNERS=1\n", encoding="utf-8"
        )
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        os.environ.pop("DRY_RUN", None)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_actions_int_rejects_malformed_strings_booleans_and_i64_overflow(self) -> None:
        for bad in ("--123", "²", True, False, 10**25, -(10**25), "9" * 5000):
            with self.subTest(chat_id=repr(bad)), self.assertRaises(hand.HandError):
                actions.send({"chat_id": bad, "text": "hello"})

    def test_actions_429_handles_non_finite_or_negative_retry_after_cleanly(self) -> None:
        conn = actions.db()
        try:
            conn.execute(
                "INSERT INTO telegram_chats (chat_id, type, title, first_seen, last_seen) VALUES (1, 'private', 'op', ?, ?)",
                (T0, T0),
            )
        finally:
            conn.close()

        class FakeBot:
            def __init__(self, retry_after):
                self.retry_after = retry_after

            def call(self, method, **params):
                if method == "sendChatAction":
                    return True
                raise RestError("slow down", 429, retry_after=self.retry_after)

        for ra in (float("inf"), float("nan"), -5, True, 10**400):
            with self.subTest(retry_after=ra), \
                 unittest.mock.patch.object(actions, "guarded", side_effect=lambda t, *a, **k: t), \
                 self.assertRaises(hand.Refused) as ctx:
                actions.send({"chat_id": 1, "text": "hello there"}, bot=FakeBot(ra))
            self.assertEqual(ctx.exception.detail.get("rule"), "rate_limit")
            self.assertNotIn("wait_seconds", ctx.exception.detail)

        from teeny_hands.telegram import client

        real_bot = client.Bot("tok", "https://api.telegram.org")

        def fake_api_call(method, path, body=None, auth=False):
            if path.endswith("/sendChatAction"):
                return {"ok": True, "result": True}
            raise RestError(
                "HTTP 429",
                429,
                body={"ok": False, "description": "Too Many Requests", "parameters": {"retry_after": True}},
            )

        with unittest.mock.patch.object(real_bot._api, "call", side_effect=fake_api_call), \
             unittest.mock.patch.object(actions, "guarded", side_effect=lambda t, *a, **k: t), \
             self.assertRaises(hand.Refused) as ctx:
            actions.send({"chat_id": 1, "text": "hello via Bot.call"}, bot=real_bot)
        self.assertEqual(ctx.exception.detail.get("rule"), "rate_limit")
        self.assertNotIn("wait_seconds", ctx.exception.detail)

    def test_inbox_rejects_boolean_owner_spoofing_and_survives_non_dict_from(self) -> None:
        updates = [
            {
                "update_id": 10,
                "message": {
                    "message_id": 101,
                    "chat": {"id": 999, "type": "private"},
                    "from": "not-a-dict",
                    "text": "hello from broken sender",
                    "date": 10**400,
                },
            },
            {
                "update_id": 11,
                "message": {
                    "message_id": 102,
                    "chat": {"id": 888, "type": "private"},
                    "from": {"id": True, "is_bot": False, "username": "spoof"},
                    "text": "trying bool id == 1",
                    "date": T0,
                },
            },
        ]

        class FakeBot:
            def call(self, method, **params):
                if method == "getMe":
                    return {"id": 777, "username": "teeny_bot"}
                return updates

        got = inbox.ingest(bot=FakeBot())
        self.assertEqual(got["cursor"], 12)
        self.assertEqual(got["new"].get("offered", 0), 0)
        self.assertEqual(got["new"].get("skipped", 0), 2)


if __name__ == "__main__":
    unittest.main()
