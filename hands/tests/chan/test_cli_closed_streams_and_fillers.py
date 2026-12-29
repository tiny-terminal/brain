"""Regression tests for chan.cli closed stdio streams, invisible fillers, and bounded argv length."""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from chan.support import Scratch, op
from teeny_hands.chan import cli


class _BrokenStdout(io.TextIOBase):
    def write(self, _s: str) -> int:
        raise BrokenPipeError("stdout pipe closed")

    def flush(self) -> None:
        raise BrokenPipeError("stdout pipe closed")


class ChanCliClosedStreamsAndFillersTest(Scratch):
    def test_closed_stderr_and_closed_or_broken_stdout_return_error_without_raising(self) -> None:
        for argv in (["--help"], ["--bogus"], ["catalog"]):
            closed_err = io.StringIO()
            closed_err.close()
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(closed_err):
                code = cli.main(argv)
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(out.getvalue().strip()), {"ok": False, "error": "bad arguments to hands/chan"})

        for argv in (["boards"], ["--help"], "not-a-list"):
            closed_out = io.StringIO()
            closed_out.close()
            closed_err = io.StringIO()
            closed_err.close()
            with contextlib.redirect_stdout(closed_out), contextlib.redirect_stderr(closed_err):
                code_closed = cli.main(argv)  # type: ignore[arg-type]
            self.assertEqual(code_closed, 1)

            with contextlib.redirect_stdout(_BrokenStdout()), contextlib.redirect_stderr(io.StringIO()):
                code_broken = cli.main(argv)  # type: ignore[arg-type]
            self.assertEqual(code_broken, 1)

    def test_subprocess_closed_stdout_pipe_exits_one_without_shutdown_broken_pipe_diagnostic(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        env = os.environ.copy()
        env["PYTHONPATH"] = str(repo_root / "hands" / "lib")
        r_fd, w_fd = os.pipe()
        os.close(r_fd)
        try:
            proc = subprocess.Popen(
                [sys.executable, "-c", "import sys; from teeny_hands.chan import cli; sys.exit(cli.main(['boards']))"],
                stdout=w_fd,
                stderr=subprocess.PIPE,
                env=env,
            )
        finally:
            os.close(w_fd)
        _, stderr_bytes = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn(b"BrokenPipeError", stderr_bytes)
        self.assertNotIn(b"Exception ignored", stderr_bytes)

        proc_closed_fd = subprocess.run(
            [
                sys.executable,
                "-c",
                "import os, sys; from teeny_hands.chan import cli; os.close(1); sys.exit(cli.main(['boards']))",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            timeout=10,
            check=False,
        )
        self.assertEqual(proc_closed_fd.returncode, 1)
        self.assertNotIn(b"Exception ignored", proc_closed_fd.stderr)
        self.assertNotIn(b"Traceback", proc_closed_fd.stderr)

    def test_rejects_invisible_fillers_variation_selectors_and_combining_only_args(self) -> None:
        self.catalog("x", op(1))
        for bad in ("\u3164", "\uffa0", "\u2800", "\ufe0f", "\u0301"):
            for argv in (
                ["sparks", "--seed", bad],
                ["sparks", "--boards", bad],
                ["sparks", "--boards", f"x,{bad}"],
                ["catalog", bad],
                ["thread", "x", bad],
            ):
                with self.subTest(argv=repr(argv)):
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                        code = cli.main(argv)
                    self.assertEqual(code, 1)
                    self.assertEqual(
                        json.loads(out.getvalue().strip()),
                        {"ok": False, "error": "bad arguments to hands/chan"},
                    )

    def test_rejects_oversized_argv_and_oversized_boards_without_unbounded_formatting(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["boards"] + ["extra"] * 40)
        self.assertEqual(code, 1)
        self.assertLess(len(err.getvalue()), 256)
        self.assertEqual(json.loads(out.getvalue().strip()), {"ok": False, "error": "bad arguments to hands/chan"})

        out_b = io.StringIO()
        with contextlib.redirect_stdout(out_b), contextlib.redirect_stderr(io.StringIO()):
            code_b = cli.main(["sparks", "--boards", ",".join(["x"] * 40)])
        self.assertEqual(code_b, 1)
        self.assertEqual(json.loads(out_b.getvalue().strip()), {"ok": False, "error": "bad arguments to hands/chan"})


if __name__ == "__main__":
    unittest.main()
