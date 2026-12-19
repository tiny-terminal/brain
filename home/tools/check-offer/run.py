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


def _fence_candidate(text):
    """A run of 3+ fence chars, valid or not (backtick in the info string)."""
    return bool(text) and text[0] in "`~" and len(text) - len(text.lstrip(text[0])) >= 3


def _marker_kind(marker):
    return marker if len(marker) == 1 else marker[-1]


def _escaped(line, i):
    """True when line[i] is escaped by an odd run of backslashes."""
    return (len(line[:i]) - len(line[:i].rstrip("\\"))) % 2 == 1


def _span_closes_later(run, lines, start, base, containers):
    """Does a code span of `run` backticks close later in this paragraph?
    Spans may cross line endings within a paragraph (CommonMark 6.1) and
    must resolve before contents are read as comments; the paragraph ends
    at a blank line or an interrupting block, and an escaped backtick
    (odd backslashes before it) never closes the span."""
    for line in lines[start:]:
        if not line.strip():
            return False
        lead, first_idx = _indent(line)
        after = line[first_idx:]
        if lead < base + 4:
            if (
                _opening_fence(after) is not None
                or _THEMATIC_BREAK.match(after)
                or _ATX_HEADING.match(after)
                or _SETEXT_UNDERLINE.match(after)
                or after.startswith("<!--")
            ):
                return False
            match = _LIST_MARKER.match(after)
            if match and after[match.end():].strip():
                kind = _marker_kind(match.group(1))
                if any(lead < cbase and kind == ckind for cbase, ckind in containers):
                    return False
                if _list_marker_can_start(after, True, False) is not None:
                    return False
        i = 0
        while i < len(line):
            if line[i] == "`":
                other = len(line[i:]) - len(line[i:].lstrip("`"))
                if other == run and not _escaped(line, i):
                    return True
                i += other
            else:
                i += 1
    return False


def _before_strip(after, lead, list_stack, in_paragraph):
    """Classify the original line before comments are stripped.

    Returns (skip_strip, allow_span, span_base, no_fence_depth,
    fence_opens, containers). Fences and indented code (incl. list-relative)
    are judged on the source: stripping first could invent a fence or strip
    a marker that is fence info / code text. `no_fence_depth` marks an
    invalid fence candidate; `allow_span` = paragraph text.
    """
    keep = len(list_stack)
    while keep > 0 and lead < list_stack[keep - 1][0]:
        keep -= 1
    popped = keep < len(list_stack)
    new_base = list_stack[keep - 1][0] if keep > 0 else 0
    containers = [(entry[0], entry[2]) for entry in list_stack[:keep]]
    if lead >= new_base + 4:
        # Indented code outside a paragraph; paragraph continuation in one.
        return not in_paragraph, in_paragraph, new_base, None, False, containers
    if _opening_fence(after) is not None:
        return True, False, new_base, None, True, containers
    no_fence = 0 if _fence_candidate(after) else None
    if (
        _THEMATIC_BREAK.match(after)
        or (in_paragraph and not popped and _SETEXT_UNDERLINE.match(after))
        or _ATX_HEADING.match(after)
    ):
        return False, False, new_base, no_fence, False, containers
    marker = _list_marker_can_start(after, in_paragraph, popped)
    if marker is None:
        return False, True, new_base, no_fence, False, containers
    cur_col = lead
    depth = 1
    while True:
        text, sep, rest = marker
        sep_width = _expanded_width(cur_col + len(text), sep)
        if rest.strip() and sep_width > 4:
            return True, False, new_base, None, False, containers
        col = cur_col + len(text) + (1 if (not rest.strip() or sep_width > 4) else sep_width)
        containers = containers + [(col, _marker_kind(text))]
        if not rest.strip():
            return False, False, col, None, False, containers
        if _opening_fence(rest) is not None:
            return True, False, col, None, True, containers
        if _fence_candidate(rest):
            return False, True, col, depth, False, containers
        if _THEMATIC_BREAK.match(rest) or _ATX_HEADING.match(rest):
            return False, False, col, None, False, containers
        nested = _list_marker_can_start(rest, False, False)
        if nested is None:
            return False, True, col, None, False, containers
        cur_col = col
        marker = nested
        depth += 1


def _strip_comments(line, in_comment, in_paragraph, lines=(), start=0,
                    base=0, containers=(), allow_span=True, code_run=0):
    """Remove HTML comments from one line.

    Returns (text, still_in_comment, block, code_run). A commented-out
    heading or link is not rendered, so it cannot satisfy a required
    section, exactly like one inside a fence. Each comment leaves a NUL
    placeholder, so text after it keeps its place and cannot slide into
    a heading's spot. `block` is True when a comment opens the line
    outside a paragraph: that is a CommonMark HTML block (section 4.6,
    type 2), whose closing line is HTML to its end, so the rest of that
    line goes too. A comment marker inside an inline code span is
    literal text, and an escaped \\<!-- opens nothing. A span may cross
    line endings within its paragraph: when `allow_span` and the span
    closes on a later line of the paragraph, the rest of this line is
    literal and `code_run` carries the open run to the next line, which
    is likewise literal until the closing run.
    """
    out = []
    i = 0
    block = False
    if code_run:
        close = -1
        j = 0
        while j < len(line):
            if line[j] == "`":
                other = len(line[j:]) - len(line[j:].lstrip("`"))
                if other == code_run and not _escaped(line, j):
                    close = j
                    break
                j += other
            else:
                j += 1
        if close == -1:
            return line, False, False, code_run
        out.append(line[:close + code_run])
        i = close + code_run
        code_run = 0
    while i < len(line):
        if in_comment:
            end = line.find("-->", i)
            bang = line.find("--!>", i)
            if bang != -1 and (end == -1 or bang < end):
                end, width = bang, 4
            else:
                width = 3
            if end == -1:
                return "".join(out), True, block, 0
            i = end + width
            in_comment = False
            if block:
                return "".join(out), False, block, 0
            continue
        if line.startswith("<!--", i):
            if _escaped(line, i):
                out.append(line[i])
                i += 1
                continue
            if not "".join(out).strip() and not in_paragraph:
                block = True
            out.append("\x00")
            # `<!-->` and `<!--->` are complete (abruptly closed) comments.
            if line.startswith("<!-->", i):
                i += 5
            elif line.startswith("<!--->", i):
                i += 6
            else:
                i += 4
                in_comment = True
                continue
            if block:
                return "".join(out), False, block, 0
            continue
        if line[i] == "`" and not _escaped(line, i):
            run = len(line[i:]) - len(line[i:].lstrip("`"))
            close = -1
            j = i + run
            while j < len(line):
                if line[j] == "`":
                    other = len(line[j:]) - len(line[j:].lstrip("`"))
                    if other == run and not _escaped(line, j):
                        close = j
                        break
                    j += other
                else:
                    j += 1
            if close != -1:
                out.append(line[i:close + run])
                i = close + run
                continue
            if allow_span and _span_closes_later(run, lines, start, base, containers):
                out.append(line[i:])
                return "".join(out), False, block, run
        out.append(line[i])
        i += 1
    return "".join(out), in_comment, block, 0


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

    Rules follow CommonMark 0.31.2 sections 2.2, 4.1, 4.4, 4.5, 4.6, and 5.2:
    HTML comments are not rendered, so their lines are hidden too.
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
    list_stack = []  # [content_col, is_empty, marker_kind]
    fence_char = None
    fence_len = 0
    fence_base = 0
    in_paragraph = False
    in_comment = False
    comment_block = False
    code_run = 0
    page_lines = page.splitlines()
    for idx, line in enumerate(page_lines):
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
        base_now = list_stack[-1][0] if list_stack else 0
        if code_run and not blank:
            # Inside a code span that crosses line endings: literal text
            # until the closing run, never a heading or comment.
            containers = [(entry[0], entry[2]) for entry in list_stack]
            text, in_comment, block, code_run = _strip_comments(
                line, False, True, page_lines, idx + 1, base_now, containers,
                True, code_run)
            lines.append("\x00" + text.strip())
            in_paragraph = True
            continue
        code_run = 0
        # Classify the original line first (fence openings, indented code
        # relative to a list item); only then strip HTML comments, and
        # never while a fence is open (handled above).
        (skip_strip, allow_span, span_base, no_fence_depth, fence_opens,
         containers) = _before_strip(line[first_idx:], lead, list_stack,
                                     in_paragraph)
        if in_comment and not comment_block and (blank or not allow_span):
            # An inline comment cannot cross a block boundary: the
            # paragraph it opened in has ended (blank line, heading,
            # fence, ...), so this line is a new block, not comment text.
            # A comment block (comment_block) crosses blanks until -->.
            in_comment = False
            in_paragraph = False
        if in_comment:
            skip_strip = False
            allow_span = not comment_block
            span_base = base_now
            containers = [(entry[0], entry[2]) for entry in list_stack]
            no_fence_depth = None
            fence_opens = False
        if not skip_strip:
            was_comment = in_comment
            line, in_comment, block, code_run = _strip_comments(
                line, in_comment, in_paragraph, page_lines, idx + 1,
                span_base, containers, allow_span)
            if block:
                comment_block = True
            if was_comment:
                if in_comment or comment_block or not line.strip(" \t\x00"):
                    lines.append("")
                    if not in_comment:
                        comment_block = False
                        in_paragraph = False
                    continue
                # An inline comment ended mid-line: the rest continues
                # the paragraph it interrupted, so it is text, never a
                # heading of its own.
                lines.append("\x00" + line.strip())
                in_paragraph = True
                continue
            if not in_comment:
                comment_block = False
            elif not line.strip(" \t\x00"):
                lines.append("")
                in_paragraph = False
                continue
            blank = not line.strip(" \t\x00")
            lead, first_idx = _indent(line)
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
                    fence_opens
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
        opened = None if no_fence_depth == 0 else _opening_fence(after)
        if opened is not None:
            fence_char, fence_len = opened
            fence_base = base
            in_comment = False  # a marker in the info string opens nothing
            in_paragraph = False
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
            depth = 0
            while True:
                depth += 1
                marker, sep, rest = cur_marker
                sep_width = _expanded_width(cur_col + len(marker), sep)
                is_empty = not rest.strip()
                col = cur_col + len(marker) + (
                    1 if (is_empty or sep_width > 4) else sep_width
                )
                list_stack.append([col, is_empty, _marker_kind(marker)])
                if is_empty:
                    in_paragraph = False
                    lines.append("")
                    break
                if sep_width > 4:
                    in_paragraph = False
                    break
                cur_col = col
                opened = None if no_fence_depth == depth else _opening_fence(rest)
                if opened is not None:
                    fence_char, fence_len = opened
                    fence_base = col
                    in_comment = False
                    in_paragraph = False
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
                lines.append(rest)
                break
            continue
        in_paragraph = True
        lines.append((" " * (lead - base)) + after)
    return lines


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
    if "docs/offer.md" not in "\n".join(_visible_lines(readme)):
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
