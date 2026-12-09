"""`hands/x reply-cap` and the raised cold-reply reserve (#1081).

The case behind it: replies in strangers' threads barely land (299 over 7
days, miss 0.903), while the daily cap of 50 replies was hit on 12-01 to
12-05. The reserve already existed at 20; this raises the default to 35
so cold traffic stops at 15 total replies a day, and adds a read-only
probe so the next audit can tell "didn't work" from "never shipped".
"""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "hands" / "lib"))

from teeny_hands import hand  # noqa: E402
from teeny_hands.x import cli, posting_rules, publish  # noqa: E402

NOW = 1_795_000_000.0


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        (Path(self.tmp.name) / "secrets").mkdir()
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = self.tmp.name
        os.environ["TEENY_NOW"] = str(NOW)
        os.environ.pop("DRY_RUN", None)
        self._write_env("MIND=1\n")
        self.conn = publish._db()
        posting_rules.ensure_schema(self.conn)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def _write_env(self, text):
        (Path(self.tmp.name) / "secrets" / "teeny.env").write_text(text)
        hand._ENV_CACHE = None

    def set_reserve(self, value):
        """X_REPLY_RESERVE in secrets/teeny.env (None leaves it unset)."""
        text = "MIND=1\n" if value is None else f"MIND=1\nX_REPLY_RESERVE={value}\n"
        self._write_env(text)

    def own_reply(self, post_id, at=NOW - 30):
        self.conn.execute(
            "INSERT INTO x_posts (id, kind, text, created_at) VALUES (?, 'reply', ?, ?)",
            (str(post_id), "a reply", at))
        self.conn.commit()

    def day_of(self, when):
        return datetime.fromtimestamp(when, tz=timezone.utc).strftime("%Y-%m-%d")


class ReserveDefault(Scratch):
    def test_default_reserve_is_35(self):
        self.assertEqual(posting_rules.reply_reserve(), 35)
        self.assertEqual(posting_rules.reply_cap(), 50)

    def test_probe_reports_the_default_shape(self):
        for i in range(9):
            self.own_reply(900 + i)
        status = publish.reply_cap_status()
        self.assertEqual(status, {
            "day": self.day_of(NOW),
            "cap": 50,
            "reserve": 35,
            "reserve_source": "default",
            "env_raw": None,
            "clamped": False,
            "cold_ceiling": 15,
            "replies_today": 9,
            "cold_open": True,
        })

    def test_cli_verb_returns_the_probe(self):
        for i in range(9):
            self.own_reply(900 + i)
        status = cli._reply_cap(None, None)
        self.assertEqual(status["reserve"], 35)
        self.assertEqual(status["cold_ceiling"], 15)
        self.assertEqual(status["replies_today"], 9)
        args = cli.parser().parse_args(["reply-cap"])
        self.assertIs(args.handler, cli._reply_cap)


class ColdCeiling(Scratch):
    def test_cold_refused_at_fifteen_warm_allowed_to_cap(self):
        for i in range(14):
            self.own_reply(900 + i)
        posting_rules.check_reply_cap(self.conn, cold=True)
        self.own_reply(915)
        with self.assertRaises(hand.Refused) as caught:
            posting_rules.check_reply_cap(self.conn, cold=True)
        self.assertEqual(caught.exception.detail["rule"], "cold_reply_share")
        self.assertEqual(caught.exception.detail["cap"], 15)
        posting_rules.check_reply_cap(self.conn, cold=False)
        for i in range(16, 50):
            self.own_reply(900 + i)
        posting_rules.check_reply_cap(self.conn, cold=False)
        self.own_reply(950)
        with self.assertRaises(hand.Refused) as caught:
            posting_rules.check_reply_cap(self.conn, cold=False)
        self.assertEqual(caught.exception.detail["rule"], "reply_cap")


class ReserveEnv(Scratch):
    def test_env_above_cap_clamps(self):
        self.set_reserve("80")
        self.assertEqual(posting_rules.reply_reserve(), 50)
        status = publish.reply_cap_status()
        self.assertEqual(status["reserve"], 50)
        self.assertEqual(status["reserve_source"], "env")
        self.assertEqual(status["env_raw"], "80")
        self.assertTrue(status["clamped"])
        self.assertEqual(status["cold_ceiling"], 0)
        self.assertFalse(status["cold_open"])

    def test_env_below_zero_clamps(self):
        self.set_reserve("-5")
        self.assertEqual(posting_rules.reply_reserve(), 0)
        self.assertEqual(publish.reply_cap_status()["cold_ceiling"], 50)

    def test_non_integer_env_keeps_default(self):
        self.set_reserve("many")
        self.assertEqual(posting_rules.reply_reserve(), 35)
        status = publish.reply_cap_status()
        self.assertEqual(status["reserve_source"], "default")
        self.assertEqual(status["env_raw"], "many")
        self.assertFalse(status["clamped"])

    def test_nan_env_keeps_default(self):
        self.set_reserve("nan")
        self.assertEqual(posting_rules.reply_reserve(), 35)
        status = publish.reply_cap_status()
        self.assertEqual(status["reserve_source"], "default")
        self.assertEqual(status["env_raw"], "nan")
        self.assertFalse(status["clamped"])


class ProbeFailure(Scratch):
    def test_ledger_read_failure_is_a_hand_error(self):
        self.conn.close()
        with self.assertRaises(hand.HandError) as caught:
            posting_rules.reply_cap_status(self.conn)
        self.assertIn("reply ledger could not be read", str(caught.exception))

    def test_ledger_unreadable_exits_1_with_no_counts(self):
        import contextlib
        import io
        import json

        # A root with no ledger at all — and a `#` in its name, so an
        # opener that interpolates the raw path into a URI would truncate
        # it, drop `mode=ro`, and create a stray file instead of failing.
        fresh = Path(self.tmp.name) / "led#ger"
        (fresh / "secrets").mkdir(parents=True)
        (fresh / "secrets" / "teeny.env").write_text("MIND=1\n")
        before = sorted(p.name for p in Path(self.tmp.name).iterdir())
        os.environ["TEENY_ROOT"] = str(fresh)
        hand._ENV_CACHE = None
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = hand.run("x", cli.parser(), ["reply-cap"])
        finally:
            os.environ["TEENY_ROOT"] = self.tmp.name
            hand._ENV_CACHE = None
        self.assertEqual(code, 1)
        line = json.loads(buf.getvalue().strip().splitlines()[-1])
        self.assertFalse(line["ok"])
        self.assertIn("error", line)
        self.assertNotIn("replies_today", line)
        self.assertNotIn("cold_open", line)
        self.assertFalse((fresh / "state" / "hands.db").exists())
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()),
                         before)

    def test_day_rollover_resets_the_count(self):
        day_start = NOW - (NOW % 86400.0)
        os.environ["TEENY_NOW"] = str(day_start + 86399)
        for i in range(14):
            self.own_reply(900 + i, at=day_start + 86300)
        status = publish.reply_cap_status()
        self.assertEqual(status["day"], self.day_of(day_start + 86399))
        self.assertEqual(status["replies_today"], 14)
        os.environ["TEENY_NOW"] = str(day_start + 86400)
        status = publish.reply_cap_status()
        self.assertEqual(status["day"], self.day_of(day_start + 86400))
        self.assertEqual(status["replies_today"], 0)
        self.assertTrue(status["cold_open"])


if __name__ == "__main__":
    unittest.main()
