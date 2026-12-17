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

    def test_a_bare_host_with_a_path_or_query_is_taken_out(self):
        # A scrubbed line must not keep a link just because it has no
        # scheme: the host and its path/query go, sentence punctuation
        # and closing brackets stay, and a dotted filename is no link.
        self.assertEqual(scrub("see example.com/secret ok"), "see [url] ok")
        self.assertEqual(scrub("see example.com?x=1 ok"), "see [url] ok")
        self.assertEqual(scrub("see [www.example.com/secret] ok"),
                         "see [[url]] ok")
        # A host may carry its root dot ("example.com./secret"): that dot
        # is the host's, not the sentence's, so the path still goes; a
        # dot after the path, or after a bare www host, stays.
        for bare in ("www.example.com./secret", "example.com./secret",
                     "//example.com./x", "example.com.?x=1",
                     "example.com.#frag", "example.com.:8080/secret"):
            self.assertEqual(scrub(f"see {bare} ok"), "see [url] ok")
        self.assertEqual(scrub("see www.example.com/secret."),
                         "see [url].")
        self.assertEqual(scrub("see www.example.com."), "see [url].")
        self.assertEqual(scrub("read file.txt and node.js first"),
                         "read file.txt and node.js first")
        self.assertEqual(scrub("version 1.2.3"), "version 1.2.3")

    def test_a_bare_ip_host_with_a_path_goes_whole(self):
        # The dotted-quad pattern took the host alone and left its path
        # standing ("[host]/secret"): host, port and path go together.
        for bare in ("192.0.2.1/secret", "192.0.2.1:8080/secret",
                     "192.0.2.1?x=1", "192.0.2.1#frag"):
            self.assertEqual(scrub(f"see {bare} ok"), "see [url] ok")
        # A bare IP host with no path is still just a host.
        self.assertEqual(scrub("plain 192.0.2.1:8080 stays one host"),
                         "plain [host] stays one host")

    def test_a_bare_host_with_any_suffix_and_a_path_is_taken_out(self):
        # No fixed suffix list: a dotted host whose last label is an
        # alphabetic suffix of two or more letters, carrying a path,
        # query or fragment, is a link whatever the suffix.
        for bare in ("example.ai/secret", "example.gov/secret",
                     "example.edu/secret", "example.id/secret",
                     "example.sg/secret", "example.museum/path",
                     "example.ai./secret", "example.ai?x=1",
                     "example.gov#frag"):
            self.assertEqual(scrub(f"see {bare} ok"), "see [url] ok")
        self.assertEqual(scrub("see example.ai/secret."), "see [url].")
        # Prose is no link: a bare host with nothing after it, a dotted
        # filename, a version, an abbreviation and a sentence all stay.
        for prose in ("see example.com ok", "see example.ai ok",
                      "read file.txt and node.js first",
                      "read main.py/src first",
                      "version 1.2.3", "version 1.2.3/4",
                      "e.g. this/that", "a.b/c",
                      "It ended. Then we left."):
            self.assertEqual(scrub(prose), prose)

    def test_a_bare_host_with_a_port_or_userinfo_is_taken_out(self):
        # A port makes a bare host a link even with no path, and
        # userinfo goes with the host and path, password and all.
        for bare in ("example.com:8080", "example.ai:8080",
                     "example.com.:8080", "user:pass@example.com/path",
                     "user:pass@example.com:8080",
                     "user@example.com/path"):
            self.assertEqual(scrub(f"see {bare} ok"), "see [url] ok")
        self.assertEqual(scrub("see (example.com:8080) ok"),
                         "see ([url]) ok")
        # A plain address is still an address, not a link.
        self.assertEqual(scrub("mail me at jane.doe@example.com please"),
                         "mail me at [address] please")

    def test_an_email_in_a_bare_links_query_goes_with_the_link(self):
        # The address pattern ran first and left "[url]]": the whole
        # link, query included, is one [url].
        self.assertEqual(scrub("see example.com/?email=a@b.com ok"),
                         "see [url] ok")

    def test_clock_times_and_scope_separators_survive(self):
        self.assertEqual(scrub("meet at 12:34:56 today"),
                         "meet at 12:34:56 today")
        self.assertEqual(scrub("use std::vector v"), "use std::vector v")


if __name__ == "__main__":
    unittest.main()
