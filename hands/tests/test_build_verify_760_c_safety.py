"""Safety tests for hands/lib/teeny_hands/build/verify.py."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teeny_hands.build import verify


class BuildVerifySafety760Test(unittest.TestCase):
    def test_timeout_expired_handles_mixed_bytes_and_str_streams_without_type_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            exc = subprocess.TimeoutExpired(
                cmd=["python3"],
                timeout=5.0,
                output="partial stdout\n",
                stderr=b"bytes stderr trace\xff\n",
            )
            with (
                mock.patch.object(verify, "landlock_abi", return_value=3),
                mock.patch.object(verify.subprocess, "run", side_effect=exc),
            ):
                got = verify.run(folder, timeout=5.0)
            self.assertFalse(got["ok"])
            self.assertTrue(got["jailed"])
            self.assertIn("partial stdout", got["output"])
            self.assertIn("bytes stderr trace", got["output"])
            self.assertIn("stopped after 5 s", got["output"])

    def test_run_rejects_invalid_timeouts_traversal_paths_and_flag_injection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for bad_timeout in (True, False, 0, -5, float("nan"), float("inf")):
                with self.subTest(timeout=bad_timeout):
                    got = verify.run(folder, timeout=bad_timeout)  # type: ignore[arg-type]
                    self.assertFalse(got["ok"])
                    self.assertIn("timeout", got["output"])

            with (
                mock.patch.object(verify, "landlock_abi", return_value=3),
                mock.patch.object(verify.subprocess, "run") as m_run,
            ):
                for kwargs in (
                    {"start": "/usr"},
                    {"start": "../outside"},
                    {"start": "-v"},
                    {"top": "/etc"},
                    {"top": "a/../../b"},
                    {"pattern": "-k"},
                    {"pattern": "sub/test_*.py"},
                    {"pattern": "test_\x00.py"},
                ):
                    with self.subTest(kwargs=kwargs):
                        got = verify.run(folder, **kwargs)
                        self.assertFalse(got["ok"])
                        self.assertFalse(got["jailed"])
                        self.assertEqual(got["output"], "start, top and pattern must stay inside the job's folder")
                m_run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
