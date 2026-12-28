"""Regression tests for hands/tasks pre-closed FD 1 detection, stdout boundary tracking, and StringIO support."""
from __future__ import annotations

import contextlib
import errno
import importlib.machinery
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
SHIM_PATH = REPO / "hands" / "tasks"


class _EfbigOnWriteStdout(io.StringIO):
    def write(self, s: str) -> int:
        raise OSError(errno.EFBIG, "File too large")


class _EfbigOnFlushStdout(io.StringIO):
    def flush(self) -> None:
        raise OSError(errno.EFBIG, "File too large")


def _load_shim():
    loader = importlib.machinery.SourceFileLoader("hands_tasks_shim_819", str(SHIM_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TasksShimFdAndFlushIsolationTest(unittest.TestCase):
    def test_caller_exceptions_including_broken_pipe_and_efbig_propagate_with_healthy_stdout(self) -> None:
        mod = _load_shim()
        cases = (
            ValueError("bad input"),
            AttributeError("missing field"),
            FileNotFoundError("missing state"),
            BrokenPipeError("unrelated socket pipe"),
            OSError(errno.EFBIG, "unrelated scratch file limit"),
        )
        for exc in cases:
            with self.subTest(exc=repr(exc)):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf), mock.patch.object(mod, "main", side_effect=exc):
                    with self.assertRaises(type(exc)):
                        mod.run(["status"])
                buf.write("still-writable")
                self.assertEqual(buf.getvalue(), "still-writable")

    def test_stdout_boundary_efbig_inside_main_is_handled_even_when_descriptor_remains_valid(self) -> None:
        mod = _load_shim()
        with contextlib.redirect_stdout(_EfbigOnWriteStdout()), mock.patch.object(
            mod, "main", side_effect=lambda _argv: (sys.stdout.write("{}\n"), 0)[1]
        ):
            self.assertEqual(mod.run(["status"]), 1)

        with contextlib.redirect_stdout(_EfbigOnFlushStdout()), mock.patch.object(
            mod, "main", side_effect=lambda _argv: (sys.stdout.write("{}\n"), sys.stdout.flush(), 0)[2]
        ):
            self.assertEqual(mod.run(["status"]), 1)

    def test_redirect_stdout_stringio_system_exit_messages_and_range_argv_work_cleanly(self) -> None:
        mod = _load_shim()
        self.assertEqual(mod.run(range(2)), 1)  # type: ignore[arg-type]
        self.assertEqual(mod.run(memoryview(b"ab")), 1)  # type: ignore[arg-type]

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.object(
            mod, "main", side_effect=lambda argv: (sys.stdout.write("ok:" + ",".join(argv)), 0)[1]
        ):
            self.assertEqual(mod.run(["probe"]), 0)
        self.assertEqual(buf.getvalue(), "ok:probe")

        for exit_arg, expected, err_expected in ((None, 0, ""), (0, 0, ""), (2, 2, ""), ("fatal", 1, "fatal\n")):
            err_buf = io.StringIO()
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(err_buf),
                mock.patch.object(mod, "main", side_effect=SystemExit(exit_arg)),
            ):
                self.assertEqual(mod.run(["probe"]), expected)
            self.assertEqual(err_buf.getvalue(), err_expected)

    def test_preclosed_os_fd1_short_circuits_before_invoking_main(self) -> None:
        code = (
            "import importlib.machinery, importlib.util, os, sys; "
            f"p = {str(SHIM_PATH)!r}; "
            "l = importlib.machinery.SourceFileLoader('shim_fd1', p); "
            "s = importlib.util.spec_from_loader(l.name, l); "
            "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); "
            "called = []; m.main = lambda a: (called.append(a), 0)[1]; "
            "os.close(1); rc = m.run(['probe']); "
            "sys.exit(0 if (rc == 1 and not called) else 9)"
        )
        proc = subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))


if __name__ == "__main__":
    unittest.main()
