"""My reviewed list (websites.py): a host on it, or a plain host under one
of its hosts, is allowed; a malformed name that merely ends with a listed
host is not a subdomain of it."""

from __future__ import annotations

import unittest

from teeny_hands import websites


class WebsitesAllowedHostTest(unittest.TestCase):
    def test_a_malformed_name_that_ends_with_a_listed_host_is_not_under_it(self):
        for url in ("https://.github.com/", "https://a..github.com/",
                    "https://-bad.github.com/", "https://bad-.github.com/",
                    "https://a_b.github.com/"):
            with self.subTest(url=url):
                self.assertFalse(websites.allowed(url, ["github.com"]))

    def test_a_listed_host_and_a_plain_subdomain_are_still_allowed(self):
        self.assertTrue(websites.allowed("https://github.com/", ["github.com"]))
        self.assertTrue(websites.allowed("https://api.github.com/", ["github.com"]))
        self.assertTrue(websites.allowed("https://github.com./", ["github.com"]))
        self.assertFalse(websites.allowed("https://notgithub.com/", ["github.com"]))


if __name__ == "__main__":
    unittest.main()
