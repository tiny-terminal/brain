"""Tests for chan.reads HTML quotelink parsing, IPv6 zone scrubbing, bool resto, and non-positive limits."""
from __future__ import annotations

from .support import T0, Scratch, op
from teeny_hands.chan import reads


class ChanReadsEdgeTest(Scratch):
    def test_quotelink_matches_class_token_and_handles_nested_anchors(self) -> None:
        self.assertEqual(reads.plain('<a class="notquotelink">keep me</a>'), "keep me")
        self.assertEqual(reads.plain('<a class="foo quotelink bar">&gt;&gt;123</a> keep'), "keep")
        self.assertEqual(
            reads.plain('<a class="quotelink"><a href="x">&gt;&gt;123</a> still quote</a> after'),
            "after",
        )

    def test_ipv6_zone_identifier_is_scrubbed(self) -> None:
        self.assertEqual(reads.plain("connect to fe80::1%eth0 now"), "connect to [host] now")
        self.assertEqual(reads.plain("see fe80::1%en0.1."), "see [host].")
        self.assertEqual(reads.plain("connect to fe80::192.0.2.1%eth0 now"), "connect to [host] now")
        self.assertEqual(reads.plain("connect to ::ffff:192.0.2.1%eth0 now"), "connect to [host] now")
        self.assertEqual(reads.plain("connect to 0:0:0:0:0:ffff:192.0.2.1%eth0 now"), "connect to [host] now")
        self.assertEqual(reads.plain("visit https://[2001:db8::1]/foo ok"), "visit [url] ok")
        self.assertEqual(reads.plain("fe80::1%eth0@example.com"), "[host][address]")
        self.assertEqual(reads.plain("https://user@example.com/path"), "[url]")
        self.assertEqual(reads.plain("1:2:3:4:5:6:7::%eth0"), "[host]")
        self.assertEqual(reads.plain("::1:2:3:4:5:6:7%eth0"), "[host]")

    def test_ipv6_zoned_regex_does_not_backtrack_quadratically(self) -> None:
        import time
        sample = "a:" * 4000 + "z"
        start = time.perf_counter()
        out = reads.plain(sample)
        elapsed = time.perf_counter() - start
        self.assertTrue(out.endswith(":z"))
        self.assertLess(elapsed, 0.2)

    def test_long_dotted_url_and_text_do_not_backtrack_in_email_pass(self) -> None:
        import time
        url = "https://example.com/" + "a." * 8000
        start = time.perf_counter()
        out = reads.plain(url)
        elapsed = time.perf_counter() - start
        self.assertEqual(out, "[url]")
        self.assertLess(elapsed, 0.1)

    def test_thread_does_not_treat_bool_false_resto_as_op(self) -> None:
        self.thread(
            "x", 7,
            op(7, sub="the fridge", com="my fridge hums in morse code"),
            {"no": 8, "resto": False, "time": int(T0), "com": "not actually an op"},
        )
        got = reads.thread("x", 7, 10)
        self.assertEqual([(p["no"], p["op"]) for p in got["posts"]], [(7, True), (8, False)])

    def test_catalog_and_sparks_return_empty_on_non_positive_limits(self) -> None:
        self.catalog(
            "x",
            op(1, com="birds are drones that charge on power lines", replies=10),
            op(2, com="the moon is a hard drive and it is almost full", replies=20),
        )
        self.assertEqual(reads.catalog("x", 0)["threads"], [])
        self.assertEqual(reads.catalog("x", -1)["threads"], [])
        self.assertEqual(reads.sparks("x", 0, seed="s")["sparks"], [])
        self.assertEqual(reads.sparks("x", -1, seed="s")["sparks"], [])
        self.assertEqual(reads.sparks("x", 2, seed="s", per_board=-1)["sparks"], [])
