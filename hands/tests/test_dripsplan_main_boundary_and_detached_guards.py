"""Regression tests for dripsplan.__main__ detached wrappers, boolean fds, SystemExit normalization, and pre-closed stdout."""
from __future__ import annotations

import contextlib
import importlib
import io
from pathlib import Path
import sys
import unittest
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
LIB_DIR = TESTS_DIR.parent / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))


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


class DripsplanMainBoundaryAndDetachedGuardsTest(unittest.TestCase):
    def test_detached_text_wrappers_and_preclosed_stringio_return_one_without_calling_cli(self) -> None:
        mod = importlib.import_module("teeny_hands.dripsplan.__main__")

        detached_out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        detached_out.detach()
        with contextlib.redirect_stdout(detached_out), mock.patch(
            "teeny_hands.dripsplan.cli.main", return_value=0
        ) as m_cli:
            self.assertEqual(mod.run(["--help"]), 1)
            m_cli.assert_not_called()

        closed_out = io.StringIO()
        closed_out.close()
        with contextlib.redirect_stdout(closed_out), mock.patch(
            "teeny_hands.dripsplan.cli.main", return_value=0
        ) as m_cli:
            self.assertEqual(mod.run(["--help"]), 1)
            m_cli.assert_not_called()

        detached_err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        detached_err.detach()
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(detached_err),
            mock.patch("teeny_hands.dripsplan.cli.main", side_effect=SystemExit("config error")),
        ):
            self.assertEqual(mod.run(["validate", "plan.json"]), 1)

    def test_boolean_fileno_is_rejected_without_redirecting_stdin_fd_zero(self) -> None:
        mod = importlib.import_module("teeny_hands.dripsplan.__main__")
        for bool_fd in (False, True):
            with (
                contextlib.redirect_stdout(_BoolFilenoStdout(bool_fd)),  # type: ignore[arg-type]
                mock.patch("os.dup2") as m_dup2,
                mock.patch("teeny_hands.dripsplan.cli.main", return_value=0) as m_cli,
            ):
                self.assertEqual(mod.run(["--help"]), 1)
                m_dup2.assert_not_called()
                m_cli.assert_not_called()

    def test_system_exit_and_non_int_returns_normalize_and_restore_mutated_streams(self) -> None:
        mod = importlib.import_module("teeny_hands.dripsplan.__main__")
        exit_cases: tuple[tuple[object, int, str], ...] = (
            (None, 0, ""),
            (False, 0, ""),
            (True, 1, ""),
            (2, 2, ""),
            ("invalid dripsplan file", 1, "invalid dripsplan file\n"),
        )
        for code_arg, expected_rc, expected_err in exit_cases:
            err_buf = io.StringIO()
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(err_buf),
                mock.patch("teeny_hands.dripsplan.cli.main", side_effect=SystemExit(code_arg)),
            ):
                self.assertEqual(mod.run(["validate", "plan.json"]), expected_rc)
            self.assertEqual(err_buf.getvalue(), expected_err)

        caller_out = io.StringIO()

        def _swap_and_return_none(_argv: list[str]) -> None:
            sys.stdout = io.StringIO()
            return None

        with contextlib.redirect_stdout(caller_out), mock.patch(
            "teeny_hands.dripsplan.cli.main", side_effect=_swap_and_return_none
        ):
            self.assertEqual(mod.run(["validate", "plan.json"]), 0)
            self.assertIs(sys.stdout, caller_out)


if __name__ == "__main__":
    unittest.main()
