import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bin/lib"))
sys.path.insert(0, str(ROOT / "hands/lib"))
from teeny_hands import hand  # noqa: E402

SPEC = importlib.util.spec_from_file_location("receipts_mod", ROOT / "bin/lib/receipts.py")
receipts = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(receipts)


class ReceiptsStderrTests(unittest.TestCase):
    def test_refused_prints_reason_and_detail_to_stderr_capped_at_300(self):
        long_detail = "missing token " + ("x" * 400)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(receipts, "gather", side_effect=hand.Refused("publish_blocked", why=long_detail)), \
             mock.patch.object(receipts.hand, "db", return_value=mock.MagicMock()), \
             mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            rc = receipts.main([])
        self.assertEqual(rc, 2)
        payload = json.loads(out.getvalue().strip())
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["refused"], "publish_blocked")
        err_line = err.getvalue().splitlines()[0]
        self.assertTrue(err_line.startswith("receipts: refused publish_blocked (missing token "))
        self.assertLessEqual(len(err_line), 300)

    def test_hand_error_prints_to_stderr_and_returns_1(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(receipts, "gather", side_effect=hand.HandError("ledger unavailable")), \
             mock.patch.object(receipts.hand, "db", return_value=mock.MagicMock()), \
             mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            rc = receipts.main([])
        self.assertEqual(rc, 1)
        self.assertIn("receipts: error ledger unavailable", err.getvalue())


if __name__ == "__main__":
    unittest.main()
