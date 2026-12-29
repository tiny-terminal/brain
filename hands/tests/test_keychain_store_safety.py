"""Safety tests for hands/lib/teeny_hands/keychain/store.py."""

from __future__ import annotations

import base64
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.keychain import store  # noqa: E402

T0 = 1_789_369_200.0


class KeychainStoreSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        self.key = base64.b64encode(os.urandom(32)).decode()
        (self.root / "secrets" / "keychain.env").write_text(f"KEYCHAIN_KEY={self.key}\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_site_and_handle_reject_non_strings_and_trailing_newlines(self) -> None:
        for bad in (True, False, 123, ["example.com"], None, "example.com\n"):
            with self.subTest(bad_site=bad), self.assertRaises(hand.HandError):
                store.site(bad)
        for bad in (True, False, 123, ["teeny"], None, "teeny\n"):
            with self.subTest(bad_handle=bad), self.assertRaises(hand.HandError):
                store.handle(bad)

    def test_db_creates_fresh_file_at_0600_before_sqlite_connect_and_tightens_existing(self) -> None:
        import sqlite3
        from unittest import mock

        db_path = self.root / "state" / "keychain.db"
        real_connect = sqlite3.connect
        modes_at_connect: list[int] = []

        def spy_connect(target, *args, **kwargs):
            modes_at_connect.append(Path(target).stat().st_mode & 0o777)
            return real_connect(target, *args, **kwargs)

        old_umask = os.umask(0o000)
        try:
            with mock.patch("teeny_hands.keychain.store.sqlite3.connect", side_effect=spy_connect):
                store.create("fresh.example.com", "teeny")
        finally:
            os.umask(old_umask)
        self.assertEqual(modes_at_connect, [0o600])

        os.chmod(db_path, 0o644)
        store.create("example.com", "teeny")
        self.assertEqual(db_path.stat().st_mode & 0o777, 0o600)

    def test_invalid_utf8_in_keychain_env_raises_hand_error(self) -> None:
        (self.root / "secrets" / "keychain.env").write_bytes(b"\xff\xfeKEYCHAIN_KEY=" + self.key.encode())
        with self.assertRaises(hand.HandError):
            store.create("example.com", "teeny")
        self.assertFalse(store.ready())

    def test_secret_for_validates_host_and_handle_and_site_of_strips_www(self) -> None:
        store.create("example.com", "teeny")
        with self.assertRaises(hand.HandError):
            store.secret_for(None)  # type: ignore[arg-type]
        with self.assertRaises(hand.HandError):
            store.secret_for("example.com", True)  # type: ignore[arg-type]
        self.assertEqual(store.secret_for("accounts.example.com", "  teeny  "), store._open("example.com", "teeny")[1])  # noqa: SLF001
        self.assertEqual(store.site_of("www.co.uk"), "co.uk")
        self.assertEqual(store.site_of("www.bbc.co.uk"), "bbc.co.uk")
        self.assertEqual(store.site_of("login.bbc.co.uk"), "bbc.co.uk")


if __name__ == "__main__":
    unittest.main()
