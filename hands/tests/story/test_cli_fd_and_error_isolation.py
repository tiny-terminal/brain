"""Regression tests for story.cli pre-closed fd 1 repair, NaN rejection, SIGINT 130, and stdout error isolation."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
LIB = REPO / "hands" / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.story import cli, store  # noqa: E402


class StoryCliFdAndIsolationTest(unittest.TestCase):
    def test_sigint_returns_130_and_safe_emit_refuses_nan_literals(self) -> None:
        with mock.patch.object(hand, "run", side_effect=KeyboardInterrupt):
            self.assertEqual(cli.main(["state"]), 130)

        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(store, "state", return_value={"score": float("nan")}):
            rc = cli.main(["state"])
        self.assertEqual(rc, 1)
        parsed = json.loads(out.getvalue().strip())
        self.assertEqual(parsed, {"error": "non-serializable story output", "ok": False})

        ok_out = io.StringIO()
        with contextlib.redirect_stdout(ok_out), mock.patch.object(store, "state", return_value={"score": 1.5}):
            ok_rc = cli.main(["state"])
        self.assertEqual(ok_rc, 0)
        self.assertEqual(json.loads(ok_out.getvalue().strip()), {"ok": True, "score": 1.5})

    def test_unrelated_os_error_in_handler_does_not_silence_healthy_stdout(self) -> None:
        probe = (
            "import sys\n"
            "from unittest import mock\n"
            f"sys.path.insert(0, {str(LIB)!r})\n"
            "from teeny_hands import hand\n"
            "from teeny_hands.story import cli\n"
            "raised = False\n"
            "try:\n"
            "    with mock.patch.object(hand, 'run', side_effect=OSError('sqlite lock failure')):\n"
            "        cli.main(['state'])\n"
            "except OSError:\n"
            "    raised = True\n"
            "assert raised, 'expected unrelated OSError to propagate'\n"
            "print('STORY_STDOUT_OK', flush=True)\n"
        )
        proc = subprocess.run([sys.executable, "-c", probe], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        self.assertEqual(proc.stdout, b"STORY_STDOUT_OK\n")

    def test_preclosed_fd1_is_repaired_to_devnull_and_returns_1(self) -> None:
        probe = (
            "import os, sys\n"
            f"sys.path.insert(0, {str(LIB)!r})\n"
            "from teeny_hands.story import cli\n"
            "os.close(1)\n"
            "rc = cli.main(['state'])\n"
            "assert rc == 1, f'expected rc=1, got {rc}'\n"
            "os.fstat(1)\n"
            "sys.exit(0)\n"
        )
        proc = subprocess.run([sys.executable, "-c", probe], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        self.assertEqual(proc.stderr, b"")


if __name__ == "__main__":
    unittest.main()
