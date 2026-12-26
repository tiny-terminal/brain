"""Regression tests for hands/lib/teeny_hands/hf/scan.py."""

from __future__ import annotations

import io
import unittest

from teeny_hands import hand
from teeny_hands.hf import scan


class _TrackingBytesIO(io.BytesIO):
    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self.read_sizes: list[int] = []

    def read(self, size: int | None = -1) -> bytes:
        self.read_sizes.append(-1 if size is None else size)
        return super().read(size)


class HfScanSafetyTest(unittest.TestCase):
    def test_scan_files_bounds_reads_to_remaining_limit_and_closes_all_handles_on_refusal(self):
        first = _TrackingBytesIO(b"a" * 50)
        second = _TrackingBytesIO(b"b" * 50)
        with self.assertRaises(hand.Refused) as ctx:
            scan.scan_files([("first.txt", first), ("second.txt", second)], limit=10)
        self.assertEqual(ctx.exception.detail["rule"], "size")
        self.assertEqual(first.read_sizes, [11])
        self.assertTrue(first.closed)
        self.assertTrue(second.closed)

    def test_scan_files_closes_remaining_handles_on_secret_hit_and_rejects_bad_limits(self):
        first = _TrackingBytesIO(b"token: hf_" + b"A" * 32)
        second = _TrackingBytesIO(b"clean text")
        with self.assertRaises(hand.Refused) as ctx:
            scan.scan_files([("first.txt", first), ("second.txt", second)], limit=1024)
        self.assertEqual(ctx.exception.detail["rule"], "secret")
        self.assertTrue(first.closed)
        self.assertTrue(second.closed)

        for bad_limit in (True, False, -1, 1.5, "10"):
            fh = _TrackingBytesIO(b"ok")
            with self.subTest(limit=bad_limit):
                with self.assertRaises(hand.HandError):
                    scan.scan_files([("f.txt", fh)], limit=bad_limit)  # type: ignore[arg-type]
                self.assertTrue(fh.closed)



    def test_scan_files_consumes_generator_lazily_and_closes_each_handle_promptly(self):
        opened_names: list[str] = []
        handles: list[_TrackingBytesIO] = []
        closed_before_next: list[bool] = []

        def gen():
            for name, data in (("one.txt", b"hello"), ("two.txt", b"token: hf_" + b"B" * 32), ("three.txt", b"never")):
                if handles:
                    closed_before_next.append(handles[-1].closed)
                opened_names.append(name)
                fh = _TrackingBytesIO(data)
                handles.append(fh)
                yield name, fh

        with self.assertRaises(hand.Refused) as ctx:
            scan.scan_files(gen(), limit=1024)
        self.assertEqual(ctx.exception.detail["rule"], "secret")
        self.assertEqual(opened_names, ["one.txt", "two.txt"])
        self.assertEqual(closed_before_next, [True])
        self.assertTrue(all(h.closed for h in handles))


if __name__ == "__main__":
    unittest.main()
