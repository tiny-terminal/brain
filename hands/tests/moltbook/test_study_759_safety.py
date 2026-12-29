"""Safety tests for teeny_hands.moltbook.study: non-finite scores, unhashable post IDs, and single-line/partial summary_lines."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest import mock

from .support import HOUR, T0, Scratch
from teeny_hands.moltbook import reads, study


def iso(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")


class StudySafety759Test(Scratch):
    def test_number_and_best_handle_nonfinite_scores_and_unhashable_ids(self) -> None:
        self.assertEqual(study._number(float("nan")), 0)
        self.assertEqual(study._number(float("inf")), 0)
        self.assertEqual(study._number(float("-inf")), 0)
        self.assertEqual(study._number(True), 0)

        posts = [
            {"id": ["unhashable"], "created_at": iso(T0 - HOUR), "score": 99},
            {"id": True, "created_at": iso(T0 - HOUR), "score": 99},
            {"id": "p1", "created_at": "  " + iso(T0 - HOUR) + "  ", "score": float("nan"), "comment_count": float("inf")},
        ]
        best = study._best(posts, T0 - 2 * HOUR, 5)
        self.assertEqual(len(best), 1)
        self.assertEqual((best[0]["id"], best[0]["score"], best[0]["comment_count"]), ("p1", 0, 0))

    def test_summary_lines_survives_partial_tables_and_collapses_multiline_titles(self) -> None:
        self.assertEqual(study.summary_lines(None or {}), [])
        partial = {
            "7d": {
                "posts": {
                    "by_format": [
                        {"format": "audit", "n": 2, "median_score": 10, "best_score": 15, "median_comments": 4},
                        {
                            "format": "claim",
                            "n": 1,
                            "median_score": 1,
                            "best_score": 1,
                            "median_comments": 0,
                            "worst": {"id": "p2", "score": 1, "title": "line one\nline two"},
                        },
                    ]
                }
            }
        }
        lines = study.summary_lines(partial)
        self.assertEqual(len(lines), 1)
        self.assertNotIn("\n", lines[0])
        self.assertIn('"line one line two"', lines[0])

    def test_read_tolerates_non_mapping_feed_response(self) -> None:
        with mock.patch.object(reads, "feed", return_value=None):
            got = study._read(None)
        self.assertEqual(got["top"], [])
