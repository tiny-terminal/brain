"""Safety regression tests for teeny_hands.keychain.cli (Run #759)."""

from __future__ import annotations

import os
import sqlite3
from unittest import mock

from keychain.test_keychain import Scratch
from teeny_hands.keychain import cli, store


class KeychainCliSafety759Test(Scratch):
    def test_main_catches_argparse_system_exit_and_returns_exit_1_not_2_on_bad_flags(self):
        self.assertEqual(cli.main(["secret"]), 1)
        self.assertEqual(cli.main(["reveal"]), 1)
        self.assertEqual(cli.main(["secret", "--unknown"]), 1)
        self.assertEqual(cli.main(["secret", "--help"]), 0)

    def test_create_rejects_lone_surrogate_why_before_writing_keychain_db(self):
        code = cli.main(["create", "--site", "example.com", "--handle", "teeny", "--why", "bad\ud800why"])
        self.assertEqual(code, 1)
        self.assertEqual(store.listing()["accounts"], [])

        # Whitespace-only --why falls back to the default reason cleanly.
        self.assertEqual(cli.main(["create", "--site", "example.com", "--handle", "teeny", "--why", "   "]), 0)
        conn = sqlite3.connect(self.root / "state" / "hands.db")
        why = conn.execute("SELECT why FROM accounts WHERE site = 'example.com'").fetchone()[0]
        conn.close()
        self.assertEqual(why, "made with hands/keychain create")

    def test_secret_validates_host_and_handle_and_handles_surrogates_without_crash(self):
        store.create("example.com", "teeny")
        with mock.patch.dict(os.environ, {cli.FILL_FLAG: "1"}), mock.patch.object(cli, "_tty", return_value=False):
            for bad_argv in (
                ["secret", "--host", ""],
                ["secret", "--host", "https://example.com/login"],
                ["secret", "--host", "bad\ud800host"],
                ["secret", "--host", "example.com", "--handle", "bad handle"],
                ["secret", "--host", "example.com", "--handle", "bad\ud800handle"],
            ):
                with self.subTest(bad_argv=bad_argv):
                    self.assertEqual(cli.main(bad_argv), 1)
