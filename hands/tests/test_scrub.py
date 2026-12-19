"""scrub: one line safe to keep and publish, addresses included."""

from __future__ import annotations

import unittest

from teeny_hands.scrub import scrub


class ScrubTest(unittest.TestCase):
    def test_an_email_address_is_taken_out(self):
        self.assertEqual(scrub("mail me at jane.doe@example.com please"),
                         "mail me at [address] please")

    def test_a_bare_domain_url_is_taken_out_whole(self):
        # No scheme and no www: the path and its token still go.
        self.assertEqual(scrub("see example.com/reset?token=abc123 please"),
                         "see [url] please")
        self.assertEqual(scrub("open api.example.co.uk:8080/admin please"),
                         "open [url] please")
        # Any TLD counts, not only a listed few, and a trailing dot
        # or a bare IP host does not save the token either.
        for bare in ("example.gov/reset?token=abc123",
                     "example.edu/reset?token=abc123",
                     "example.fr/reset?token=abc123",
                     "example.museum/reset?token=abc123",
                     "example.com./reset?token=abc123",
                     "192.0.2.1:8080/reset?token=abc123",
                     "localhost:8080/reset?token=abc123"):
            self.assertEqual(scrub(f"see {bare} please"), "see [url] please")
        # An address prefix goes with the URL, mailbox name and all;
        # left behind, it is no longer an address the email pass takes.
        for bare in ("jane.doe@example.com/reset?token=abc123",
                     "jane.doe@example.com?token=abc123",
                     "jane.doe@example.com:8080/admin"):
            self.assertEqual(scrub(f"see {bare} please"), "see [url] please")
        # A file name or a version is not a bare domain.
        self.assertEqual(scrub("a file named notes.md/today stays"),
                         "a file named notes.md/today stays")
        self.assertEqual(scrub("a file named data.json/today stays"),
                         "a file named data.json/today stays")
        self.assertEqual(scrub("version 2.0/com stays"),
                         "version 2.0/com stays")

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


if __name__ == "__main__":
    unittest.main()
