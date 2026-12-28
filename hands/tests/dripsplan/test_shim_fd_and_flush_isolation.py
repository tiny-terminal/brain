"""Regression tests for hands/dripsplan argv guards, pre-closed fd 1 repair, and stdout error isolation."""
from __future__ import annotations

import contextlib
import importlib.machinery
import io
import importlib.util
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
SHIM_PATH = REPO / "hands" / "dripsplan"


def _load_shim():
    loader = importlib.machinery.SourceFileLoader("hands_dripsplan_shim_818", str(SHIM_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class DripsplanShimIsolationTest(unittest.TestCase):
    def test_rejects_invalid_argv_and_normalizes_system_exit_and_flush_sigint(self) -> None:
        mod = _load_shim()
        for bad in ("not-a-sequence", b"raw", memoryview(b"ab"), range(2), [123]):
            self.assertEqual(mod.run(bad), 1)  # type: ignore[arg-type]

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(mod.run(["--help"]), 0)
        self.assertIn("dripsplan", buf.getvalue().lower())

        with mock.patch.object(mod, "main", side_effect=SystemExit(0)):
            self.assertEqual(mod.run(["--help"]), 0)
        with mock.patch.object(mod, "main", side_effect=SystemExit("bad flag")):
            self.assertEqual(mod.run(["--help"]), 1)
        with (
            mock.patch.object(mod, "main", return_value=0),
            mock.patch.object(sys.stdout, "flush", side_effect=KeyboardInterrupt),
        ):
            self.assertEqual(mod.run(["--help"]), 130)

    def test_unrelated_os_error_in_main_or_flush_does_not_silence_healthy_stdout(self) -> None:
        probe = (
            "import importlib.machinery, importlib.util, sys\n"
            "from unittest import mock\n"
            f"p = {str(SHIM_PATH)!r}\n"
            "l = importlib.machinery.SourceFileLoader('dp_u', p)\n"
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
            "print('STDOUT_OK', flush=True)\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", probe],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        self.assertEqual(proc.stdout, b"STDOUT_OK\n")

    def test_preclosed_fd1_repairs_descriptor_to_devnull_and_returns_1_cleanly(self) -> None:
        probe = (
            "import importlib.machinery, importlib.util, os, sys\n"
            f"p = {str(SHIM_PATH)!r}\n"
            "l = importlib.machinery.SourceFileLoader('dp_fd', p)\n"
            "s = importlib.util.spec_from_loader(l.name, l)\n"
            "m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
            "os.close(1)\n"
            "rc = m.run(['--help'])\n"
            "assert rc == 1, f'expected rc=1, got {rc}'\n"
            "os.fstat(1)\n"
            "sys.exit(0)\n"
        )
        proc = subprocess.run([sys.executable, "-c", probe], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        self.assertEqual(proc.stderr, b"")


if __name__ == "__main__":
    unittest.main()
