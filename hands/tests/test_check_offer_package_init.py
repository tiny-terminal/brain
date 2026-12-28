"""Regression tests for home/tools/check-offer package facade, closed-fd1 short-circuit, and argv/stdout guards."""
from __future__ import annotations

import contextlib
import errno
import importlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[2]


class _EfbigStdout(io.StringIO):
    def write(self, s: str) -> int:
        raise OSError(errno.EFBIG, "File too large")


class _EagainOnFlushStdout(io.StringIO):
    def flush(self) -> None:
        raise BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")


class CheckOfferPackageInitTest(unittest.TestCase):
    def _import_pkg(self):
        saved_path = list(sys.path)
        for key in [k for k in sys.modules if k == "home" or k.startswith("home.")]:
            sys.modules.pop(key, None)
        sys.path.insert(0, str(REPO))
        try:
            return importlib.import_module("home.tools.check-offer")
        finally:
            sys.path[:] = saved_path

    def test_package_run_validates_offer_env_names_os_environ_snapshot_and_eagain_flush(self) -> None:
        pkg = self._import_pkg()
        self.assertIsNotNone(getattr(pkg, "__file__", None))
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "offer.md"
            readme = Path(tmp) / "README.md"
            page.write_text("\n\n".join(pkg.REQUIRED_SECTIONS) + "\n", encoding="utf-8")
            readme.write_text("See docs/offer.md for details.\n", encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = pkg.run(["--page", str(page), "--readme", str(readme)])
            self.assertEqual(rc, 0)
            payload = json.loads(out.getvalue())
            self.assertEqual(payload, {"missing": [], "ok": True})

            for bad in ("--page", b"--page", range(0), memoryview(b""), [123], ["--page", "a\x00b"]):
                self.assertEqual(pkg.run(bad), 1)  # type: ignore[arg-type]

            for bad_env in ({"": "x"}, {"A=B": "x"}, {"K\x00": "x"}, {"K": "x\x00"}):
                self.assertEqual(pkg.run(["--page", str(page), "--readme", str(readme)], env=bad_env), 1)

            observed_env: dict[str, str] = {}
            with mock.patch.dict(os.environ, {"CHECK_OFFER_SNAPSHOT_SENTINEL": "present"}, clear=False):
                fake_mod = SimpleNamespace(
                    main=lambda _args: (observed_env.update(os.environ), 0)[1]
                )
                with mock.patch.object(pkg, "load_run_module", return_value=fake_mod), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(pkg.run([], env=os.environ), 0)
                self.assertEqual(observed_env.get("CHECK_OFFER_SNAPSHOT_SENTINEL"), "present")
                self.assertEqual(os.environ.get("CHECK_OFFER_SNAPSHOT_SENTINEL"), "present")

            with contextlib.redirect_stdout(_EfbigStdout()):
                self.assertEqual(pkg.run(["--page", str(page), "--readme", str(readme)]), 1)

            with contextlib.redirect_stdout(_EagainOnFlushStdout()):
                self.assertEqual(pkg.run(["--page", str(page), "--readme", str(readme)]), 1)

        with mock.patch.object(pkg, "load_run_module", side_effect=KeyboardInterrupt):
            self.assertEqual(pkg.run([]), 130)

    def test_preclosed_os_fd1_short_circuits_before_loading_run_module(self) -> None:
        code = (
            "import importlib, os, sys; "
            f"sys.path.insert(0, {str(REPO)!r}); "
            "p = importlib.import_module('home.tools.check-offer'); "
            "called = []; p.load_run_module = lambda: called.append(1); "
            "os.close(1); rc = p.run([]); "
            "sys.exit(0 if (rc == 1 and not called) else 9)"
        )
        proc = subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))


if __name__ == "__main__":
    unittest.main()
