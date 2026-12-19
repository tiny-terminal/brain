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

    def test_ismn_is_taken_out(self):
        self.assertEqual(scrub('score 979-0-1234-5678-9 ok'), 'score [redacted] ok')
        self.assertEqual(scrub('score 979-0-9876-5432-1 ok'), 'score [redacted] ok')
        self.assertEqual(scrub('score 978-0-1234-5678-9 ok'), 'score 978-0-1234-5678-9 ok')
        self.assertEqual(scrub('score 979-1-1234-5678-9 ok'), 'score 979-1-1234-5678-9 ok')
        self.assertEqual(scrub('score 9790123456789 ok'), 'score 9790123456789 ok')
        self.assertEqual(scrub('score 979-0-123-45678-9 ok'), 'score 979-0-123-45678-9 ok')
        self.assertEqual(scrub('score 979-0-12345-678-9 ok'), 'score 979-0-12345-678-9 ok')
        self.assertEqual(scrub('score 979-0-1234-5678-99 ok'), 'score 979-0-1234-5678-99 ok')
        self.assertEqual(scrub('score A979-0-1234-5678-9 ok'), 'score A979-0-1234-5678-9 ok')
        self.assertEqual(scrub('score 979-0-1234-5678-9A ok'), 'score 979-0-1234-5678-9A ok')
        self.assertEqual(scrub('score 979/0/1234/5678/9 ok'), 'score 979/0/1234/5678/9 ok')
        self.assertEqual(scrub('score 979-0-1234-5678 ok'), 'score 979-0-1234-5678 ok')


if __name__ == "__main__":
    unittest.main()
