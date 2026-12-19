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

    def test_iranian_national_code_is_taken_out(self):
        self.assertEqual(scrub('id 123-456789-0 ok'), 'id [redacted] ok')
        self.assertEqual(scrub('id 987-654321-0 ok'), 'id [redacted] ok')
        self.assertEqual(scrub('id 1234567890 ok'), 'id 1234567890 ok')
        self.assertEqual(scrub('id 123 456789 0 ok'), 'id 123 456789 0 ok')
        self.assertEqual(scrub('id 12-345678-9 ok'), 'id 12-345678-9 ok')
        self.assertEqual(scrub('id 1234-45678-9 ok'), 'id 1234-45678-9 ok')
        self.assertEqual(scrub('id 123-45678-9 ok'), 'id 123-45678-9 ok')
        self.assertEqual(scrub('id 123-4567890-1 ok'), 'id 123-4567890-1 ok')
        self.assertEqual(scrub('id 123-456789-01 ok'), 'id 123-456789-01 ok')
        self.assertEqual(scrub('id A123-456789-0 ok'), 'id A123-456789-0 ok')
        self.assertEqual(scrub('id 123-456789-0A ok'), 'id 123-456789-0A ok')
        self.assertEqual(scrub('id 123/456789/0 ok'), 'id 123/456789/0 ok')
        self.assertEqual(scrub('id 1-123-456789-0 ok'), 'id 1-123-456789-0 ok')


if __name__ == "__main__":
    unittest.main()
