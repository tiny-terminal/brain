"""Safety tests for teeny_hands.git: boundary token redaction, missing cwd diagnosis, empty args, and timeout validation."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teeny_hands import git, hand


class GitSafety759Test(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.scratch = Path(self.tmp.name).resolve()
        self.root = self.scratch / "root"
        (self.root / "secrets").mkdir(parents=True)
        (self.root / "secrets" / "teeny.env").write_text("")
        self.env = mock.patch.dict(os.environ, {"TEENY_ROOT": str(self.root)})
        self.env.start()
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        self.env.stop()
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_token_straddling_300_char_truncation_boundary_is_redacted(self) -> None:
        token = "ghp_BOUNDARYtokenSECRETvalue1234567890"
        stderr = ("x" * 285 + token + " trailing").encode("utf-8")
        fake_done = subprocess.CompletedProcess(["git", "push"], 128, b"", stderr)
        with mock.patch.object(subprocess, "run", return_value=fake_done):
            with self.assertRaises(hand.HandError) as caught:
                git.run(self.scratch, "push", "origin", "main", token=token)
        self.assertNotIn("ghp_", str(caught.exception))
        self.assertNotIn("BOUNDARY", str(caught.exception))
        self.assertIn("***", str(caught.exception))

    def test_empty_args_failure_raises_hand_error_not_index_error(self) -> None:
        with self.assertRaises(hand.HandError) as caught:
            git.run(self.scratch)
        self.assertIn("git command failed", str(caught.exception))

    def test_missing_or_file_cwd_is_distinguished_from_missing_git_binary(self) -> None:
        missing = self.scratch / "no_such_dir"
        with self.assertRaises(hand.HandError) as caught:
            git.run(missing, "status")
        self.assertNotIn("git is not installed", str(caught.exception))
        self.assertIn("working directory", str(caught.exception))

        file_path = self.scratch / "plain.txt"
        file_path.write_text("hi")
        with self.assertRaises(hand.HandError) as caught2:
            git.run(file_path, "status")
        self.assertIn("working directory", str(caught2.exception))

    def test_whitespace_identity_falls_back_and_bad_timeout_is_rejected(self) -> None:
        (self.root / "secrets" / "teeny.env").write_text('GIT_NAME="   "\nGIT_EMAIL="\t"\n')
        hand._ENV_CACHE = None
        self.assertEqual(git.identity(), (git.DEFAULT_NAME, git.DEFAULT_EMAIL))

        for bad_timeout in (True, False, 0, -5, float("inf"), float("nan")):
            with self.assertRaises(hand.HandError, msg=repr(bad_timeout)):
                git.run(self.scratch, "status", timeout=bad_timeout)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
