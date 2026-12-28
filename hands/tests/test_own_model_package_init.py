"""Regression tests for brain/skills/own-model/__init__.py embryo facade, sibling sys.modules isolation, and fd1 guards."""
from __future__ import annotations

import contextlib
import errno
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[2]
PKG_INIT = REPO / "brain" / "skills" / "own-model" / "__init__.py"


class _EagainFlushStdout(io.StringIO):
    def flush(self) -> None:
        raise BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")


def _load_own_model_pkg():
    assert PKG_INIT.is_file(), f"missing {PKG_INIT}"
    spec = importlib.util.spec_from_file_location("own_model_skill_pkg_test", PKG_INIT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class OwnModelPackageFacadeTest(unittest.TestCase):
    def test_discovers_embryo_modules_enforces_containment_and_isolates_sibling_sys_modules(self) -> None:
        pkg = _load_own_model_pkg()
        self.assertEqual(
            pkg.list_embryo_modules(),
            ("clean", "make_release", "sample", "story", "train"),
        )
        self.assertEqual(
            pkg.resolve_embryo_module("story"),
            (REPO / "brain" / "skills" / "own-model" / "embryo" / "story.py").resolve(),
        )

        for bad_name in ("", "__init__", "__main__", "_secret", "../SKILL", "UPPER", "story.py", "a\x00b"):
            with self.assertRaises(ValueError):
                pkg.resolve_embryo_module(bad_name)

        with tempfile.TemporaryDirectory() as tmp:
            embryo_dir = Path(tmp) / "embryo"
            outside = Path(tmp) / "outside"
            embryo_dir.mkdir(parents=True)
            outside.mkdir(parents=True)
            (embryo_dir / "clean.py").write_text("TAG = 'local_clean'\n", encoding="utf-8")
            (embryo_dir / "story.py").write_text(
                "import clean, os\n"
                "def main(argv):\n"
                "    print(clean.TAG, os.environ.get('OWN_MODEL_TEST_VAR', 'none'), len(argv))\n"
                "    return 0\n",
                encoding="utf-8",
            )
            (outside / "evil.py").write_text("def main(argv): return 0\n", encoding="utf-8")
            (embryo_dir / "linked.py").symlink_to(outside / "evil.py")

            self.assertEqual(pkg.list_embryo_modules(root=embryo_dir), ("clean", "story"))
            with self.assertRaises(LookupError):
                pkg.resolve_embryo_module("linked", root=embryo_dir)

            had_clean = "clean" in sys.modules
            prev_clean = sys.modules.get("clean")
            had_story = "story" in sys.modules
            prev_story = sys.modules.get("story")
            saved_var = os.environ.get("OWN_MODEL_TEST_VAR")
            try:
                # Explicitly place a negative-cache None entry in sys.modules['clean'] and verify exact restoration.
                sys.modules["clean"] = None  # type: ignore[assignment]
                sys.modules.pop("story", None)
                os.environ["OWN_MODEL_TEST_VAR"] = "kept_env"
                out_buf = io.StringIO()
                with contextlib.redirect_stdout(out_buf):
                    rc = pkg.run_embryo_module("story", ["--n", "1"], env=os.environ, root=embryo_dir)
                self.assertEqual(rc, 0)
                self.assertEqual(out_buf.getvalue().strip(), "local_clean kept_env 2")
                self.assertIn("clean", sys.modules)
                self.assertIsNone(sys.modules["clean"])
                self.assertNotIn("story", sys.modules)
            finally:
                if had_clean:
                    sys.modules["clean"] = prev_clean  # type: ignore[assignment]
                else:
                    sys.modules.pop("clean", None)
                if had_story:
                    sys.modules["story"] = prev_story  # type: ignore[assignment]
                else:
                    sys.modules.pop("story", None)
                if saved_var is None:
                    os.environ.pop("OWN_MODEL_TEST_VAR", None)
                else:
                    os.environ["OWN_MODEL_TEST_VAR"] = saved_var

            for bad_env in ({"": "x"}, {"A=B": "x"}, {"K": "x\x00"}):
                self.assertEqual(pkg.run_embryo_module("story", [], env=bad_env, root=embryo_dir), 1)

            for bad_argv in ("--n", b"--n", range(0), memoryview(b""), [123], ["bad\x00arg"]):
                self.assertEqual(pkg.run_embryo_module("story", bad_argv, root=embryo_dir), 1)  # type: ignore[arg-type]

            with contextlib.redirect_stdout(_EagainFlushStdout()):
                self.assertEqual(pkg.run_embryo_module("story", [], root=embryo_dir), 1)

    def test_preclosed_os_fd1_short_circuits_run_embryo_module(self) -> None:
        code = (
            "import importlib.util, os, sys; "
            f"p = {str(PKG_INIT)!r}; "
            "s = importlib.util.spec_from_file_location('om_fd1', p); "
            "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); "
            "called = []; m.load_embryo_module = lambda *a, **k: called.append(1); "
            "os.close(1); rc = m.run_embryo_module('story', []); "
            "sys.exit(0 if (rc == 1 and not called) else 9)"
        )
        proc = subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))


if __name__ == "__main__":
    unittest.main()
