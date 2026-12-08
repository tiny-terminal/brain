"""Tests for home/tools/check-offer/run.py (issue #843).

The tool is loaded from source, never imported as a module: its folder
name has a dash. The pass test runs the checker against the shipped page
and README in this checkout; the fail tests run it against copies in a
temporary directory with one required piece removed.
"""
from __future__ import annotations

import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "check-offer" / "run.py"

_spec = importlib.util.spec_from_file_location("check_offer", TOOL)
check_offer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_offer)


class CheckOfferTest(unittest.TestCase):
    def test_passes_on_the_shipped_page(self):
        ok, missing = check_offer.check_offer(REPO / "docs" / "offer.md", REPO / "README.md")
        self.assertTrue(ok, missing)
        self.assertEqual(missing, [])

    def _copy_page(self, tmp, remove):
        page = (REPO / "docs" / "offer.md").read_text(encoding="utf-8")
        self.assertIn(remove, page)
        copy = Path(tmp) / "offer.md"
        copy.write_text(page.replace(remove, "REMOVED\n"), encoding="utf-8")
        readme = Path(tmp) / "README.md"
        shutil.copy(REPO / "README.md", readme)
        return copy, readme

    def test_fails_when_a_required_section_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "## Sample report")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertFalse(ok)
            self.assertTrue(any("Sample report" in m for m in missing), missing)

    def test_a_demoted_or_renamed_heading_is_not_the_required_section(self):
        # "## Price" as a substring matches "### Price" and "## Prices";
        # neither is the required level-2 Price section.
        for renamed in ("### Price", "## Prices and fees"):
            with tempfile.TemporaryDirectory() as tmp:
                page, readme = self._copy_page(tmp, "## Price")
                page.write_text(page.read_text(encoding="utf-8").replace("REMOVED", renamed),
                                encoding="utf-8")
                ok, missing = check_offer.check_offer(page, readme)
                self.assertFalse(ok, renamed)
                self.assertTrue(any("Price" in m for m in missing), missing)

    def test_a_section_inside_a_code_block_is_not_the_required_section(self):
        # "## Price" inside a fenced code block is an example, not the
        # required level-2 Price section.
        for fence in ("```", "~~~"):
            with tempfile.TemporaryDirectory() as tmp:
                page, readme = self._copy_page(tmp, "## Price")
                page.write_text(page.read_text(encoding="utf-8").replace(
                    "REMOVED", f"{fence}\n## Price\n{fence}\n"), encoding="utf-8")
                ok, missing = check_offer.check_offer(page, readme)
                self.assertFalse(ok, fence)
                self.assertTrue(any("Price" in m for m in missing), missing)

    def test_a_section_inside_an_indented_code_block_is_not_the_required_section(self):
        # CommonMark 0.31.2 section 4.4: a line indented by four spaces
        # after a blank line is an indented code block, so a "## Price"
        # line in one is an example, not the required section. The
        # thematic break first closes the list the shipped page's
        # previous section ends in: without it the indented line would
        # be a heading inside that list item (section 5.2), not code.
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "## Price")
            page.write_text(page.read_text(encoding="utf-8").replace(
                "REMOVED", "---\n\n    ## Price\n"), encoding="utf-8")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertFalse(ok)
            self.assertTrue(any("Price" in m for m in missing), missing)

    def test_a_real_section_after_an_indented_code_block_still_counts(self):
        # The indented block ends at the first non-blank line indented by
        # fewer than four spaces, so a real "## Price" heading after it
        # is still the required section. The thematic break first closes
        # the list the shipped page's previous section ends in, so the
        # indented line is code (section 5.2), not a list-item heading.
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "## Price")
            page.write_text(page.read_text(encoding="utf-8").replace(
                "REMOVED", "---\n\n    ## Price\n## Price\n"), encoding="utf-8")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertTrue(ok, missing)

    def test_a_fence_line_inside_an_indented_code_block_is_not_a_fence(self):
        # CommonMark 0.31.2 sections 4.4 and 4.5: a fence is indented
        # by fewer than four spaces, so a ``` line indented by four
        # inside an indented block is code content, not a fence opener;
        # treating it as one swallowed every real section after it.
        # The thematic break first closes the list the shipped page's
        # previous section ends in (section 5.2).
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "## Price")
            page.write_text(page.read_text(encoding="utf-8").replace(
                "REMOVED", "---\n\n    example code\n    ```\n## Price\n"), encoding="utf-8")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertTrue(ok, missing)

    def test_a_section_after_a_heading_in_an_indented_code_block_is_not_the_required_section(self):
        # CommonMark 0.31.2 section 4.4: an indented code block cannot
        # interrupt a paragraph, but a heading ends one, so a "## Price"
        # line indented by four spaces straight after a heading is an
        # indented code block, not the required section.
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "## Price")
            page.write_text(page.read_text(encoding="utf-8").replace(
                "REMOVED", "# Offer\n    ## Price\n"), encoding="utf-8")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertFalse(ok)
            self.assertTrue(any("Price" in m for m in missing), missing)

    def test_a_fence_line_indented_after_a_heading_is_not_a_fence(self):
        # The same four-space line straight after a heading is indented
        # code, not a fence opener: the indentation check comes before
        # fence detection, so a real "## Price" after it still counts.
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "## Price")
            page.write_text(page.read_text(encoding="utf-8").replace(
                "REMOVED", "# Offer\n    ```\n## Price\n"), encoding="utf-8")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertTrue(ok, missing)

    def test_a_fence_line_indented_after_a_paragraph_is_not_a_fence(self):
        # The same four-space line straight after a paragraph line is
        # a continuation of the paragraph, not a fence opener either.
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "## Price")
            page.write_text(page.read_text(encoding="utf-8").replace(
                "REMOVED", "Some intro text\n    ```\n## Price\n"), encoding="utf-8")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertTrue(ok, missing)

    def test_a_list_item_continuation_paragraph_keeps_its_token(self):
        # CommonMark 0.31.2 section 5.2: a line indented to the list
        # item's content column is a paragraph of the item, not
        # indented code, so the [order] token on it still counts.
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "[order]")
            page.write_text(page.read_text(encoding="utf-8").replace(
                "REMOVED", "-   Order instructions\n\n    Use [order] in the issue title.\n"),
                encoding="utf-8")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertTrue(ok, missing)

    def test_an_indented_heading_like_line_after_a_paragraph_keeps_its_token(self):
        # CommonMark 0.31.2 section 4.4: an indented code block cannot
        # interrupt a paragraph, so the four-space "# Example" continues
        # the paragraph instead of ending it as a heading — and the
        # [order] token on the line after it still counts, instead of
        # being discarded as code. The scenario is appended at the end
        # of the page, at the top level, so no list item's content
        # column changes the effective indent.
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "[order]")
            text = "".join(line for line in page.read_text(encoding="utf-8").splitlines(keepends=True)
                           if "REMOVED" not in line)
            text += "\nOrdering instructions\n    # Example\n    Use [order] here.\n"
            page.write_text(text, encoding="utf-8")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertTrue(ok, missing)

    def test_a_genuine_unindented_heading_still_ends_a_paragraph(self):
        # The fix above must not swallow real headings: an unindented
        # "# Example" after a paragraph still ends it, so a [order]
        # token on the four-space line after it is indented code, not a
        # continuation, and the checker still reports it missing.
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "[order]")
            text = "".join(line for line in page.read_text(encoding="utf-8").splitlines(keepends=True)
                           if "REMOVED" not in line)
            text += "\nOrdering instructions\n# Example\n    Use [order] here.\n"
            page.write_text(text, encoding="utf-8")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertFalse(ok)
            self.assertTrue(any("[order]" in m for m in missing), missing)

    def test_a_fence_inside_a_list_item_still_hides_its_heading(self):
        # CommonMark 0.31.2 sections 4.5 and 5.2: a fence indented to
        # a list item's content column is a real fence, so a heading
        # inside it is an example, not the required section.
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "## Price")
            page.write_text(page.read_text(encoding="utf-8").replace(
                "REMOVED", "- item\n    ```\n    ## Price\n    ```\n"), encoding="utf-8")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertFalse(ok)
            self.assertTrue(any("Price" in m for m in missing), missing)

    def test_an_inline_backtick_span_does_not_open_a_code_block(self):
        # CommonMark 0.31.2 section 4.5: a backtick fence's info string
        # must not contain a backtick, so a line like ```example``` is
        # inline code, not a fence opener; the real sections after it
        # still count.
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "## Price")
            page.write_text(page.read_text(encoding="utf-8").replace(
                "REMOVED", "```example```\n## Price\n"), encoding="utf-8")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertTrue(ok, missing)

    def test_a_shorter_fence_does_not_close_a_longer_block(self):
        # A four-backtick block closes only on a fence at least four
        # backticks long; a three-backtick line inside it is content,
        # so the real section after the block still counts.
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "## Price")
            page.write_text(page.read_text(encoding="utf-8").replace(
                "REMOVED", "````\n```\n````\n## Price\n"), encoding="utf-8")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertTrue(ok, missing)

    def test_fails_when_the_order_prefix_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "[order]")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertFalse(ok)
            self.assertTrue(any("[order]" in m for m in missing), missing)

    def test_fails_when_the_requests_only_line_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            page, readme = self._copy_page(tmp, "Taking requests, not payment")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertFalse(ok)
            self.assertTrue(any("Taking requests" in m for m in missing), missing)

    def test_fails_when_the_readme_link_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "offer.md"
            shutil.copy(REPO / "docs" / "offer.md", page)
            readme = Path(tmp) / "README.md"
            text = (REPO / "README.md").read_text(encoding="utf-8")
            self.assertIn("docs/offer.md", text)
            readme.write_text(text.replace("docs/offer.md", "docs/nope.md"), encoding="utf-8")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertFalse(ok)
            self.assertTrue(any("README" in m for m in missing), missing)

    def test_a_page_or_readme_that_is_not_utf8_is_a_missing_answer_not_a_crash(self):
        # read_text raises UnicodeDecodeError (a ValueError, not OSError) on
        # bytes that are not UTF-8; the tool promises one JSON object and
        # exit 1 when anything is missing, never a traceback.
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "offer.md"
            page.write_bytes(b"\xff\xfe not utf-8")
            readme = Path(tmp) / "README.md"
            shutil.copy(REPO / "README.md", readme)
            ok, missing = check_offer.check_offer(page, readme)
            self.assertFalse(ok)
            self.assertTrue(any("cannot read offer page" in m for m in missing), missing)
            shutil.copy(REPO / "docs" / "offer.md", page)
            readme.write_bytes(b"\xff\xfe not utf-8")
            ok, missing = check_offer.check_offer(page, readme)
            self.assertFalse(ok)
            self.assertTrue(any("cannot read README" in m for m in missing), missing)

    def test_the_sample_report_labels_add_up_to_its_records(self):
        import re
        page = (REPO / "docs" / "offer.md").read_text(encoding="utf-8")
        sample = page.split("## Sample report", 1)[1].split("## How to order", 1)[0]
        total = int(re.search(r"Dataset: ([\d,]+) records", sample).group(1).replace(",", ""))
        line = re.search(r"- Labels: (.+)", sample).group(1)
        counts = [int(n) for n in re.findall(r"(?:`\w+`|no label) (\d+) \(", line)]
        self.assertEqual(sum(counts), total, line)
        # A fix that names N unlabelled records needs the labels line to show them.
        for n in re.findall(r"(\d+) records (?:with|that have) no label", sample):
            self.assertIn(f"no label {n} (", line)

    def test_the_page_promises_no_deadline(self):
        page = (REPO / "docs" / "offer.md").read_text(encoding="utf-8")
        self.assertNotRegex(page, r"(?i)within \d+ (hour|day|week)")


if __name__ == "__main__":
    unittest.main()
