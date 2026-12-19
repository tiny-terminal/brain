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

    def test_northern_mariana_postal_codes_are_taken_out(self):
        self.assertEqual(scrub("addr MP-96950 ok"), "addr [address] ok")
        self.assertEqual(scrub("addr MP-96952 ok"), "addr [address] ok")
        self.assertEqual(scrub("addr mp-96950 ok"), "addr mp-96950 ok")
        self.assertEqual(scrub("addr 96950 ok"), "addr 96950 ok")
        self.assertEqual(scrub("addr MP-96949 ok"), "addr MP-96949 ok")
        self.assertEqual(scrub("addr MP-96953 ok"), "addr MP-96953 ok")
        self.assertEqual(scrub("addr MP-9695 ok"), "addr MP-9695 ok")
        self.assertEqual(scrub("addr MP-969500 ok"), "addr MP-969500 ok")
        self.assertEqual(scrub("addr MP96950 ok"), "addr MP96950 ok")
        self.assertEqual(scrub("addr XMP-96950 ok"), "addr XMP-96950 ok")
        self.assertEqual(scrub("addr MP-96950X ok"), "addr MP-96950X ok")


if __name__ == "__main__":
    unittest.main()
