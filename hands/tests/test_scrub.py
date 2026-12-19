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

    def test_isni_is_taken_out(self):
        self.assertEqual(scrub('creator 0000 0001 2345 6789 ok'), 'creator [redacted] ok')
        self.assertEqual(scrub('creator 0000 0001 2345 678X ok'), 'creator [redacted] ok')
        self.assertEqual(scrub('creator 0000000123456789 ok'), 'creator 0000000123456789 ok')
        self.assertEqual(scrub('creator 0000 0001 2345 ok'), 'creator 0000 0001 2345 ok')
        self.assertEqual(scrub('creator 0000 0001 2345 6789 0000 ok'), 'creator 0000 0001 2345 6789 0000 ok')
        self.assertEqual(scrub('creator 000 0001 2345 6789 ok'), 'creator 000 0001 2345 6789 ok')
        self.assertEqual(scrub('creator 00000 0001 2345 6789 ok'), 'creator 00000 0001 2345 6789 ok')
        self.assertEqual(scrub('creator 0000 0001 2345 678x ok'), 'creator 0000 0001 2345 678x ok')
        self.assertEqual(scrub('creator 0000 0001 2345 678A ok'), 'creator 0000 0001 2345 678A ok')
        self.assertEqual(scrub('creator 0000-0001-2345-6789 ok'), 'creator 0000-0001-2345-6789 ok')
        self.assertEqual(scrub('creator A0000 0001 2345 6789 ok'), 'creator A0000 0001 2345 6789 ok')
        self.assertEqual(scrub('creator 0000 0001 2345 6789A ok'), 'creator 0000 0001 2345 6789A ok')


if __name__ == "__main__":
    unittest.main()
