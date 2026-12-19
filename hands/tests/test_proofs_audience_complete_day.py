"""The audience proof counts a day only when every number was read.

bin/stats-snapshot lands the sources that answered and skips the
rest, so a partial day summed as it stands is not the audience
total: it drops by whatever went unread and rises again when that
source answers next.
"""

from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))

import proofs  # noqa: E402

TODAY = dt.date(2026, 12, 19)
AT = dt.datetime(2026, 12, 19, 12, tzinfo=dt.timezone.utc).timestamp()
PARTS = (("moltbook", "followers"), ("moltbook", "karma"),
         ("github", "followers"), ("github", "stars"))


class FakeLedgers:
    def __init__(self, rows):
        self._rows = rows

    def rows(self, sql, params=()):
        return self._rows


def complete_day(day: dt.date, x_followers: float) -> list[dict]:
    rows = [{"date": day.isoformat(), "source": "x",
             "metric": "followers", "value": x_followers}]
    rows += [{"date": day.isoformat(), "source": source,
              "metric": metric, "value": 10} for source, metric in PARTS]
    return rows


class ProofsAudienceCompleteDayTest(unittest.TestCase):
    def test_a_partial_day_is_no_reading_not_a_collapse(self):
        rows = []
        for weeks_ago, x_followers in ((0, 130), (1, 120), (2, 110), (3, 100)):
            rows += complete_day(TODAY - dt.timedelta(days=7 * weeks_ago),
                                 x_followers)
        # Yesterday only X answered, with a small count: summed as a
        # total it would end the run, but it is not a total.
        rows.append({"date": (TODAY - dt.timedelta(days=1)).isoformat(),
                     "source": "x", "metric": "followers", "value": 1})
        rises, _note = proofs.audience(FakeLedgers(rows), AT)
        self.assertEqual(rises, 3)

    def test_a_returning_source_is_not_a_rise(self):
        rows = []
        for weeks_ago in range(4):
            day = TODAY - dt.timedelta(days=7 * weeks_ago)
            rows.append({"date": day.isoformat(), "source": "x",
                         "metric": "followers", "value": 100})
        # Moltbook answers again today; no day has every number, so
        # there is no total to rise.
        rows.append({"date": TODAY.isoformat(), "source": "moltbook",
                     "metric": "karma", "value": 500})
        rises, note = proofs.audience(FakeLedgers(rows), AT)
        self.assertEqual(rises, 0)
        self.assertIn("every audience number", note)


if __name__ == "__main__":
    unittest.main()
