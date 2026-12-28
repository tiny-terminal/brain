"""Regression tests for scripts package registry, symlink containment, env snapshot, and closed-fd1 runner."""
from __future__ import annotations

import contextlib
import errno
import importlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[2]


class _EagainFlushStdout(io.StringIO):
    def flush(self) -> None:
        raise BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")


class ScriptsPackageRegistryTest(unittest.TestCase):
    def _import_scripts(self):
        saved_path = list(sys.path)
        for key in [k for k in sys.modules if k == "scripts" or k.startswith("scripts.")]:
            sys.modules.pop(key, None)
        sys.path.insert(0, str(REPO))
        try:
            return importlib.import_module("scripts")
        finally:
            sys.path[:] = saved_path

    def test_discovers_langfuse_rejects_escaping_symlinks_and_runs_isolated_scripts(self) -> None:
        pkg = self._import_scripts()
        self.assertIsNotNone(getattr(pkg, "__file__", None))
        self.assertIn("langfuse", pkg.list_scripts())
        self.assertEqual(pkg.resolve_script("langfuse"), (REPO / "scripts" / "langfuse" / "lf.py").resolve())

        for bad_name in ("", "../bin", "langfuse/lf.py", "UPPER", "-leading", "trailing-", "a\x00b"):
            with self.assertRaises(ValueError):
                pkg.resolve_script(bad_name)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "scripts"
            outside = Path(tmp) / "outside"
            (root / "diag-check").mkdir(parents=True)
            (root / "abort-check").mkdir(parents=True)
            outside.mkdir(parents=True)
            (root / "diag-check" / "run.py").write_text(
                "import os\n"
                "def main(argv):\n"
                "    print(os.environ.get('SCRIPTS_PKG_VAR', 'missing'), len(argv))\n"
                "    return 0\n",
                encoding="utf-8",
            )
            (root / "abort-check" / "run.py").write_text(
                "def main(argv):\n    raise SystemExit('diag failure')\n",
                encoding="utf-8",
            )
            (outside / "run.py").write_text("def main(argv): return 0\n", encoding="utf-8")
            (root / "escape-dir").symlink_to(outside, target_is_directory=True)
            (root / "escape-file").mkdir()
            (root / "escape-file" / "run.py").symlink_to(outside / "run.py")

            self.assertEqual(pkg.list_scripts(root=root), ("abort-check", "diag-check"))
            with self.assertRaises(LookupError):
                pkg.resolve_script("escape-dir", root=root)
            with self.assertRaises(LookupError):
                pkg.resolve_script("escape-file", root=root)

            saved_var = os.environ.get("SCRIPTS_PKG_VAR")
            try:
                os.environ["SCRIPTS_PKG_VAR"] = "preserved_env"
                out_buf = io.StringIO()
                with contextlib.redirect_stdout(out_buf):
                    rc = pkg.run_script("diag-check", ["--hours", "6"], env=os.environ, root=root)
                self.assertEqual(rc, 0)
                self.assertEqual(out_buf.getvalue().strip(), "preserved_env 2")
            finally:
                if saved_var is None:
                    os.environ.pop("SCRIPTS_PKG_VAR", None)
                else:
                    os.environ["SCRIPTS_PKG_VAR"] = saved_var

            for bad_env in ({"": "x"}, {"A=B": "x"}, {"K": "x\x00"}):
                self.assertEqual(pkg.run_script("diag-check", [], env=bad_env, root=root), 1)

            for bad_argv in ("--hours", b"--hours", range(0), memoryview(b""), [123], ["bad\x00arg"]):
                self.assertEqual(pkg.run_script("diag-check", bad_argv, root=root), 1)  # type: ignore[arg-type]

            err_buf = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err_buf):
                self.assertEqual(pkg.run_script("abort-check", [], root=root), 1)
            self.assertEqual(err_buf.getvalue(), "diag failure\n")

            with contextlib.redirect_stdout(_EagainFlushStdout()):
                self.assertEqual(pkg.run_script("diag-check", [], root=root), 1)

    def test_preclosed_os_fd1_short_circuits_run_script(self) -> None:
        code = (
            "import importlib, os, sys; "
            f"sys.path.insert(0, {str(REPO)!r}); "
            "pkg = importlib.import_module('scripts'); "
            "called = []; pkg.load_script = lambda *a, **k: called.append(1); "
            "os.close(1); rc = pkg.run_script('langfuse', ['--help']); "
            "sys.exit(0 if (rc == 1 and not called) else 9)"
        )
        proc = subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))


if __name__ == "__main__":
    unittest.main()
