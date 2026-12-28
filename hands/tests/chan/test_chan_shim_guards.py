"""Regression tests for hands/chan import safety, argv guards, SIGINT exit 130, and broken-pipe shutdown."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
SHIM_PATH = REPO / "hands" / "chan"


def _load_shim():
    loader = importlib.machinery.SourceFileLoader("hands_chan_shim", str(SHIM_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ChanShimGuardsTest(unittest.TestCase):
    def test_shim_imports_without_exiting_deduplicates_sys_path_and_guards_argv_and_sigint(self) -> None:
        mod = _load_shim()
        self.assertTrue(callable(getattr(mod, "run", None)))
        lib_dir = str((REPO / "hands" / "lib").resolve())
        count_before = sys.path.count(lib_dir)
        _load_shim()
        self.assertEqual(sys.path.count(lib_dir), count_before)

        self.assertEqual(mod.run("not-an-argv-list"), 1)  # type: ignore[arg-type]
        self.assertEqual(mod.run([123]), 1)  # type: ignore[list-item]

        with mock.patch.object(mod, "main", side_effect=KeyboardInterrupt):
            self.assertEqual(mod.run(["--help"]), 130)

        closed_out = io.StringIO()
        closed_out.close()
        with mock.patch.object(sys, "stdout", closed_out):
            self.assertEqual(mod.run(["--help"]), 1)
        with mock.patch.object(sys, "stdout", None):
            self.assertEqual(mod.run(["--help"]), 1)

    def test_closed_stderr_does_not_silence_or_replace_healthy_stdout(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                "import importlib.machinery, importlib.util, io, sys; "
                f"p = {str(SHIM_PATH)!r}; "
                "l = importlib.machinery.SourceFileLoader('shim_u', p); "
                "s = importlib.util.spec_from_loader(l.name, l); "
                "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); "
                "closed_err = io.StringIO(); closed_err.close(); "
                "old_err = sys.stderr; sys.stderr = closed_err; "
                "raised = False\n"
                "try:\n"
                "    m.run(['--help'])\n"
                "except ValueError:\n"
                "    raised = True\n"
                "finally:\n"
                "    sys.stderr = old_err\n"
                "assert raised, 'expected ValueError from closed stderr'\n"
                "sys.stdout.write('STDOUT_HEALTHY\\n'); sys.stdout.flush()",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        self.assertEqual(proc.stdout, b"STDOUT_HEALTHY\n")

    def test_shim_subprocess_broken_pipe_and_preclosed_fd_exit_1_without_shutdown_diagnostic(self) -> None:
        read_fd, write_fd = os.pipe()
        os.close(read_fd)
        try:
            proc = subprocess.run(
                [sys.executable, str(SHIM_PATH), "boards"],
                stdout=write_fd,
                stderr=subprocess.PIPE,
                check=False,
            )
        finally:
            os.close(write_fd)
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn(b"Exception ignored", proc.stderr)

        proc_closed = subprocess.run(
            [
                sys.executable,
                "-c",
                "import importlib.machinery, importlib.util, os, sys; "
                f"p = {str(SHIM_PATH)!r}; "
                "l = importlib.machinery.SourceFileLoader('shim_u', p); "
                "s = importlib.util.spec_from_loader(l.name, l); "
                "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); "
                "os.close(1); sys.exit(m.run(['--help']))",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(proc_closed.returncode, 1)
        self.assertNotIn(b"Exception ignored", proc_closed.stderr)


if __name__ == "__main__":
    unittest.main()
