"""desk.last_run on a torn cron history: a row whose seq or started_ms is
not a plain finite number is no run to read, not a crash or the newest."""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))

from teeny_hands import desk  # noqa: E402


class _Store:
    class Unavailable(Exception):
        pass

    def __init__(self, runs):
        self._runs = runs

    def jobs(self):
        return [{"id": "j1", "name": "teeny.operator"}]

    def runs(self):
        return self._runs


def _run(seq, started_ms, output):
    return {"job_id": "j1", "seq": seq, "started_ms": started_ms,
            "finished_ms": 4000, "output": output}


class TornLastRunTest(unittest.TestCase):
    def last(self, runs):
        real = desk._cron_store
        desk._cron_store = lambda: _Store(runs)  # type: ignore[method-assign]
        try:
            return desk.last_run("teeny.operator", 0)
        finally:
            desk._cron_store = real  # type: ignore[method-assign]

    def test_a_torn_seq_orders_as_nothing_not_as_a_crash(self):
        good = _run(2, 2000, "good")
        for torn in ("3", float("nan"), float("inf"), True, None, [3]):
            self.assertEqual(self.last([good, _run(torn, 3000, "torn")]), "good", torn)
            self.assertEqual(self.last([_run(torn, 3000, "torn"), good]), "good", torn)
        self.assertEqual(self.last([good, _run(3, 3000, "newer")]), "newer")

    def test_a_torn_start_is_no_run(self):
        good = _run(2, 2000, "good")
        for torn in (float("inf"), float("nan"), True, "3000", None):
            self.assertEqual(self.last([good, _run(99, torn, "torn")]), "good", torn)
        self.assertIsNone(self.last([_run(99, float("inf"), "torn")]))


if __name__ == "__main__":
    unittest.main()
