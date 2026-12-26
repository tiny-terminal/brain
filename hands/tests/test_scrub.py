"""scrub: one line safe to keep and publish, addresses included."""

from __future__ import annotations

import unittest

from teeny_hands.scrub import scrub


class ScrubTest(unittest.TestCase):
    def test_an_email_address_is_taken_out(self):
        self.assertEqual(scrub("mail me at jane.doe@example.com please"),
                         "mail me at [address] please")

    def test_an_ipv6_address_is_taken_out(self):
        self.assertEqual(scrub("my server is 2001:db8:85a3::8a2e:370:7334 ok"),
                         "my server is [host] ok")
        self.assertEqual(scrub("loopback ::1 here"), "loopback [host] here")

    def test_an_ipv6_address_ending_in_a_dotted_quad_goes_whole(self):
        # Left to the plain IPv6 pattern, "::ffff:192" went and ".0.2.1"
        # stayed: part of the address leaked.
        self.assertEqual(scrub("host ::ffff:192.0.2.1 here"), "host [host] here")
        self.assertEqual(scrub("host 2001:db8::192.0.2.1 here"), "host [host] here")
        self.assertEqual(scrub("host 2001:db8:0:0:0:0:192.0.2.1 down"), "host [host] down")
        self.assertEqual(scrub("[::ffff:10.0.0.1]:80"), "[[host]]:80")
        self.assertEqual(scrub("plain 192.0.2.1:8080 stays one host"), "plain [host] stays one host")

    def test_clock_times_and_scope_separators_survive(self):
        self.assertEqual(scrub("meet at 12:34:56 today"),
                         "meet at 12:34:56 today")
        self.assertEqual(scrub("use std::vector v"), "use std::vector v")

    def test_non_positive_and_boolean_max_chars_never_slice_from_end(self):
        self.assertEqual(scrub("hello world", max_chars=0), "...")
        self.assertEqual(scrub("hello world", max_chars=-5), "...")
        self.assertEqual(scrub("   ", max_chars=0), "")
        for bad in (True, False, 1.5, "10"):
            with self.assertRaises(TypeError):
                scrub("hello", max_chars=bad)  # type: ignore[arg-type]

    def test_strips_ansi_escapes_control_chars_and_lone_surrogates_before_redaction(self):
        raw = "\x1b[31mhttps://secret.example.com/path?key=1\x1b[0m \x00sk-abcdef123456\ud800"
        got = scrub(raw)
        got.encode("utf-8")
        self.assertNotIn("\x1b", got)
        self.assertNotIn("\x00", got)
        self.assertNotIn("secret.example.com", got)
        self.assertNotIn("sk-abcdef123456", got)
        self.assertIn("[url]", got)
        self.assertIn("[redacted]", got)

    def test_embedded_ansi_and_nul_controls_inside_urls_never_leak_query_values(self):
        for raw in (
            "fetch https://example.test/?token=\x1b[31mshortsecret\x1b[0m failed",
            "fetch https://example.test/?token=abc\x00shortsecret failed",
            "\x1b[31mhttps://secret.example.com/path?key=\x1b[0m\x00shortsecret",
        ):
            with self.subTest(raw=repr(raw)):
                got = scrub(raw)
                self.assertNotIn("shortsecret", got)
                self.assertNotIn("example.test", got)
                self.assertNotIn("\x1b", got)
                self.assertNotIn("\x00", got)
                self.assertIn("[url]", got)

    def test_csi_sequences_preserve_redaction_boundaries_and_redact_split_keys(self):
        for raw, forbidden, expected_marker in (
            ("1\x1b[Khttps://example.test/?token=shortsecret", "shortsecret", "[url]"),
            ("1\x1b[@sk-abcdef123456", "sk-abcdef123456", "[redacted]"),
            ("sk-abc\x1b[mdef123456", "def123456", "[redacted]"),
            ("1\x1b[@sk-abc\x1b[mdef123456", "def123456", "[redacted]"),
            ("1\x1b[Khttps://example.test/?token=\x1b[31mshortsecret\x1b[0m", "shortsecret", "[url]"),
        ):
            with self.subTest(raw=repr(raw)):
                got = scrub(raw)
                self.assertNotIn(forbidden, got)
                self.assertNotIn("\x1b", got)
                self.assertIn(expected_marker, got)

    def test_long_generic_keys_and_csi_split_emails_redact_whole(self):
        for raw in (
            "A" * 33,
            "A" * 40,
            "A" * 48,
            "A" * 63,
            "A" * 32 + "\x1b[31mshortsecret",
            "A" * 20 + "\x1b[31m" + "B" * 25,
        ):
            with self.subTest(raw=repr(raw)):
                self.assertEqual(scrub(raw), "[redacted]")

        self.assertEqual(scrub("contact ab\x1b[mcd@example.com now"), "contact [address] now")
        self.assertEqual(scrub("jane\x1b[1m.doe@example.com"), "[address]")
        self.assertEqual(scrub("1\x1b[Kjane@example.com"), "[address]")

    def test_c1_nel_control_inside_url_does_not_leak_query_tail(self):
        got = scrub("fetch https://example.test/?token=abc\x85shortsecret failed")
        self.assertEqual(got, "fetch [url] failed")
        # Standard line breaks still separate URLs from following lines.
        self.assertEqual(scrub("https://example.test/?token=abc\nerror"), "[url] error")


if __name__ == "__main__":
    unittest.main()
