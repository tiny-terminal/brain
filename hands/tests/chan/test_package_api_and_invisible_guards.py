"""Regression tests for teeny_hands.chan package api validation, invisible fillers, and general sequences."""
from __future__ import annotations

import collections
import contextlib
import io
import json
from typing import Any
import unittest
from unittest import mock

import teeny_hands.chan as chan
from chan.support import Scratch, op
from teeny_hands import hand
from teeny_hands.chan import client


class _FalsyCustomApi:
    def __init__(self, delegate: Any) -> None:
        self._delegate = delegate
        self.calls: list[str] = []

    def __len__(self) -> int:
        return 0

    def call(self, method: str, path: str, **kwargs: Any) -> Any:
        self.calls.append(f"{method} {path}")
        return self._delegate.call(method, path, **kwargs)


class ChanPackageApiAndInvisibleGuardsTest(Scratch):
    def test_readers_reject_invalid_api_before_cache_hit_with_hand_error(self) -> None:
        self.catalog("x", op(1), op(2, com="strange radio hum beneath the old tram depot every midnight"))
        self.thread("x", 1, op(1), {"no": 2, "resto": 1, "com": "heard the same signal near the canal"})

        # Warm the read cache so a missing pre-cache check would silently return stale cached data.
        self.assertEqual(len(chan.catalog("x", 1)["threads"]), 1)
        self.assertEqual(len(chan.thread("x", 1, 1)["posts"]), 1)

        for bad_api in ("https://a.4cdn.org", 123, {}, object()):
            with self.subTest(api=repr(bad_api)):
                with self.assertRaises(hand.HandError):
                    chan.catalog("x", 1, api=bad_api)
                with self.assertRaises(hand.HandError):
                    chan.thread("x", 1, 1, api=bad_api)
                with self.assertRaises(hand.HandError):
                    chan.sparks("x", 1, api=bad_api)

    def test_falsy_custom_api_is_honored_on_cache_misses(self) -> None:
        self.catalog("sci", op(7, com="unexpected cosmic ray burst detected beneath the mountain tunnel"))
        self.thread("sci", 7, op(7, com="unexpected cosmic ray burst detected beneath the mountain tunnel"))
        real_api = client.api()
        falsy_api = _FalsyCustomApi(real_api)
        self.assertFalse(bool(falsy_api))

        with mock.patch.object(client, "api", side_effect=AssertionError("default client.api() should not be used")):
            cat = chan.catalog("sci", 1, api=falsy_api)
            thr = chan.thread("sci", 7, 1, api=falsy_api)
            spk = chan.sparks("sci", 1, seed="falsy-api", api=falsy_api)

        self.assertEqual(len(cat["threads"]), 1)
        self.assertEqual(len(thr["posts"]), 1)
        self.assertEqual(len(spk["sparks"]), 1)
        self.assertGreaterEqual(len(falsy_api.calls), 2)

    def test_sparks_rejects_invisible_fillers_variation_selectors_and_oversized_boards(self) -> None:
        self.catalog("x", op(1))
        self.catalog("sci", op(10, com="anomalous pendulum drift measured during solar eclipse"))

        for bad_seed in ("\u3164", "\uffa0", "\u2800", "\ufe0f", "\u0301", "   \u3164   "):
            with self.subTest(seed=repr(bad_seed)):
                with self.assertRaises(hand.HandError):
                    chan.sparks("x", 1, seed=bad_seed)

        for bad_boards in (
            "\u3164",
            "x,\u2800",
            "x,\ufe0f",
            "x,\u0301",
            ",".join(["x"] * 40),
        ):
            with self.subTest(boards=repr(bad_boards)[:40]):
                with self.assertRaises(hand.HandError):
                    chan.sparks(bad_boards, 1)

        deduped = chan.sparks(" x , sci , x ", 2, seed="seed-809")
        self.assertEqual(deduped["boards"], ["x", "sci"])

    def test_package_main_accepts_general_sequences_and_rejects_byte_buffers_and_overflow(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = chan.main(collections.deque(["boards"]))  # type: ignore[arg-type]
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue().strip())
        self.assertTrue(payload["ok"])

        oversized = ["sparks"] + ["--seed=a"] * 33 + ["--max=1"]
        for bad_argv in (bytearray(), memoryview(b""), range(0), oversized):
            err_out = io.StringIO()
            with contextlib.redirect_stdout(err_out), contextlib.redirect_stderr(io.StringIO()):
                bad_code = chan.main(bad_argv)  # type: ignore[arg-type]
            self.assertEqual(bad_code, 1)
            bad_payload = json.loads(err_out.getvalue().strip())
            self.assertEqual(bad_payload, {"ok": False, "error": "bad arguments to hands/chan"})


if __name__ == "__main__":
    unittest.main()
