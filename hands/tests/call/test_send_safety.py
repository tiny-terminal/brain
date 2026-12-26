"""Regression tests for hands/lib/teeny_hands/call/send.py."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from urllib.parse import quote
from unittest import mock

from . import support

from teeny_hands import hand  # noqa: E402
from teeny_hands.call import request, send, services  # noqa: E402


class CallSendSafetyTest(support.Scratch):
    def test_service_rejects_non_string_name_with_refused(self):
        with self.assertRaises(hand.Refused) as ctx:
            send._service(12345)
        self.assertEqual(ctx.exception.detail["rule"], "service")

    def test_send_catches_json_escaped_and_url_encoded_key_echo_and_allows_empty_key(self):
        svc = next(iter(services.configured().values()))
        call = request.parse({"service": svc.name, "method": "GET", "path": "/items"})
        key_with_quote = 'sec"ret/value+1'
        with mock.patch.object(send.RestApi, "request", return_value=(200, {"echo": key_with_quote}, {})):
            with self.assertRaises(hand.Refused) as ctx:
                send._send(svc, call, key_with_quote)
            self.assertEqual(ctx.exception.detail["rule"], "key")

        encoded = quote(key_with_quote, safe="")
        with mock.patch.object(send.RestApi, "request", return_value=(200, {"echo": encoded}, {})):
            with self.assertRaises(hand.Refused) as ctx:
                send._send(svc, call, key_with_quote)
            self.assertEqual(ctx.exception.detail["rule"], "key")

        with mock.patch.object(send.RestApi, "request", return_value=(200, {"ok": True}, {})):
            res = send._send(svc, call, "")
        self.assertEqual(res, {"status": 200, "json": {"ok": True}})

    def test_guard_scans_percent_decoded_path_segments_directly(self):
        svc = next(iter(services.configured().values()))
        encoded_path = "/items/%68%74%74%70%73%3A%2F%2Fevil%2Eexample"
        call = request.Call(service=svc.name, method="POST", path=encoded_path, query=(), body={"ok": "hi"}, texts=("hi",))
        seen_texts: list[str] = []

        def fake_gate(text, context):
            seen_texts.append(text)
            return SimpleNamespace(text=text, fixes=[], held=None, hold_id=None)

        with mock.patch.object(send.gate, "gate_outbound", side_effect=fake_gate):
            send.guard(svc, call)
        self.assertTrue(any("https:" in t and "evil" in t for t in seen_texts))


if __name__ == "__main__":
    unittest.main()
