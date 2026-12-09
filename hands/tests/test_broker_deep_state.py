"""bin/broker: a broker state file nested too deeply reads as its fallback,
and a request body nested too deeply is refused — instead of crashing the run.

The broker's daily counters (wakes set, PRs opened, PR updates, diary commits,
fetches) each parse their own state file under (OSError, ValueError) only, so
a file nested 20000 deep raised a raw RecursionError out of the run; the
request-body parse in Handler._body did the same instead of refusing the body.
"""

import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "lib"))
sys.path.insert(0, str(REPO / "bin" / "lib"))

import broker  # noqa: E402
from teeny_hands import hand  # noqa: E402

NOW = 1_796_000_000.0
DAY = dt.datetime.fromtimestamp(NOW, dt.timezone.utc).strftime("%Y-%m-%d")
DEEP = "[" * 20000 + "]" * 20000


class BrokerDeepStateTest(unittest.TestCase):
    """A deeply-nested broker state file, or request body, is a fallback."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"TEENY_ROOT": str(self.root), "TEENY_NOW": str(NOW)})
        self.env.start()
        hand._ENV_CACHE = None
        self.state = self.root / "state" / "broker"
        self.state.mkdir(parents=True)

    def tearDown(self):
        hand._ENV_CACHE = None
        self.env.stop()
        self.tmp.cleanup()

    def _plant(self, name, text):
        (self.state / name).write_text(text)

    def test_a_deeply_nested_wakes_set_reads_as_fresh(self):
        self._plant("wakes-set.json", DEEP)
        self.assertEqual(broker._set_today(), {"day": DAY, "runs": 0, "names": []})

    def test_a_deeply_nested_prs_file_reads_as_zero(self):
        self._plant("prs-opened.json", DEEP)
        self.assertEqual(broker._prs_today(), {"day": DAY, "count": 0})

    def test_a_deeply_nested_pr_updates_file_reads_as_empty(self):
        self._plant("pr-updates.json", DEEP)
        self.assertEqual(broker._updates_today(), {"day": DAY, "counts": {}})

    def test_a_deeply_nested_pr_updates_file_still_counts_the_update(self):
        self._plant("pr-updates.json", DEEP)
        broker._count_update(42)
        self.assertEqual(broker._updates_today(), {"day": DAY, "counts": {"42": 1}})

    def test_a_deeply_nested_diary_file_reads_as_zero(self):
        self._plant("diary-commits.json", DEEP)
        self.assertEqual(broker._diary_today(), {"day": DAY, "count": 0})

    def test_a_deeply_nested_fetches_file_reads_as_zero(self):
        self._plant("fetches.json", DEEP)
        self.assertEqual(broker._fetches_today(), {"day": DAY, "count": 0})

    def test_a_deeply_nested_body_is_refused_not_a_crash(self):
        handler = object.__new__(broker.Handler)
        handler.headers = {"Content-Length": str(len(DEEP)), "Transfer-Encoding": None}
        handler.rfile = io.BytesIO(DEEP.encode())
        with self.assertRaises(broker.Refused) as caught:
            handler._body()
        self.assertEqual(str(caught.exception), "the body is not JSON")

    def test_a_valid_saved_prs_file_is_still_read(self):
        self._plant("prs-opened.json", json.dumps({"day": DAY, "count": 3}))
        self.assertEqual(broker._prs_today(), {"day": DAY, "count": 3})

    def test_a_valid_body_is_still_read(self):
        raw = b'{"id": 1, "outcome": "declined", "why": "x"}'
        handler = object.__new__(broker.Handler)
        handler.headers = {"Content-Length": str(len(raw)), "Transfer-Encoding": None}
        handler.rfile = io.BytesIO(raw)
        self.assertEqual(handler._body(), {"id": 1, "outcome": "declined", "why": "x"})


if __name__ == "__main__":
    unittest.main()
