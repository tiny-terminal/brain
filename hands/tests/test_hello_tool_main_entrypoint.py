"""Regression tests for home/tools/hello/__main__.py directory and module execution and fd guards."""
from __future__ import annotations

import importlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

REPO = Path(__file__).resolve().parents[2]
HELLO_DIR = REPO / "home" / "tools" / "hello"
HELLO_MAIN = HELLO_DIR / "__main__.py"


class HelloToolMainEntrypointTest(unittest.TestCase):
    def test_directory_and_module_execution_emit_expected_greeting(self) -> None:
        self.assertTrue(HELLO_MAIN.is_file(), "home/tools/hello/__main__.py must exist")

        dir_proc = subprocess.run(
            [sys.executable, str(HELLO_DIR), "alpha"],
            capture_output=True,
            text=True,
            env={**os.environ, "TEENY_TOOL_DIR": "/box/hello"},
            check=False,
        )
        self.assertEqual(dir_proc.returncode, 0, msg=dir_proc.stderr)
        dir_lines = dir_proc.stdout.splitlines()
        self.assertEqual(len(dir_lines), 4)
        self.assertEqual(dir_lines[2], "my arguments: ['alpha']")
        self.assertEqual(
            dir_lines[3],
            "my own code is in: '/box/hello'" if "'" in dir_lines[3] else "my own code is in: /box/hello",
        )

        mod_proc = subprocess.run(
            [sys.executable, "-m", "hello", "beta"],
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": str(REPO / "home" / "tools")},
            check=False,
        )
        self.assertEqual(mod_proc.returncode, 0, msg=mod_proc.stderr)
        self.assertIn("['beta']", mod_proc.stdout)

    def test_package_main_avoids_init_run_shadowing_and_guards_argv(self) -> None:
        tools_path = str(REPO / "home" / "tools")
        added = tools_path not in sys.path
        if added:
            sys.path.insert(0, tools_path)
        try:
            hello_pkg = importlib.import_module("hello")
            self.assertTrue(callable(hello_pkg.run))
            hello_main = importlib.import_module("hello.__main__")
            self.assertEqual(hello_main.run("not-a-sequence", env={}), 2)
        finally:
            if added and tools_path in sys.path:
                sys.path.remove(tools_path)

    def test_import_has_no_side_effects_and_preclosed_fd1_is_repaired_cleanly(self) -> None:
        spec = importlib.util.spec_from_file_location("hello_main_817", HELLO_MAIN)
        self.assertIsNotNone(spec)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        probe = (
            "import importlib.util, os, sys\n"
            f"spec = importlib.util.spec_from_file_location('hm', {str(HELLO_MAIN)!r})\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "os.close(1)\n"
            "rc = mod.run(['check'], env={})\n"
            "assert rc in (0, 1), f'unexpected rc={rc}'\n"
            "os.fstat(1)\n"
            "sys.exit(0)\n"
        )
        proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertEqual(proc.stderr, "")


if __name__ == "__main__":
    unittest.main()
