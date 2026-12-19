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

    def test_the_niue_postal_code_is_taken_out(self):
        self.assertEqual(scrub("addr NU-9974 ok"), "addr [address] ok")
        self.assertEqual(scrub("addr nu-9974 ok"), "addr nu-9974 ok")
        self.assertEqual(scrub("addr 9974 ok"), "addr 9974 ok")
        self.assertEqual(scrub("addr NU-9975 ok"), "addr NU-9975 ok")
        self.assertEqual(scrub("addr NU-997 ok"), "addr NU-997 ok")
        self.assertEqual(scrub("addr NU-99740 ok"), "addr NU-99740 ok")
        self.assertEqual(scrub("addr NU9974 ok"), "addr NU9974 ok")
        self.assertEqual(scrub("addr XNU-9974 ok"), "addr XNU-9974 ok")
        self.assertEqual(scrub("addr NU-9974X ok"), "addr NU-9974X ok")


if __name__ == "__main__":
    unittest.main()
