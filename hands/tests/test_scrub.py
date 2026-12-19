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

    def test_indian_gstin_is_taken_out(self):
        self.assertEqual(scrub('id 27ABCDE1234F1Z5 ok'), 'id [redacted] ok')
        self.assertEqual(scrub('id 06PQRST6789K2Z3 ok'), 'id [redacted] ok')
        self.assertEqual(scrub('id 27abcde1234f1z5 ok'), 'id 27abcde1234f1z5 ok')
        self.assertEqual(scrub('id 7ABCDE1234F1Z5 ok'), 'id 7ABCDE1234F1Z5 ok')
        self.assertEqual(scrub('id 271ABCDE1234F1Z5 ok'), 'id 271ABCDE1234F1Z5 ok')
        self.assertEqual(scrub('id 27ABCD1234F1Z5 ok'), 'id 27ABCD1234F1Z5 ok')
        self.assertEqual(scrub('id 27ABCDEF1234F1Z5 ok'), 'id 27ABCDEF1234F1Z5 ok')
        self.assertEqual(scrub('id 27ABCDE123F1Z5 ok'), 'id 27ABCDE123F1Z5 ok')
        self.assertEqual(scrub('id 27ABCDE12345F1Z5 ok'), 'id 27ABCDE12345F1Z5 ok')
        self.assertEqual(scrub('id 27ABCDE1234F1A5 ok'), 'id 27ABCDE1234F1A5 ok')
        self.assertEqual(scrub('id A27ABCDE1234F1Z5 ok'), 'id A27ABCDE1234F1Z5 ok')
        self.assertEqual(scrub('id 27ABCDE1234F1Z5A ok'), 'id 27ABCDE1234F1Z5A ok')
        self.assertEqual(scrub('id 27-ABCDE1234F1Z5 ok'), 'id 27-ABCDE1234F1Z5 ok')


if __name__ == "__main__":
    unittest.main()
