"""Safety regression tests for hands/lib/teeny_hands/requests_cli.py."""

from __future__ import annotations

import os
import tempfile
import types
import unittest
from pathlib import Path

from teeny_hands import hand, requests, requests_cli


class RequestsCliSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "secrets").mkdir()
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = "1789369200"
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_settle_accepts_mapping_and_rejects_boolean_or_malformed_ids(self) -> None:
        requests.record("x:mentions", "101", "fren", "can you build me a tiny timer app?")
        ns = requests_cli.parser().parse_args(["outcome"])
        for bad_id in (True, False, None, 0, -1, 1.5, "١", "1_0", 10**30):
            with self.subTest(id=bad_id), self.assertRaises(hand.HandError):
                requests_cli._settle(ns, {"id": bad_id, "outcome": "declined", "why": "not now"})

        proxy = types.MappingProxyType({"id": "1", "outcome": "declined", "why": "already exists"})
        res = requests_cli._settle(ns, proxy)
        self.assertEqual(res["status"], "declined")

    def test_bounded_cli_rejects_unicode_digits_and_underscores(self) -> None:
        p = requests_cli.parser()
        for bad_argv in (
            ["list", "--max", "١٠"],
            ["list", "--max", "1_0"],
            ["get", "١"],
            ["get", "1_2"],
            ["waiting", "--days", "٢"],
        ):
            with self.subTest(argv=bad_argv), self.assertRaises(SystemExit):
                p.parse_args(bad_argv)


if __name__ == "__main__":
    unittest.main()
