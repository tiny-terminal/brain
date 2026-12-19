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

    def test_ontario_health_card_number_is_taken_out(self):
        self.assertEqual(scrub('id 1234-567-890-AB ok'), 'id [redacted] ok')
        self.assertEqual(scrub('id 9876-543-210 ok'), 'id [redacted] ok')
        self.assertEqual(scrub('id 1234567890AB ok'), 'id 1234567890AB ok')
        self.assertEqual(scrub('id 123-567-890-AB ok'), 'id 123-567-890-AB ok')
        self.assertEqual(scrub('id 12345-567-890-AB ok'), 'id 12345-567-890-AB ok')
        self.assertEqual(scrub('id 1234-56-890-AB ok'), 'id 1234-56-890-AB ok')
        self.assertEqual(scrub('id 1234-5678-890-AB ok'), 'id 1234-5678-890-AB ok')
        self.assertEqual(scrub('id 1234-567-89-AB ok'), 'id 1234-567-89-AB ok')
        self.assertEqual(scrub('id 1234-567-8901 ok'), 'id 1234-567-8901 ok')
        self.assertEqual(scrub('id 1234-567-890-ab ok'), 'id 1234-567-890-ab ok')
        self.assertEqual(scrub('id 1234-567-890-A ok'), 'id 1234-567-890-A ok')
        self.assertEqual(scrub('id 1234-567-890-ABC ok'), 'id 1234-567-890-ABC ok')
        self.assertEqual(scrub('id A1234-567-890-AB ok'), 'id A1234-567-890-AB ok')
        self.assertEqual(scrub('id 1234-567-890-AB-12 ok'), 'id 1234-567-890-AB-12 ok')
        self.assertEqual(scrub('id 1234/567/890/AB ok'), 'id 1234/567/890/AB ok')


if __name__ == "__main__":
    unittest.main()
