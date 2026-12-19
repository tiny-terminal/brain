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

    def test_isrctn_is_taken_out(self):
        self.assertEqual(scrub('trial ISRCTN12345678 ok'), 'trial [redacted] ok')
        self.assertEqual(scrub('trial ISRCTN87654321 ok'), 'trial [redacted] ok')
        self.assertEqual(scrub('trial ISRCTN1234567 ok'), 'trial ISRCTN1234567 ok')
        self.assertEqual(scrub('trial ISRCTN123456789 ok'), 'trial ISRCTN123456789 ok')
        self.assertEqual(scrub('trial isrctn12345678 ok'), 'trial isrctn12345678 ok')
        self.assertEqual(scrub('trial ISRCTN-12345678 ok'), 'trial ISRCTN-12345678 ok')
        self.assertEqual(scrub('trial ISRCTN 12345678 ok'), 'trial ISRCTN 12345678 ok')
        self.assertEqual(scrub('trial AISRCTN12345678 ok'), 'trial AISRCTN12345678 ok')
        self.assertEqual(scrub('trial ISRCTN12345678A ok'), 'trial ISRCTN12345678A ok')
        self.assertEqual(scrub('trial ISRCTN1234567A ok'), 'trial ISRCTN1234567A ok')
        self.assertEqual(scrub('trial ISRCT12345678 ok'), 'trial ISRCT12345678 ok')
        self.assertEqual(scrub('trial ISRCTN12345678-1 ok'), 'trial ISRCTN12345678-1 ok')


if __name__ == "__main__":
    unittest.main()
