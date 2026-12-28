"""Regression tests for hands/git stdout boundaries, detached wrappers, bool fds, and SystemExit diagnostics."""
from __future__ import annotations

import contextlib
import errno
import importlib.machinery
import importlib.util
import io
from pathlib import Path
import sys
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SHIM_PATH = REPO / "hands" / "git"


class _EfbigStdout(io.StringIO):
    def write(self, s: str) -> int:
        raise OSError(errno.EFBIG, "File too large")


class _BinaryBufferStdout:
    closed = False

    class _BrokenBuf:
        def write(self, _b: bytes) -> int:
            raise OSError(errno.EFBIG, "File too large")

        def flush(self) -> None:
            return None

    buffer = _BrokenBuf()

    def write(self, s: str) -> int:
        return len(s)

    def flush(self) -> None:
        return None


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


class _SigintFlushStdout(io.StringIO):
    def flush(self) -> None:
        raise KeyboardInterrupt


def _load_shim():
    loader = importlib.machinery.SourceFileLoader("hands_git_boundary_test", str(SHIM_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class GitShimBoundaryAndSystemExitTest(unittest.TestCase):
    def test_stdout_text_and_binary_boundary_errors_return_one_while_caller_errors_propagate(self) -> None:
        mod = _load_shim()
        with contextlib.redirect_stdout(_EfbigStdout()), mock.patch.object(
            mod, "main", side_effect=lambda _argv: (sys.stdout.write("{}\n"), 0)[1]
        ):
            self.assertEqual(mod.run(["status"]), 1)

        with contextlib.redirect_stdout(_BinaryBufferStdout()), mock.patch.object(  # type: ignore[arg-type]
            mod, "main", side_effect=lambda _argv: (sys.stdout.buffer.write(b"{}\n"), 0)[1]
        ):
            self.assertEqual(mod.run(["status"]), 1)

        for caller_exc in (
            OSError(errno.EFBIG, "unrelated scratch file"),
            BrokenPipeError("unrelated child rpc pipe"),
        ):
            with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(
                mod, "main", side_effect=caller_exc
            ):
                with self.assertRaises(type(caller_exc)):
                    mod.run(["status"])

    def test_detached_wrappers_boolean_fileno_range_argv_and_flush_sigint(self) -> None:
        mod = _load_shim()
        with mock.patch.object(mod, "main", return_value=0) as m_main:
            self.assertEqual(mod.run(range(0)), 1)  # type: ignore[arg-type]
            self.assertEqual(mod.run(memoryview(b"")), 1)  # type: ignore[arg-type]

            detached_out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
            detached_out.detach()
            with contextlib.redirect_stdout(detached_out):
                self.assertEqual(mod.run(["status"]), 1)

            for bool_fd in (False, True):
                with contextlib.redirect_stdout(_BoolFilenoStdout(bool_fd)), mock.patch("os.dup2") as m_dup2:  # type: ignore[arg-type]
                    self.assertEqual(mod.run(["status"]), 1)
                    m_dup2.assert_not_called()
            m_main.assert_not_called()

        with contextlib.redirect_stdout(_SigintFlushStdout()), mock.patch.object(mod, "main", return_value=0):
            self.assertEqual(mod.run(["status"]), 130)

    def test_system_exit_messages_detached_stderr_and_stdout_restoration(self) -> None:
        mod = _load_shim()
        cases: tuple[tuple[object, int, str], ...] = (
            (None, 0, ""),
            (False, 0, ""),
            (True, 1, ""),
            (2, 2, ""),
            ("bad git command", 1, "bad git command\n"),
        )
        for exit_arg, expected_rc, expected_err in cases:
            err_buf = io.StringIO()
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(err_buf),
                mock.patch.object(mod, "main", side_effect=SystemExit(exit_arg)),
            ):
                self.assertEqual(mod.run(["status"]), expected_rc)
            self.assertEqual(err_buf.getvalue(), expected_err)

        detached_err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        detached_err.detach()
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(detached_err),
            mock.patch.object(mod, "main", side_effect=SystemExit("fatal git error")),
        ):
            self.assertEqual(mod.run(["status"]), 1)

        caller_out = io.StringIO()
        with contextlib.redirect_stdout(caller_out), mock.patch.object(
            mod, "main", side_effect=lambda _argv: (setattr(sys, "stdout", io.StringIO()), None)[1]
        ):
            self.assertEqual(mod.run(["status"]), 0)
            self.assertIs(sys.stdout, caller_out)


if __name__ == "__main__":
    unittest.main()
