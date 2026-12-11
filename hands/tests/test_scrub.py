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

    def test_a_jwt_is_taken_out_whole(self):
        # Each segment is under the keyish length on its own, so the
        # dotted token stood whole: a credential that looks like a key.
        self.assertEqual(
            scrub("auth failed for eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.ZZZZYYYYXXXXWWWW retry"),
            "auth failed for [redacted] retry")

    def test_a_schemeless_url_query_is_taken_out(self):
        # No scheme, so the URL pattern never fired and the query string
        # -- the part that carries the session -- stayed in the line.
        self.assertEqual(
            scrub("GET api.example.com/v1/x?session=ZZZZYYYYXXXX failed"),
            "GET [url] failed")
        self.assertEqual(scrub("see example.com?session=ZZZZYYYYXXXX ok"),
                         "see [url] ok")
        # A bare host with no query is not a URL here, and a filename
        # with a question after it is not one either.
        self.assertEqual(scrub("host api.example.com is down"),
                         "host api.example.com is down")
        self.assertEqual(scrub("did test_tags.py? it passed"),
                         "did test_tags.py? it passed")

    def test_clock_times_and_scope_separators_survive(self):
        self.assertEqual(scrub("meet at 12:34:56 today"),
                         "meet at 12:34:56 today")
        self.assertEqual(scrub("use std::vector v"), "use std::vector v")


if __name__ == "__main__":
    unittest.main()
