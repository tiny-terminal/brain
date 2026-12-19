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


_LIST_MARKER = re.compile(r"([-+*]|[0-9]{1,9}[.)])([ \t]+|$)")
_THEMATIC_BREAK = re.compile(r"^(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")
_SETEXT_UNDERLINE = re.compile(r"^(?:=+|-+)[ \t]*$")
_ATX_HEADING = re.compile(r"^#{1,6}(?:[ \t]|$)")

# CommonMark raw HTML (section 6.6): an open/closing tag, comment
# (including the short `<!-->` and `<!--->` forms), processing
# instruction, declaration, or CDATA section. Backticks inside one
# recognized outside a code span (e.g. in a quoted attribute value)
# are part of the tag, never code-span delimiters.
_HTML_TAG = re.compile(
    r"<[A-Za-z][A-Za-z0-9-]*"
    r"(?:[ \t\r\n]+[A-Za-z_:][A-Za-z0-9_.:-]*"
    r"(?:[ \t\r\n]*=[ \t\r\n]*"
    r"(?:[^ \t\r\n\"\'=<>`]+|'[^']*'|\"[^\"]*\"))?)*"
    r"[ \t\r\n]*/?>"
    r"|</[A-Za-z][A-Za-z0-9-]*[ \t\r\n]*>"
    r"|<!--(?:>|->|(?:[^-]|-(?!->))*-->)"
    r"|<\?.*?\?>"
    r"|<![A-Z]+[^>]*>"
    r"|<!\[CDATA\[.*?\]\]>",
    re.DOTALL,
)

# CommonMark autolinks (section 6.5): a URI scheme or an email
# address in angle brackets. A backtick inside one (allowed in a
# URI and in an email local part) is link content, never a
# code-span delimiter.
_AUTOLINK = re.compile(
    r"<[A-Za-z][A-Za-z0-9+.-]{1,31}:[^ \t\r\n<>\x00-\x1f\x7f]+>"
    r"|<[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*>"
)

# ASCII punctuation a backslash can escape (section 2.4).
_ASCII_PUNCT = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"


def _indent(line):
    """Return (column, index) of the first non-space/tab char (CommonMark 4-column tab stops)."""
    col = 0
    for idx, ch in enumerate(line):
        if ch == " ":
            col += 1
        elif ch == "\t":
            col += 4 - (col % 4)
        else:
            return col, idx
    return col, len(line)


def _expanded_width(start_col, text):
    col = start_col
    for ch in text:
        col += (4 - (col % 4)) if ch == "\t" else 1
    return col - start_col


def _opening_fence(text):
    if text and text[0] in "`~":
        run = len(text) - len(text.lstrip(text[0]))
        if run >= 3 and not (text[0] == "`" and "`" in text[run:]):
            return text[0], run
    return None


def _list_marker_can_start(text, in_paragraph, popped):
    match = _LIST_MARKER.match(text)
    if not match:
        return None
    marker, sep = match.group(1), match.group(2)
    marker_kind = marker[-1]
    rest = text[match.end():]
    can_start = (
        popped
        or not in_paragraph
        or (
            bool(rest.strip())
            and (marker_kind not in ".)" or int(marker[:-1]) == 1)
        )
    )
    return (marker, sep, rest) if can_start else None


def _visible_lines(page):
    """Lines outside fenced and indented code blocks: a line inside a code
    block is an example, not a section of the page.

    Rules follow CommonMark 0.31.2 sections 2.2, 4.1, 4.4, 4.5, and 5.2:
    indentation is measured with 4-column tab stops relative to the enclosing
    container (top-level or active list item's content column). Opening and
    closing fences may be indented by 0 to 3 columns past that column; four or
    more columns outside a paragraph is an indented code block and is skipped.
    A backtick fence's info string must not contain a backtick, so an inline
    span like ```example``` never opens a block. A fenced block closes on a
    matching fence at least as long as the opening run (with only optional
    trailing spaces or tabs), or when an enclosing list item ends.
    """
    lines = []
    list_stack = []  # [content_col, is_empty]
    fence_char = None
    fence_len = 0
    fence_base = 0
    in_paragraph = False
    for line in page.splitlines():
        blank = not line.strip()
        lead, first_idx = _indent(line)
        if fence_char is not None:
            if not blank and fence_base > 0 and lead < fence_base:
                # Enclosing list item ended; close its nested fence and process this line.
                fence_char = None
                fence_len = 0
                fence_base = 0
            else:
                if not blank and fence_base <= lead <= fence_base + 3:
                    closing = line[first_idx:].rstrip(" \t")
                    if closing and set(closing) == {fence_char} and len(closing) >= fence_len:
                        fence_char = None
                        fence_len = 0
                        fence_base = 0
                continue
        if blank:
            in_paragraph = False
            # CommonMark §5.2: an empty list item ends at a following blank line.
            while list_stack and list_stack[-1][1]:
                list_stack.pop()
            lines.append(line)
            continue
        keep = len(list_stack)
        while keep > 0 and lead < list_stack[keep - 1][0]:
            keep -= 1
        popped = keep < len(list_stack)
        new_base = list_stack[keep - 1][0] if keep > 0 else 0
        after = line[first_idx:]
        if popped:
            if in_paragraph:
                # CommonMark §5.2: an outdented line that cannot interrupt the
                # open paragraph is a lazy continuation and keeps the list open.
                interrupts = lead < new_base + 4 and (
                    _opening_fence(after) is not None
                    or _THEMATIC_BREAK.match(after) is not None
                    or _ATX_HEADING.match(after) is not None
                    or _list_marker_can_start(after, True, True) is not None
                )
                if not interrupts:
                    lines.append((" " * (lead - new_base)) + after)
                    continue
            del list_stack[keep:]
        if list_stack:
            list_stack[-1][1] = False
        base = list_stack[-1][0] if list_stack else 0
        if lead >= base + 4:
            if not in_paragraph:
                # CommonMark §4.4 indented code block.
                continue
            lines.append((" " * (lead - base)) + after)
            continue
        opened = _opening_fence(after)
        if opened is not None:
            fence_char, fence_len = opened
            fence_base = base
            in_paragraph = False
            # The fence interrupts any open block; keep a blank separator
            # so inline content either side is never read as one block.
            lines.append("")
            continue
        if _THEMATIC_BREAK.match(after) or (
            in_paragraph and not popped and _SETEXT_UNDERLINE.match(after)
        ):
            in_paragraph = False
            lines.append((" " * (lead - base)) + after)
            continue
        if _ATX_HEADING.match(after):
            in_paragraph = False
            lines.append((" " * (lead - base)) + after)
            continue
        first_marker = _list_marker_can_start(after, in_paragraph, popped)
        if first_marker is not None:
            cur_col = lead
            cur_marker = first_marker
            while True:
                marker, sep, rest = cur_marker
                sep_width = _expanded_width(cur_col + len(marker), sep)
                is_empty = not rest.strip()
                col = cur_col + len(marker) + (
                    1 if (is_empty or sep_width > 4) else sep_width
                )
                list_stack.append([col, is_empty])
                if is_empty:
                    in_paragraph = False
                    lines.append("")
                    break
                if sep_width > 4:
                    in_paragraph = False
                    break
                cur_col = col
                opened = _opening_fence(rest)
                if opened is not None:
                    fence_char, fence_len = opened
                    fence_base = col
                    in_paragraph = False
                    lines.append("")
                    break
                if _THEMATIC_BREAK.match(rest) or _ATX_HEADING.match(rest):
                    in_paragraph = False
                    lines.append(rest)
                    break
                nested = _list_marker_can_start(rest, False, False)
                if nested is not None:
                    list_stack[-1][1] = False
                    cur_marker = nested
                    continue
                in_paragraph = True
                # A list item is its own block; keep a blank separator
                # so its inline content is never read with a neighbour's.
                lines.append("")
                lines.append(rest)
                break
            continue
        in_paragraph = True
        lines.append((" " * (lead - base)) + after)
    return lines


def _code_span_end(text, i):
    """(run, end) for the backtick run at I: END is just past the
    closing run of the same length (section 6.1), or None when the
    run is unmatched literal text. HTML, autolinks, and link syntax
    are not recognized inside an open span, so a backtick in apparent
    markup here still closes it."""
    run = 1
    while i + run < len(text) and text[i + run] == "`":
        run += 1
    j = i + run
    while j < len(text):
        if text[j] == "`":
            end = j
            while end < len(text) and text[end] == "`":
                end += 1
            if end - j == run:
                return run, end
            j = end
        else:
            j += 1
    return run, None


def _is_image_opener(text, i):
    """True when the `[` at I opens an image: an unescaped `!`
    immediately before it (sections 6.3 and 6.4)."""
    if i == 0 or text[i - 1] != "!":
        return False
    backslashes = 0
    j = i - 2
    while j >= 0 and text[j] == "\\":
        backslashes += 1
        j -= 1
    return backslashes % 2 == 0


def _link_destination_end(text, close):
    """END just past the `(destination "title")` part after the
    `]` at CLOSE (section 6.3), or None when there is no such
    part. A backtick in the destination or title is link syntax,
    never a code-span delimiter, so that part is consumed whole."""
    if close + 1 >= len(text) or text[close + 1] != "(":
        return None
    j = close + 2
    while j < len(text) and text[j] in " \t\r\n\f\v":
        j += 1
    if j < len(text) and text[j] == ")":
        return j + 1
    # Link destination: pointy-bracketed, or bare with balanced
    # parentheses and no whitespace or control characters.
    if j < len(text) and text[j] == "<":
        j += 1
        while j < len(text) and text[j] not in ">\n<":
            if text[j] == "\\" and j + 1 < len(text) and text[j + 1] in _ASCII_PUNCT:
                j += 1
            j += 1
        if j >= len(text) or text[j] != ">":
            return None
        j += 1
    else:
        start = j
        parens = 0
        while (
            j < len(text)
            and text[j] not in " \t\r\n\f\v"
            and ord(text[j]) > 31
            and ord(text[j]) != 127
        ):
            ch = text[j]
            if ch == "\\" and j + 1 < len(text) and text[j + 1] in _ASCII_PUNCT:
                j += 2
                continue
            if ch == "(":
                parens += 1
            elif ch == ")":
                if not parens:
                    break
                parens -= 1
            j += 1
        if j == start or parens:
            return None
    # Optional title, separated from the destination by whitespace:
    # "...", '...', or (...), with backslash escapes.
    spaced = j
    while j < len(text) and text[j] in " \t\r\n\f\v":
        j += 1
    if j > spaced and j < len(text) and text[j] in "\"'(":
        opener = text[j]
        closer = ")" if opener == "(" else opener
        j += 1
        while j < len(text) and text[j] != closer:
            if opener == "(" and text[j] == "(":
                return None
            if text[j] == "\\" and j + 1 < len(text) and text[j + 1] in _ASCII_PUNCT:
                j += 1
            j += 1
        if j >= len(text):
            return None
        j += 1
        while j < len(text) and text[j] in " \t\r\n\f\v":
            j += 1
    if j < len(text) and text[j] == ")":
        return j + 1
    return None


def _inline_link_end(text, i):
    """(close, end) when an inline link or image starts at the `[`
    at I (sections 6.3 and 6.4): CLOSE is its matching `]`, END
    just past the `(destination "title")` part, which the caller
    copies whole so a backtick there is never a code-span
    delimiter; the text between the brackets is still scanned for
    code spans by the caller. None when the brackets are not an
    inline link or image. A link may not contain another link, so
    a `[` whose brackets hold a complete inline link does not
    open a link: its `]` and the text after it stay literal, and
    backticks there delimit code spans. Balanced brackets without
    a nested link are still link text, and an image may contain
    a link in its description."""
    # Open brackets, outermost first: [is_image, contains_link].
    stack = [[_is_image_opener(text, i), False]]
    j = i + 1
    while j < len(text):
        ch = text[j]
        if ch == "\\" and j + 1 < len(text) and text[j + 1] in _ASCII_PUNCT:
            j += 2
            continue
        if ch == "`":
            run, closing = _code_span_end(text, j)
            j = closing if closing is not None else j + run
            continue
        if ch == "<":
            tag = _AUTOLINK.match(text, j) or _HTML_TAG.match(text, j)
            if tag is not None:
                j = tag.end()
                continue
        if ch == "[":
            stack.append([_is_image_opener(text, j), False])
            j += 1
            continue
        if ch == "]":
            is_image, contains_link = stack.pop()
            if not stack:
                if contains_link and not is_image:
                    return None
                end = _link_destination_end(text, j)
                return (j, end) if end is not None else None
            if is_image or not contains_link:
                end = _link_destination_end(text, j)
                if end is not None:
                    if not is_image:
                        # A complete inner link: no enclosing link
                        # opener may open a link. When the outermost
                        # bracket is a link opener it is literal text;
                        # inside an image, only the link openers
                        # between it and the inner link are literal,
                        # so their apparent destinations stay literal
                        # too and are not skipped.
                        if not stack[0][0]:
                            return None
                        for opener in stack:
                            if not opener[0]:
                                opener[1] = True
                    j = end
                    continue
            j += 1
            continue
        j += 1
    return None


def _without_code_spans(text, _depth=0):
    """TEXT with inline code spans blanked (CommonMark section 6.1: a
    run of backticks opens a span closed by a run of the same length;
    an unmatched run is literal text). A mention inside a span is not
    a link, so the README check reads this; the offer page itself is
    not read this way, because its `[order]` title prefix is written
    in inline code on purpose. Backticks inside raw HTML, an
    autolink, or an inline link's destination/title are part of
    that syntax, not delimiters; code spans in link text are still
    blanked."""
    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        # A backslash escape (section 2.4): \` is not a delimiter,
        # \< is literal text, not an HTML or autolink opener, and
        # \[ does not open a link. Consuming \\ as a pair keeps a
        # real tag after an even run recognizable.
        if ch == "\\" and i + 1 < len(text) and text[i + 1] in _ASCII_PUNCT:
            out.append(text[i:i + 2])
            i += 2
            continue
        if ch == "<":
            tag = _AUTOLINK.match(text, i) or _HTML_TAG.match(text, i)
            if tag is not None:
                out.append(tag.group(0))
                i = tag.end()
                continue
        if ch == "[" and _depth < 50:
            link = _inline_link_end(text, i)
            if link is not None:
                close, end = link
                out.append("[")
                out.append(_without_code_spans(text[i + 1:close], _depth + 1))
                out.append(text[close:end])
                i = end
                continue
        if ch != "`":
            out.append(ch)
            i += 1
            continue
        run, closing = _code_span_end(text, i)
        if closing is None:
            out.append("`" * run)
            i += run
        else:
            out.append(" ")
            i = closing
    return "".join(out)


def _without_code_spans_in_blocks(lines):
    """Visible LINES with inline code spans blanked, block by block.

    CommonMark parses inline content separately within each block, so a
    backtick in one paragraph cannot pair with one in another and
    swallow a real link between them; a span may still cross a soft
    line break inside one paragraph. Blank lines (including the
    separators _visible_lines keeps at fences and list items), ATX
    headings, thematic breaks, and setext underlines bound a block."""
    blocks = []
    current = []

    def flush():
        if current:
            blocks.append("\n".join(current))
            current.clear()

    for line in lines:
        if not line.strip():
            flush()
            continue
        indent, first_idx = _indent(line)
        text = line[first_idx:]
        if indent <= 3 and (
            _ATX_HEADING.match(text) or _THEMATIC_BREAK.match(text)
        ):
            flush()
            blocks.append(line)
            continue
        current.append(line)
        if indent <= 3 and _SETEXT_UNDERLINE.match(text):
            flush()
    flush()
    return "\n\n".join(_without_code_spans(block) for block in blocks)


def check_offer(page_path, readme_path):
    """Return (ok, missing): the list of required sections/links not found."""
    missing = []
    try:
        page = Path(page_path).read_text(encoding="utf-8")
    except (OSError, ValueError) as e:
        return False, [f"cannot read offer page {page_path}: {e}"]
    lines = _visible_lines(page)
    headings = {
        line.strip()
        for line in lines
        if _indent(line)[0] <= 3
    }
    text = "\n".join(lines)
    for section in REQUIRED_SECTIONS:
        # A required heading must be a heading: as a substring, "## Price"
        # also matches "### Price" and "## Prices and fees". A heading (or
        # line) inside a fenced code block is an example, not a section.
        present = section in headings if section.startswith("## ") else section in text
        if not present:
            missing.append(f"offer page is missing {section!r}")
    try:
        readme = Path(readme_path).read_text(encoding="utf-8")
    except (OSError, ValueError) as e:
        return False, missing + [f"cannot read README {readme_path}: {e}"]
    if "docs/offer.md" not in _without_code_spans_in_blocks(_visible_lines(readme)):
        missing.append("README does not link to docs/offer.md")
    return not missing, missing


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    page = str(DEFAULT_PAGE)
    readme = str(DEFAULT_README)
    seen = set()
    i = 0
    while i < len(argv):
        if argv[i] in ("--page", "--readme") and i + 1 < len(argv):
            if argv[i] in seen:
                # A flag named twice has no one value: keeping the last
                # silently discards the first, so a call that named two
                # pages (or two READMEs) would check one of them and say
                # nothing. Refuse it, like an unknown argument.
                print(f"check-offer: {argv[i]} given twice", file=sys.stderr)
                return 1
            seen.add(argv[i])
            if argv[i] == "--page":
                page = argv[i + 1]
            else:
                readme = argv[i + 1]
            i += 2
        else:
            print(f"check-offer: unknown argument {argv[i]!r}", file=sys.stderr)
            return 1
    ok, missing = check_offer(page, readme)
    print(json.dumps({"ok": ok, "missing": missing}, sort_keys=True))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
