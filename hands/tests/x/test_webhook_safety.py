"""Regression tests for hands/lib/teeny_hands/x/webhook.py."""

from __future__ import annotations

import json
import unittest
from unittest import mock

from teeny_hands.x import webhook


class XWebhookSafetyTest(unittest.TestCase):
    def test_valid_signature_rejects_empty_secret_and_non_string_header(self):
        body = b"{}"
        sig_empty = webhook.signature("", body)
        self.assertFalse(webhook.valid_signature("", body, sig_empty))
        self.assertFalse(webhook.valid_signature("secret", body, None))
        self.assertFalse(webhook.valid_signature("secret", body, 123))  # type: ignore[arg-type]
        self.assertTrue(webhook.valid_signature("secret", body, webhook.signature("secret", body)))

    def test_parse_content_length_rejects_negative_and_non_ascii_digits(self):
        self.assertEqual(webhook._parse_content_length(None), 0)
        self.assertEqual(webhook._parse_content_length(""), 0)
        self.assertEqual(webhook._parse_content_length(" 42 "), 42)
        self.assertEqual(webhook._parse_content_length("0" * 30 + "42"), 42)
        self.assertGreater(webhook._parse_content_length("9" * 5000), webhook.MAX_BODY)
        for bad in ("-1", "-100", "+10", "abc", "1_000", "\u0661\u0660"):
            with self.subTest(bad=bad):
                self.assertIsNone(webhook._parse_content_length(bad))

    def test_handle_returns_400_on_invalid_utf8_and_recursion_error(self):
        receiver = webhook.Receiver("secret", {"id": "1000", "username": "bot"})
        bad_utf8 = b"\xff\xfe"
        status, payload = receiver.handle(
            "POST",
            "/webhooks/x",
            {"x-twitter-webhooks-signature": webhook.signature("secret", bad_utf8)},
            bad_utf8,
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload, {"error": "not JSON"})

        nested = b"[]"
        with mock.patch.object(json, "loads", side_effect=RecursionError("too deep")):
            status2, payload2 = receiver.handle(
                "POST",
                "/webhooks/x",
                {"x-twitter-webhooks-signature": webhook.signature("secret", nested)},
                nested,
            )
        self.assertEqual(status2, 400)
        self.assertEqual(payload2, {"error": "not JSON"})



    def test_handler_answer_checks_content_length_before_reading_body(self):
        import io
        from email.message import Message

        receiver = webhook.Receiver("secret", {"id": "1000", "username": "bot"})
        handler_cls = webhook._handler_class(receiver)

        def invoke(content_length: str | None, payload: bytes = b"") -> tuple[int, dict, bool]:
            read_called = False

            class SpyReader(io.BytesIO):
                def read(self, size: int = -1) -> bytes:
                    nonlocal read_called
                    read_called = True
                    return super().read(size)

            h = handler_cls.__new__(handler_cls)
            h.path = "/webhooks/x"
            h.headers = Message()
            if content_length is not None:
                h.headers["Content-Length"] = content_length
            if payload:
                h.headers["x-twitter-webhooks-signature"] = webhook.signature("secret", payload)
            h.rfile = SpyReader(payload)
            out = io.BytesIO()
            h.wfile = out
            h.request_version = "HTTP/1.1"
            h.command = "POST"
            h.client_address = ("127.0.0.1", 0)
            captured: list[int] = []
            h.send_response = lambda code, message=None: captured.append(code)  # type: ignore[method-assign]
            h.send_header = lambda k, v: None  # type: ignore[method-assign]
            h.end_headers = lambda: None  # type: ignore[method-assign]
            h._answer("POST")
            return captured[0], json.loads(out.getvalue().decode()), read_called

        # Malformed / negative Content-Length -> 400 and never reads body
        for bad in ("-1", "abc", "+10"):
            status, body, read_called = invoke(bad, b"{}")
            self.assertEqual(status, 400)
            self.assertEqual(body, {"error": "bad content-length"})
            self.assertFalse(read_called)

        # MAX_BODY + 1 -> 413 and never reads body
        status, body, read_called = invoke(str(webhook.MAX_BODY + 1), b"{}")
        self.assertEqual(status, 413)
        self.assertEqual(body, {"error": "too large"})
        self.assertFalse(read_called)

        # Exact MAX_BODY -> reads body and processes normally (200)
        exact = b"{" + b" " * (webhook.MAX_BODY - 2) + b"}"
        self.assertEqual(len(exact), webhook.MAX_BODY)
        status, body, read_called = invoke(str(webhook.MAX_BODY), exact)
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertTrue(read_called)


if __name__ == "__main__":
    unittest.main()
