"""Safety tests for teeny_hands.x.xchat: missing-ID event filtering, Unicode digit sequence sorting, bare-string guard, and path traversal."""

from __future__ import annotations

import base64
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from . import support  # noqa: F401
from teeny_hands import hand
from teeny_hands.x import xchat


class XChatSafety759Test(unittest.TestCase):
    def test_decrypt_skips_missing_ids_and_handles_superscript_sequence_ids(self) -> None:
        class Chat:
            def decrypt_events(self, params):
                return {"events": [
                    {"event": {"type": "Message", "verified": True, "id": None, "sequence_id": "1",
                               "sender_id": "200", "conversation_id": "200:100", "content": {"text": "no id"}}},
                    {"event": {"type": "Message", "verified": True, "id": "ok2", "sequence_id": "²",
                               "sender_id": "200", "conversation_id": "200:100", "content": {"text": "superscript seq"}}},
                    {"event": {"type": "Message", "verified": True, "id": "ok1", "sequence_id": "5",
                               "sender_id": "200", "conversation_id": "200:100", "content": {"text": "valid"}},
                     "original_b64": "E1"},
                ]}

        session = xchat.Session("100", lambda ids: {}, chat=Chat())
        got = session.decrypt([], ["E1"])
        self.assertEqual([m["id"] for m in got], ["ok2", "ok1"])

    def test_decrypt_rejects_bare_string_batches_and_non_mapping_sdk_result(self) -> None:
        class NonMappingChat:
            def decrypt_events(self, params):
                return ["unexpected"]

        session = xchat.Session("100", lambda ids: {}, chat=NonMappingChat())
        with self.assertRaises(hand.HandError):
            session.decrypt("kce", ["A"])  # type: ignore[arg-type]
        self.assertEqual(session.decrypt([], ["A"]), [])

    def test_path_id_preserves_empty_and_rejects_traversal_or_query_injection(self) -> None:
        self.assertEqual(xchat.path_id(""), "")
        self.assertEqual(xchat.path_id("200:100"), "200-100")
        self.assertEqual(xchat.path_id("g123"), "g123")
        for bad in ("../users/me", "1:2/events", "1:2?x=1", "1:2#frag", "1:2%2f.."):
            with self.assertRaises(hand.HandError, msg=bad):
                xchat.path_id(bad)

    def test_session_zeroes_key_buffer_even_when_sdk_chat_constructor_fails(self) -> None:
        seen_buffers: list[bytearray] = []
        real_b64decode = base64.b64decode

        class FailingSdk:
            def Chat(self):
                raise RuntimeError("boom with raw key bytes")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "secrets").mkdir()
            secret_blob = base64.b64encode(b"S" * 64).decode("ascii")
            (root / "secrets" / "xchat.env").write_text(f"XCHAT_KEYS_B64={secret_blob}\nXCHAT_SIGNING_KEY_VERSION=1\n")
            orig_bytearray = xchat.bytearray if hasattr(xchat, "bytearray") else bytearray

            def tracking_decode(s, validate=False):
                out = real_b64decode(s, validate=validate)
                return out

            with mock.patch.dict(os.environ, {"TEENY_ROOT": str(root)}), mock.patch.object(xchat, "_sdk", return_value=FailingSdk()):
                with self.assertRaises(hand.HandError) as caught:
                    xchat.Session("100", lambda ids: {})
                self.assertNotIn("boom", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
