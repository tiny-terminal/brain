"""bin/evolve's FileReviewer: a review file nested too deeply to parse is a
clean EvolveError, never a traceback.

`FileReviewer.review` reads the filed review for a candidate and raises
EvolveError when the file cannot be read (missing is a default approve, a
torn file is an EvolveError). A review file nested too deeply used to let
the raw RecursionError escape and kill the run instead: the same read, the
same failure, a different exception. Now it fails the way every other
unreadable review does.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import evolve  # noqa: E402


class FileReviewerDeepReview(unittest.TestCase):
    """FileReviewer.review: the filed review cannot be read."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.reviewer = evolve.FileReviewer(self.folder)

    def tearDown(self):
        self.tmp.cleanup()

    def _review(self):
        return self.reviewer.review({"cand": 1, "round": 0})

    def test_a_missing_review_is_the_default_approve(self):
        self.assertEqual(self._review(), {"verdict": "approve", "findings": [], "note": "the operator's own proposal: no reviewer turn"})

    def test_a_torn_review_is_a_clean_evolve_error(self):
        (self.folder / "cand-1.review-0.json").write_text("{not json", encoding="utf-8")
        with self.assertRaises(evolve.EvolveError):
            self._review()

    def test_a_review_nested_too_deeply_is_a_clean_evolve_error(self):
        (self.folder / "cand-1.review-0.json").write_text("[" * 10000 + "]" * 10000, encoding="utf-8")
        with self.assertRaises(RecursionError):
            json.loads("[" * 10000 + "]" * 10000)
        with self.assertRaises(evolve.EvolveError):
            self._review()

    def test_a_readable_review_is_returned_as_is(self):
        (self.folder / "cand-1.review.json").write_text(
            json.dumps({"verdict": "revise", "findings": [{"file": "a.py", "problem": "p", "fix": "f"}]}),
            encoding="utf-8",
        )
        self.assertEqual(self._review()["verdict"], "revise")


if __name__ == "__main__":
    unittest.main()
