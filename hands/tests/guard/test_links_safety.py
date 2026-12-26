"""Safety regression tests for teeny_hands.guard.links."""

from __future__ import annotations

import unittest

from . import support  # noqa: F401
from teeny_hands.guard.links import (
    DEFAULT_LINK_ALLOWLIST,
    filter_links,
    find_links,
    judge_link,
    parse_allowlist,
    parse_url,
)


def allowlist():
    return parse_allowlist(DEFAULT_LINK_ALLOWLIST)


class LinksSafetyTest(unittest.TestCase):
    def test_oversized_port_digit_strings_do_not_raise_value_error(self) -> None:
        huge_port = "9" * 5000
        url = f"https://tinyhumans.ai:{huge_port}/path"
        self.assertIsNone(parse_url(url))
        links = find_links(f"check {url} now")
        self.assertEqual(len(links), 1)
        self.assertIsNone(links[0].url)
        self.assertEqual(judge_link(links[0], allowlist()), "not a parseable URL")
        filtered = filter_links(f"check {url} now", allowlist())
        self.assertEqual(filtered.text, "check now")

        # Zero-padded default port >4300 chars still resolves cleanly to default port None.
        padded_default = "https://tinyhumans.ai:" + ("0" * 5000) + "443/about"
        parsed = parse_url(padded_default)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertIsNone(parsed.port)
        self.assertEqual(parsed.host, "tinyhumans.ai")

    def test_filter_links_splices_exact_spans_without_corrupting_kept_links_siblings_or_code(self) -> None:
        # Short disallowed link before longer disallowed link on same host leaves no dangling "/phish".
        res_siblings = filter_links("avoid evil.com and evil.com/phish today", allowlist())
        self.assertEqual(res_siblings.text, "avoid and today")
        self.assertEqual([r["link"] for r in res_siblings.removed], ["evil.com", "evil.com/phish"])

        # Disallowed link substring inside a kept allowlisted URL query/path must not mutate kept URL.
        kept_url = "https://github.com/tiny-terminal/brain/issues?q=evil.com"
        res_kept = filter_links(f"blocked evil.com — tracked at {kept_url}", allowlist())
        self.assertEqual(res_kept.kept, [kept_url])
        self.assertEqual(res_kept.text, f"blocked — tracked at {kept_url}")

        # On GitHub markdown (code_is_code=True), removing prose link must not strip code-span text.
        res_code = filter_links("drop evil.sh outside but keep `evil.sh` in code", allowlist(), code_is_code=True)
        self.assertEqual(res_code.text, "drop outside but keep `evil.sh` in code")
        self.assertEqual([r["link"] for r in res_code.removed], ["evil.sh"])

    def test_judge_link_rejects_empty_or_hyphen_edge_dns_labels(self) -> None:
        for bad_url in (
            "https://.tinyhumans.ai/",
            "https://sub..tinyhumans.ai/",
            "https://tinyhumans.ai./",
            "https://-bad.tinyhumans.ai/",
            "https://bad-.tinyhumans.ai/",
        ):
            with self.subTest(bad_url=bad_url):
                links = find_links(bad_url)
                self.assertEqual(len(links), 1)
                self.assertEqual(judge_link(links[0], allowlist()), "invalid host")
