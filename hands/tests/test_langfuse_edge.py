"""Regression tests for scripts/langfuse/lf.py edge cases."""
from __future__ import annotations

import importlib.util
import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "scripts" / "langfuse" / "lf.py"
SPEC = importlib.util.spec_from_file_location("langfuse_lf_edge", TOOL)
lf = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lf)


class LangfuseEdgeTest(unittest.TestCase):
    def test_overflowing_and_subsecond_hours_are_rejected_without_crash(self):
        for bad in (["cost", "--hours", "1e308"],
                    ["cost", "--hours", "1e-4"],
                    ["cost", "--hours", "0.0001"]):
            err = io.StringIO()
            with redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
                lf.main(bad)
            self.assertEqual(ctx.exception.code, 2, bad)
            self.assertNotIn("Traceback", err.getvalue(), bad)
        # Direct since() call with overflowing or sub-second hours also raises ValueError.
        for val in (1e308, 1e-4, True, False):
            with self.assertRaises(ValueError, msg=repr(val)):
                lf.since(mock.Mock(hours=val))

    def test_positive_int_rejects_non_ascii_digits_and_underscores(self):
        with mock.patch.object(lf, "run_sql", side_effect=AssertionError("should not reach run_sql")):
            for bad in (["runs", "--limit", "\u0665"],
                        ["runs", "--limit", "1_0"],
                        ["prompts", "--width", "\uff14\uff10"],
                        ["prompts", "--width", "+10"]):
                err = io.StringIO()
                with redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
                    lf.main(bad)
                self.assertEqual(ctx.exception.code, 2, bad)
                self.assertNotIn("Traceback", err.getvalue(), bad)

    def test_solve_fits_active_token_columns_when_cached_column_is_zero(self):
        # Model with uncached=1e6 ($3) and output=1e6 ($15), cached=0 on every call.
        rs = [
            (1000.0, 0.0, 500.0, 1000.0 * 3e-6 + 500.0 * 15e-6),
            (2000.0, 0.0, 200.0, 2000.0 * 3e-6 + 200.0 * 15e-6),
        ]
        a = [[sum(r[i] * r[j] for r in rs) for j in range(3)] for i in range(3)]
        b = [sum(r[i] * r[3] for r in rs) for i in range(3)]
        p = lf.solve(a, b)
        self.assertAlmostEqual(p[0], 3e-6, places=10)
        self.assertEqual(p[1], 0.0)
        self.assertAlmostEqual(p[2], 15e-6, places=10)

    def test_solve_returns_zeros_for_rank_deficient_active_system_with_rounding_residue(self):
        # Collinear active rows (cached column is 0) leave floating-point residue on pivot elimination.
        rs = [
            (9162.78, 0.0, 38187.16, 8449.81),
            (1000.90, 0.0, 4171.40, 629.92),
        ]
        a = [[sum(r[i] * r[j] for r in rs) for j in range(3)] for i in range(3)]
        b = [sum(r[i] * r[3] for r in rs) for i in range(3)]
        self.assertEqual(lf.solve(a, b), [0.0, 0.0, 0.0])

    def test_solve_preserves_independent_columns_with_disparate_magnitudes(self):
        # Uncached tokens ~1e6 alongside output tokens = 1 must still solve accurately.
        rs = [
            (1000000.0, 0.0, 1.0, 1000000.0 * 3e-6 + 1.0 * 15e-6),
            (500000.0, 0.0, 1.0, 500000.0 * 3e-6 + 1.0 * 15e-6),
        ]
        a = [[sum(r[i] * r[j] for r in rs) for j in range(3)] for i in range(3)]
        b = [sum(r[i] * r[3] for r in rs) for i in range(3)]
        p = lf.solve(a, b)
        self.assertAlmostEqual(p[0], 3e-6, places=10)
        self.assertEqual(p[1], 0.0)
        self.assertAlmostEqual(p[2], 15e-6, places=8)

    def test_cmd_prices_handles_blank_lines_and_clickhouse_nulls(self):
        tsv = "\nmodel-a\t1000\t\\N\t500\t0.0105\nmodel-a\t2000\t0\t200\t0.009\n"
        out = io.StringIO()
        with mock.patch.object(lf, "run_sql", return_value=tsv), redirect_stdout(out):
            lf.main(["prices"])
        lines = out.getvalue().strip().splitlines()
        self.assertEqual(len(lines), 2)
        cols = lines[1].split("\t")
        self.assertEqual(cols[0], "model-a")
        self.assertEqual(cols[2], "3.000")
        self.assertEqual(cols[3], "0.000")
        self.assertEqual(cols[4], "15.000")

    def test_run_sql_missing_docker_exits_cleanly(self):
        with mock.patch.object(lf.subprocess, "run", side_effect=FileNotFoundError("docker")):
            with self.assertRaises(SystemExit) as ctx:
                lf.run_sql("SELECT 1", "TSV")
        self.assertIn("docker", str(ctx.exception).lower())


if __name__ == "__main__":
    unittest.main()
