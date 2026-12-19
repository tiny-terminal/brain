"""bin/lib/private_dirs.py: an empty DIR or STOP is a usage error, not the
current directory."""

import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "bin" / "lib" / "private_dirs.py"


class EmptyArgumentTest(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True,
            text=True,
            cwd=REPO,
        )

    def test_empty_directory_is_refused(self) -> None:
        result = self.run_cli("")
        self.assertEqual(result.returncode, 2)
        self.assertIn("private_dirs.py", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_empty_stop_is_refused(self) -> None:
        result = self.run_cli(str(REPO), "")
        self.assertEqual(result.returncode, 2)
        self.assertIn("private_dirs.py", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_empty_directory_is_not_tightened_with_fix(self) -> None:
        result = self.run_cli("--fix", "")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("tightened", result.stderr)


if __name__ == "__main__":
    unittest.main()
