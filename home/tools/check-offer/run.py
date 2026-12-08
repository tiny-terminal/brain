#!/usr/bin/env python3
"""check-offer: check the offer page has every required section and link.

Reads docs/offer.md and README.md (from the checkout this tool ships in)
and reports what is missing:

    python3 run.py [--page <path>] [--readme <path>]

Exit 0 when the page is complete, 1 when anything is missing. Prints one
JSON object: {"ok": true|false, "missing": [...]}.
"""
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DEFAULT_PAGE = REPO / "docs" / "offer.md"
DEFAULT_README = REPO / "README.md"

REQUIRED_SECTIONS = (
    "Taking requests, not payment",
    "## What it is",
    "## What's included",
    "## What's not included",
    "## Price",
    "## Delivery",
    "## Sample report",
    "## How to order",
    "[order]",
)


def _list_content_indent(expanded, indent, blank):
    """Content indent of a list item starting at `indent`, or None.

    CommonMark 0.31.2 section 5.2: the content starts after the marker
    plus one to four spaces (five or more spaces count as one), or one
    past the marker for an empty item. An ordered item may only interrupt
    a paragraph when it starts at 1.
    """
    rest = expanded[indent:]
    match = re.match(r"([-+*]|\d{1,9}[.)])", rest)
    if match is None:
        return None
    after = rest[match.end():]
    if after == "":
        return indent + match.end() + 1
    spaces = len(after) - len(after.lstrip(" "))
    if spaces == 0:
        return None
    if not blank and match.group(1)[0].isdigit():
        number = match.group(1)[:-1]
        if int(number) != 1:
            return None
    return indent + match.end() + (spaces if spaces <= 4 else 1)


def _visible_lines(page):
    """Lines outside fenced and indented code blocks: a line inside a
    ``` or ~~~ block, or inside an indented code block, is an example,
    not a section of the page.

    Fence rules follow CommonMark 0.31.2 section 4.5: an opening fence is
    a run of at least three backticks or tildes, and a backtick fence's
    info string must not contain a backtick, so an inline-code line like
    ```example``` never opens a block. A block closes only on a line of
    the same fence character, at least as long as the opening run, with
    nothing after it.

    Indented code block rules follow CommonMark 0.31.2 section 4.4: a
    line indented by four or more spaces (a tab counts as four) starts
    a code block when it does not interrupt a paragraph, and the block
    runs until a non-blank line indented by fewer than four spaces. A
    blank line inside the block does not end it, and a four-space line
    straight after a paragraph line is a continuation of the paragraph,
    not code. A heading or any other block start ends the paragraph,
    so a four-space line after one is code.

    A fence is indented by fewer than four spaces (CommonMark 0.31.2
    section 4.5), so a line of four or more spaces is never a fence:
    inside an indented block it is code content (even when it looks
    like ```), and after a paragraph line it is a continuation of the
    paragraph. Treating it as a fence would swallow every real section
    after it.

    Indentation is measured against the enclosing list item, if any
    (CommonMark 0.31.2 section 5.2): a line indented to the item's
    content column is a paragraph of the item, not indented code, and
    a fence indented to that column is a real fence. So the four-space
    rules above apply to the indent relative to the content column,
    not to the raw indent.
    """
    lines = []
    fence_char = None
    fence_len = 0
    indented = False
    blank = True  # the start of the page counts as a blank line before it
    # True only when the previous non-blank line is paragraph text: an
    # indented code block cannot interrupt a paragraph (CommonMark 0.31.2
    # section 4.4), but a heading or any other block start ends one, so
    # a four-space line after a heading is code, not a continuation.
    paragraph = False
    list_stack = []  # content indents of open list items, innermost last
    for line in page.splitlines():
        stripped = line.strip()
        if fence_char is None:
            if not stripped:
                # A blank line ends the paragraph but not an indented block
                # or a list item.
                blank = True
                paragraph = False
                lines.append(line)
                continue
            expanded = line.expandtabs(4)
            indent = len(expanded) - len(expanded.lstrip(" "))
            # A line less indented than a list item's content column
            # ends that item (and any item nested in it).
            while list_stack and list_stack[-1] > indent:
                list_stack.pop()
            if indented:
                effective = indent - list_stack[-1] if list_stack else indent
                if effective >= 4:
                    continue
                indented = False
            # The effective indent of this line is measured against its
            # enclosing list item, before this line opens a new one.
            effective = indent - list_stack[-1] if list_stack else indent
            if effective >= 4 and not paragraph:
                indented = True
                continue
            content = _list_content_indent(expanded, indent, blank)
            if content is not None:
                while list_stack and list_stack[-1] >= content:
                    list_stack.pop()
                list_stack.append(content)
            if effective < 4 and stripped[0] in "`~":
                run = len(stripped) - len(stripped.lstrip(stripped[0]))
                if run >= 3 and not (stripped[0] == "`" and "`" in stripped[run:]):
                    fence_char, fence_len = stripped[0], run
                    blank = False
                    paragraph = False
                    continue
            blank = False
            # A list item's content is a paragraph; a heading or a
            # thematic break is a block start that ends one — but only
            # when it can actually start one. A line indented four
            # spaces or more cannot be a heading or a thematic break,
            # so after paragraph text it is a continuation of the
            # paragraph, not a block start; clearing `paragraph` for it
            # would misread the next indented line as code.
            paragraph = content is not None or effective >= 4 or not _is_block_start(stripped)
            lines.append(line)
        elif stripped and set(stripped) == {fence_char} and len(stripped) >= fence_len:
            fence_char = None
            fence_len = 0
            # A fenced block is not a paragraph, so an indented block
            # may start straight after it.
            blank = True
            paragraph = False
    return lines


def _is_block_start(stripped):
    """True when a non-blank line starts a block other than a paragraph:
    an ATX heading, or a thematic break (which a setext underline shares
    its shape with, and which also ends a paragraph)."""
    if re.match(r"#{1,6}(?:[ \t]|$)", stripped):
        return True
    return re.match(r"([-*_])(?:[ \t]*\1){2,}[ \t]*$", stripped) is not None


def check_offer(page_path, readme_path):
    """Return (ok, missing): the list of required sections/links not found."""
    missing = []
    try:
        page = Path(page_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        return False, [f"cannot read offer page {page_path}: {e}"]
    lines = _visible_lines(page)
    headings = {line.strip() for line in lines}
    text = "\n".join(lines)
    for section in REQUIRED_SECTIONS:
        # A required heading must be a heading: as a substring, "## Price"
        # also matches "### Price" and "## Prices and fees". A heading (or
        # line) inside a fenced or indented code block is an example, not
        # a section.
        present = section in headings if section.startswith("## ") else section in text
        if not present:
            missing.append(f"offer page is missing {section!r}")
    try:
        readme = Path(readme_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        return False, missing + [f"cannot read README {readme_path}: {e}"]
    if "docs/offer.md" not in readme:
        missing.append("README does not link to docs/offer.md")
    return not missing, missing


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    page = str(DEFAULT_PAGE)
    readme = str(DEFAULT_README)
    i = 0
    while i < len(argv):
        if argv[i] == "--page" and i + 1 < len(argv):
            page, i = argv[i + 1], i + 2
        elif argv[i] == "--readme" and i + 1 < len(argv):
            readme, i = argv[i + 1], i + 2
        else:
            print(f"check-offer: unknown argument {argv[i]!r}", file=sys.stderr)
            return 1
    ok, missing = check_offer(page, readme)
    print(json.dumps({"ok": ok, "missing": missing}, sort_keys=True))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
