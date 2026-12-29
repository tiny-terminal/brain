"""Regression tests for inline HTML comments in home/tools/check-offer/run.py."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "check-offer" / "run.py"

VALID_PAGE = """Taking requests, not payment

## What it is
ok
## What's included
ok
## What's not included
ok
## Price
ok
## Delivery
ok
## Sample report
ok
## How to order
[order](https://example.com)
"""


def load_tool():
    spec = importlib.util.spec_from_file_location("check_offer_inline", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CheckOfferInlineCommentsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.co = load_tool()
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_inline_comment_after_text_hides_commented_out_order_and_readme_link(self) -> None:
        page = self.dir / "offer.md"
        readme = self.dir / "README.md"
        page.write_text(
            VALID_PAGE.replace("[order](https://example.com)", "Order link: <!-- [order](https://example.com) -->"),
            encoding="utf-8",
        )
        readme.write_text("Docs: <!-- see docs/offer.md -->\n", encoding="utf-8")
        ok, missing = self.co.check_offer(page, readme)
        self.assertFalse(ok)
        self.assertEqual(
            missing,
            [
                "offer page is missing '[order]'",
                "README does not link to docs/offer.md",
            ],
        )

    def test_same_paragraph_multiline_inline_comment_hides_link(self) -> None:
        page = self.dir / "offer.md"
        readme = self.dir / "README.md"
        page.write_text(
            VALID_PAGE.replace(
                "[order](https://example.com)",
                "Draft note: <!--\nhidden draft link\n[order](https://example.com)\n-->",
            ),
            encoding="utf-8",
        )
        readme.write_text("[offer](docs/offer.md)\n", encoding="utf-8")
        ok, missing = self.co.check_offer(page, readme)
        self.assertFalse(ok)
        self.assertEqual(missing, ["offer page is missing '[order]'"])

    def test_atx_heading_interrupts_open_inline_comment_paragraph(self) -> None:
        page = self.dir / "offer.md"
        readme = self.dir / "README.md"
        page.write_text(
            VALID_PAGE.replace("## Price\nok", "Draft note: <!--\n## Price\n[order]\n-->").replace(
                "[order](https://example.com)", "soon"
            ),
            encoding="utf-8",
        )
        readme.write_text("[offer](docs/offer.md)\n", encoding="utf-8")
        self.assertEqual(self.co.check_offer(page, readme), (True, []))

    def test_indented_paragraph_continuation_strips_comment_while_indented_code_stays_literal(self) -> None:
        page = self.dir / "offer.md"
        readme = self.dir / "README.md"
        page.write_text(
            VALID_PAGE.replace(
                "[order](https://example.com)",
                "Order link:\n    <!-- [order](https://example.com) -->",
            ),
            encoding="utf-8",
        )
        readme.write_text("Order docs:\n    <!-- see docs/offer.md -->\n", encoding="utf-8")
        ok, missing = self.co.check_offer(page, readme)
        self.assertFalse(ok)
        self.assertEqual(
            missing,
            [
                "offer page is missing '[order]'",
                "README does not link to docs/offer.md",
            ],
        )

        # After a blank line, 4 spaces starts an indented code block rather than a paragraph continuation.
        page.write_text(VALID_PAGE, encoding="utf-8")
        readme.write_text("Intro\n\n    <!-- docs/offer.md -->\n", encoding="utf-8")
        self.assertEqual(self.co.check_offer(page, readme), (True, []))

    def test_comment_removal_inside_paragraph_does_not_fabricate_heading(self) -> None:
        page = self.dir / "offer.md"
        readme = self.dir / "README.md"
        page.write_text(
            VALID_PAGE.replace("## Price", "Draft <!-- hidden\n--> ## Price"),
            encoding="utf-8",
        )
        readme.write_text("[offer](docs/offer.md)\n", encoding="utf-8")
        ok, missing = self.co.check_offer(page, readme)
        self.assertFalse(ok)
        self.assertEqual(missing, ["offer page is missing '## Price'"])

    def test_heading_with_trailing_inline_comment_and_code_span_comment_still_pass(self) -> None:
        page = self.dir / "offer.md"
        readme = self.dir / "README.md"
        annotated = VALID_PAGE.replace("[order](https://example.com)", "soon").replace(
            "## Price", "## Price <!-- verified 2026-12 -->"
        )
        annotated += (
            "\nInline syntax example: `<!-- not a comment` and [order](https://example.com) <!-- live -->\n"
        )
        page.write_text(annotated, encoding="utf-8")
        readme.write_text(
            "Example: `<!--\nend` [offer](docs/offer.md) <!-- real comment -->\n",
            encoding="utf-8",
        )
        self.assertEqual(self.co.check_offer(page, readme), (True, []))

    def test_backslash_escaped_comment_opener_remains_literal(self) -> None:
        page = self.dir / "offer.md"
        readme = self.dir / "README.md"
        page.write_text(VALID_PAGE, encoding="utf-8")
        readme.write_text(r"Docs: \<!-- [offer](docs/offer.md) -->" + "\n", encoding="utf-8")
        self.assertEqual(self.co.check_offer(page, readme), (True, []))

        readme.write_text(r"Docs: \\<!-- [offer](docs/offer.md) -->" + "\n", encoding="utf-8")
        ok, missing = self.co.check_offer(page, readme)
        self.assertFalse(ok)
        self.assertEqual(missing, ["README does not link to docs/offer.md"])

    def test_raw_html_tag_attributes_and_link_titles_do_not_open_comments(self) -> None:
        page = self.dir / "offer.md"
        readme = self.dir / "README.md"
        page.write_text(
            VALID_PAGE.replace("[order](https://example.com)", "<b>Order: <!-- [order](https://example.com) --></b>"),
            encoding="utf-8",
        )
        readme.write_text(
            'Docs: <span title="<!--">example</span> [offer](docs/offer.md) <!-- real comment -->\n',
            encoding="utf-8",
        )
        ok, missing = self.co.check_offer(page, readme)
        self.assertFalse(ok)
        self.assertEqual(missing, ["offer page is missing '[order]'"])

        page.write_text(VALID_PAGE, encoding="utf-8")
        readme.write_text('[x](a "<!--") [offer](docs/offer.md) <!-- live -->\n', encoding="utf-8")
        self.assertEqual(self.co.check_offer(page, readme), (True, []))

    def test_sibling_ordered_list_item_flushes_open_list_paragraph(self) -> None:
        page = self.dir / "offer.md"
        readme = self.dir / "README.md"
        page.write_text(VALID_PAGE, encoding="utf-8")
        readme.write_text("1. Draft <!--\n2. [offer](docs/offer.md) -->\n", encoding="utf-8")
        self.assertEqual(self.co.check_offer(page, readme), (True, []))


if __name__ == "__main__":
    unittest.main()
