"""Safety regression tests for teeny_hands.world.collect (Run #759)."""

from __future__ import annotations

import json

from wallet.support import DAY, T0, Scratch
from teeny_hands import hand
from teeny_hands.mail import actions as mail
from teeny_hands.stats import collect as stats
from teeny_hands.world import collect


class WorldCollectSafety759Test(Scratch):
    def test_first_contact_mail_does_not_treat_underscore_or_substring_as_wildcard_match(self):
        conn = mail.db()
        conn.execute("INSERT INTO mail_sent (at, kind, to_addr) VALUES (?, 'send', 'aliceXbob@example.org')", (T0 - 5 * DAY,))
        conn.execute("INSERT INTO mail_sent (at, kind, to_addr) VALUES (?, 'send', 'notbob@example.org')", (T0 - 5 * DAY,))
        conn.execute("INSERT INTO mail_sent (at, kind, to_addr) VALUES (?, 'send', 'Real <bob@example.org>')", (T0 - 5 * DAY,))
        conn.close()

        wconn = collect.db()
        self.addCleanup(wconn.close)
        # '_' in LIKE used to match 'aliceXbob@example.org'
        self.assertEqual(collect.first_contact(wconn, "mail", "alice_bob@example.org", T0 - DAY), "theirs")
        # substring 'bob@example.org' in 'notbob@example.org' must not match, while exact address does
        self.assertEqual(collect.first_contact(wconn, "mail", "ob@example.org", T0 - DAY), "theirs")
        self.assertEqual(collect.first_contact(wconn, "mail", "bob@example.org", T0 - DAY), "teenys")

    def test_report_and_history_survive_malformed_or_non_dict_detail_and_validate_days(self):
        for bad in (True, False, 0, -3, 50_000):
            with self.subTest(bad=bad):
                with self.assertRaises(hand.HandError):
                    collect.report(bad)  # type: ignore[arg-type]
                with self.assertRaises(hand.HandError):
                    collect.history(bad)  # type: ignore[arg-type]

        conn = collect.db()
        conn.execute("INSERT INTO world_scores VALUES ('2026-09-13', 'attention', 100, '{bad', 0)")
        conn.execute("INSERT INTO world_scores VALUES ('2026-09-14', 'attention', 110, '[]', 0)")
        conn.execute("INSERT INTO world_scores VALUES ('2026-09-14', 'world', 3, 'null', 0)")
        conn.close()

        rep = collect.report(7)
        hist = collect.history(7)
        json.dumps(rep, allow_nan=False)
        json.dumps(hist, allow_nan=False)
        by = {c["component"]: c for c in rep["components"]}
        self.assertEqual(by["attention"]["value"], 110)
        self.assertEqual(hist["rows"][-1]["values"]["world"], 3)

    def test_stats_latest_skips_non_finite_or_damaged_values(self):
        conn = stats.db()
        conn.execute("INSERT INTO stats VALUES ('2026-09-14', 'x', 'followers', ?, 0)", (float("inf"),))
        conn.execute("INSERT INTO stats VALUES ('2026-09-14', 'moltbook', 'karma', 'corrupt', 0)")
        conn.execute("INSERT INTO stats VALUES ('2026-09-14', 'github', 'followers', 12, 0)")
        conn.close()
        wconn = collect.db()
        self.addCleanup(wconn.close)
        got = collect._stats_latest(wconn, "2026-09-14", collect.ATTENTION_STATS)
        self.assertEqual(got, {"github.followers": 12.0})
