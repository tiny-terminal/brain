"""THREADS names how many threads sampling may use: a value that is no
thread count is refused by name, not a traceback out of int() or torch."""

from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
EMBRYO = REPO / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))


def load_sample():
    spec = importlib.util.spec_from_file_location("embryo_sample", EMBRYO / "sample.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ThreadsEnv(unittest.TestCase):
    def test_a_thread_count_is_read_plainly(self):
        sample = load_sample()
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(sample.threads(), 16)
        with mock.patch.dict(os.environ, {"THREADS": "8"}):
            self.assertEqual(sample.threads(), 8)

    def test_a_value_that_is_no_thread_count_is_refused_by_name(self):
        sample = load_sample()
        for bad in ("", "abc", "0", "-1", "1_0", " 8", "8 ", "+8", "1025"):
            with self.subTest(bad=bad), mock.patch.dict(os.environ, {"THREADS": bad}):
                with self.assertRaises(SystemExit) as caught:
                    sample.threads()
                self.assertIn("THREADS", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
