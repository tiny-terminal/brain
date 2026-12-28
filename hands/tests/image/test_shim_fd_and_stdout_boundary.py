"""Regression tests for hands/image closed-fd1 guard, stdout boundary tracking, and SystemExit preservation."""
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
SHIM_PATH = REPO / "hands" / "image"


class _EfbigOnWriteStdout(io.StringIO):
    def write(self, s: str) -> int:
        raise OSError(errno.EFBIG, "File too large")


class _EagainOnFlushStdout(io.StringIO):
    def flush(self) -> None:
        raise BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")


class _DetachedStdout:
    closed = False

    def fileno(self) -> int:
        raise ValueError("underlying buffer has been detached")

    def write(self, s: str) -> int:
        return len(s)

    def flush(self) -> None:
        return None


class _SigintOnFlushStdout(io.StringIO):
    def flush(self) -> None:
        raise KeyboardInterrupt


class _BoolFilenoStdout:
    closed = False

    def __init__(self, fd_val: bool) -> None:
        self._fd_val = fd_val

    def fileno(self) -> bool:
        return self._fd_val

    def write(self, s: str) -> int:
        return len(s)

    def flush(self) -> None:
        return None


def _load_shim():
    loader = importlib.machinery.SourceFileLoader("hands_image_shim_test", str(SHIM_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ImageShimFdAndBoundaryTest(unittest.TestCase):
    def test_caller_exceptions_propagate_while_stdout_boundary_errors_return_one(self) -> None:
        mod = _load_shim()
        for exc in (
            ValueError("bad input"),
            AttributeError("missing attr"),
            FileNotFoundError("missing file"),
            BrokenPipeError("unrelated socket pipe"),
            OSError(errno.EFBIG, "unrelated temp file limit"),
        ):
            with self.subTest(exc=repr(exc)):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf), mock.patch.object(mod, "main", side_effect=exc):
                    with self.assertRaises(type(exc)):
                        mod.run(["probe"])
                buf.write("ok")
                self.assertEqual(buf.getvalue(), "ok")

        with contextlib.redirect_stdout(_EfbigOnWriteStdout()), mock.patch.object(
            mod, "main", side_effect=lambda _kind, _argv: (sys.stdout.write("{}\n"), 0)[1]
        ):
            self.assertEqual(mod.run(["probe"]), 1)

        with contextlib.redirect_stdout(_EagainOnFlushStdout()), mock.patch.object(mod, "main", return_value=0):
            self.assertEqual(mod.run(["probe"]), 1)

    def test_detached_stdout_range_argv_system_exit_message_and_flush_sigint(self) -> None:
        mod = _load_shim()
        with mock.patch.object(mod, "main", return_value=0) as m_main:
            self.assertEqual(mod.run(range(0)), 1)  # type: ignore[arg-type]
            self.assertEqual(mod.run(memoryview(b"")), 1)  # type: ignore[arg-type]
            with contextlib.redirect_stdout(_DetachedStdout()):  # type: ignore[arg-type]
                self.assertEqual(mod.run(["probe"]), 1)
            m_main.assert_not_called()

        with contextlib.redirect_stdout(_SigintOnFlushStdout()), mock.patch.object(mod, "main", return_value=0):
            self.assertEqual(mod.run(["probe"]), 130)

        cases: tuple[tuple[object, int, str], ...] = (
            (None, 0, ""),
            (False, 0, ""),
            (True, 1, ""),
            (0, 0, ""),
            (2, 2, ""),
            ("fatal image error", 1, "fatal image error\n"),
        )
        for exit_arg, expected, expected_err in cases:
            err_buf = io.StringIO()
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(err_buf),
                mock.patch.object(mod, "main", side_effect=SystemExit(exit_arg)),
            ):
                self.assertEqual(mod.run(["probe"]), expected)
            self.assertEqual(err_buf.getvalue(), expected_err)

    def test_preclosed_os_fd1_short_circuits_before_invoking_main(self) -> None:
        code = (
            "import importlib.machinery, importlib.util, os, sys; "
            f"p = {str(SHIM_PATH)!r}; "
            "l = importlib.machinery.SourceFileLoader('image_fd1', p); "
            "s = importlib.util.spec_from_loader(l.name, l); "
            "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); "
            "called = []; m.main = lambda k, a: (called.append((k, a)), 0)[1]; "
            "os.close(1); rc = m.run(['probe']); "
            "sys.exit(0 if (rc == 1 and not called) else 9)"
        )
        proc = subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))

    def test_real_detached_wrappers_boolean_fileno_and_interrupt_restore_stdout(self) -> None:
        mod = _load_shim()

        real_stdout = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        real_stdout.detach()
        with contextlib.redirect_stdout(real_stdout), mock.patch.object(mod, "main", return_value=0) as m_main:
            self.assertEqual(mod.run(["probe"]), 1)
            m_main.assert_not_called()

        real_stderr = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        real_stderr.detach()
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(real_stderr),
            mock.patch.object(mod, "main", side_effect=SystemExit("fatal image error")),
        ):
            self.assertEqual(mod.run(["probe"]), 1)

        mid_stdout = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with contextlib.redirect_stdout(mid_stdout), mock.patch.object(
            mod, "main", side_effect=lambda _k, _a: (mid_stdout.detach(), 0)[1]
        ):
            self.assertEqual(mod.run(["probe"]), 1)

        err_mid_stdout = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")

        def _detach_and_raise(_k: str, _a: list[str]) -> int:
            err_mid_stdout.detach()
            raise BrokenPipeError("pipe closed after detach")

        with contextlib.redirect_stdout(err_mid_stdout), mock.patch.object(mod, "main", side_effect=_detach_and_raise):
            self.assertEqual(mod.run(["probe"]), 1)

        for bool_fd in (False, True):
            with (
                contextlib.redirect_stdout(_BoolFilenoStdout(bool_fd)),  # type: ignore[arg-type]
                mock.patch("os.dup2") as m_dup2,
                mock.patch.object(mod, "main", return_value=0) as m_main,
            ):
                self.assertEqual(mod.run(["probe"]), 1)
                m_dup2.assert_not_called()
                m_main.assert_not_called()

        caller_out = io.StringIO()
        with contextlib.redirect_stdout(caller_out), mock.patch.object(
            mod, "main", side_effect=KeyboardInterrupt
        ):
            self.assertEqual(mod.run(["probe"]), 130)
            self.assertIs(sys.stdout, caller_out)


if __name__ == "__main__":
    unittest.main()
