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

    def test_the_tristan_da_cunha_postcode_is_taken_out(self):
        self.assertEqual(scrub("addr TDCU 1ZZ ok"), "addr [address] ok")
        self.assertEqual(scrub("addr TDCU1ZZ ok"), "addr [address] ok")
        self.assertEqual(scrub("addr tdcu 1zz ok"), "addr tdcu 1zz ok")
        self.assertEqual(scrub("addr TDCU 1ZA ok"), "addr TDCU 1ZA ok")
        self.assertEqual(scrub("addr TDCU 2ZZ ok"), "addr TDCU 2ZZ ok")
        self.assertEqual(scrub("addr TDCU 1Z ok"), "addr TDCU 1Z ok")
        self.assertEqual(scrub("addr XTDCU 1ZZ ok"), "addr XTDCU 1ZZ ok")
        self.assertEqual(scrub("addr TDCU 1ZZX ok"), "addr TDCU 1ZZX ok")
        self.assertEqual(scrub("addr TDCU ok"), "addr TDCU ok")
        self.assertEqual(scrub("addr TDCU 11ZZ ok"), "addr TDCU 11ZZ ok")


if __name__ == "__main__":
    unittest.main()
