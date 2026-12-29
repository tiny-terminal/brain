"""Regression tests for hands/slopcash import safety, argv guards, SIGINT exit 130, and broken-pipe shutdown."""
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
SHIM_PATH = REPO / "hands" / "slopcash"


def _load_shim():
    loader = importlib.machinery.SourceFileLoader("hands_slopcash_shim", str(SHIM_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SlopcashShimGuardsTest(unittest.TestCase):
    def test_shim_imports_without_exiting_deduplicates_sys_path_and_guards_argv_and_sigint(self) -> None:
        mod = _load_shim()
        self.assertTrue(callable(getattr(mod, "run", None)))
        lib_dir = str((REPO / "hands" / "lib").resolve())
        count_before = sys.path.count(lib_dir)
        _load_shim()
        self.assertEqual(sys.path.count(lib_dir), count_before)

        self.assertEqual(mod.run("not-an-argv-list"), 1)  # type: ignore[arg-type]
        self.assertEqual(mod.run(b"raw"), 1)  # type: ignore[arg-type]
        self.assertEqual(mod.run([123]), 1)  # type: ignore[list-item]

        with mock.patch.object(mod, "main", side_effect=KeyboardInterrupt):
            self.assertEqual(mod.run(["--help"]), 130)

        with (
            mock.patch.object(mod, "main", return_value=0),
            mock.patch.object(sys.stdout, "flush", side_effect=KeyboardInterrupt),
        ):
            self.assertEqual(mod.run(["--help"]), 130)

        closed_out = io.StringIO()
        closed_out.close()
        with mock.patch.object(sys, "stdout", closed_out):
            self.assertEqual(mod.run(["--help"]), 1)
        with mock.patch.object(sys, "stdout", None):
            self.assertEqual(mod.run(["--help"]), 1)

    def test_unrelated_os_error_in_main_or_flush_does_not_silence_healthy_stdout(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                "import importlib.machinery, importlib.util, sys\n"
                "from unittest import mock\n"
                f"p = {str(SHIM_PATH)!r}\n"
                "l = importlib.machinery.SourceFileLoader('shim_u', p)\n"
                "s = importlib.util.spec_from_loader(l.name, l)\n"
                "m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
                "for kind in ('main', 'flush'):\n"
                "    raised = False\n"
                "    try:\n"
                "        if kind == 'main':\n"
                "            with mock.patch.object(m, 'main', side_effect=OSError('disk error')):\n"
                "                m.run(['--help'])\n"
                "        else:\n"
                "            with mock.patch.object(m, 'main', return_value=0), "
                "mock.patch.object(sys.stdout, 'flush', side_effect=OSError('hook error')):\n"
                "                m.run(['--help'])\n"
                "    except OSError:\n"
                "        raised = True\n"
                "    assert raised, f'expected OSError from {kind} to propagate'\n"
                "sys.stdout.write('STDOUT_HEALTHY\\n'); sys.stdout.flush()\n",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        self.assertEqual(proc.stdout, b"STDOUT_HEALTHY\n")

    def test_shim_subprocess_broken_pipe_and_preclosed_fd_exit_cleanly_without_shutdown_diagnostic(self) -> None:
        read_fd, write_fd = os.pipe()
        os.close(read_fd)
        try:
            proc = subprocess.run(
                [sys.executable, str(SHIM_PATH), "--help"],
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
                "import importlib.machinery, importlib.util, os, sys\n"
                f"p = {str(SHIM_PATH)!r}\n"
                "l = importlib.machinery.SourceFileLoader('shim_u', p)\n"
                "s = importlib.util.spec_from_loader(l.name, l)\n"
                "m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
                "os.close(1)\n"
                "rc = m.run(['--help'])\n"
                "assert rc == 1, f'expected rc=1, got {rc}'\n"
                "os.fstat(1)\n"
                "sys.exit(0)\n",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(proc_closed.returncode, 0, proc_closed.stderr.decode("utf-8", "replace"))
        self.assertEqual(proc_closed.stderr, b"")


if __name__ == "__main__":
    unittest.main()
