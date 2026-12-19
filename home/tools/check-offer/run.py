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
# A link reference definition ("[order]: /order", destination or title
# optionally on the next line) renders nothing, so it is not visible text:
# alone it is neither the [order] prefix nor a link to the offer page.
_LINK_REF_TITLE = r"""(?:"[^"\n]*"|'[^'\n]*'|\([^()\n]*\))"""
_LINK_REF_DEST = r"""(?:<[^<>\n]*>|\S+)"""
_LINK_REF_DEF = re.compile(
    rf"^[ \t]{{0,3}}\[([^\]\n]+)\]:[ \t]*({_LINK_REF_DEST})"
    rf"(?:[ \t]+({_LINK_REF_TITLE}))?[ \t]*$")
_LINK_REF_DEF_OPEN = re.compile(r"^[ \t]{0,3}\[([^\]\n]+)\]:[ \t]*$")
# A destination or title continued on the next line may be indented past
# three columns: it continues the definition's paragraph, so it is not an
# indented code block (CommonMark 0.31.2 section 4.7).
_LINK_REF_NEXT_DEST = re.compile(
    rf"^[ \t]*({_LINK_REF_DEST})(?:[ \t]+({_LINK_REF_TITLE}))?[ \t]*$")
_LINK_REF_NEXT_TITLE = re.compile(rf"^[ \t]*{_LINK_REF_TITLE}[ \t]*$")


def _normalize_label(label):
    return " ".join(label.split()).casefold()


def _split_link_reference_definitions(lines):
    """(visible text, [(label, destination)]) with definitions removed."""
    kept, definitions, seen = [], [], set()
    in_paragraph = False
    i = 0
    while i < len(lines):
        line = lines[i]
        # A definition cannot interrupt a paragraph (section 4.7): after
        # paragraph text it is visible text and defines nothing.
        match = None if in_paragraph else _LINK_REF_DEF.match(line)
        opened = None if in_paragraph else _LINK_REF_DEF_OPEN.match(line)
        nxt = (_LINK_REF_NEXT_DEST.match(lines[i + 1])
               if opened and i + 1 < len(lines) else None)
        if match or nxt:
            label, dest, title = ((match.group(1), match.group(2), match.group(3))
                                  if match else
                                  (opened.group(1), nxt.group(1), nxt.group(2)))
            # The first definition of a label wins (section 4.7); later
            # ones still render nothing, so they are still removed.
            if _normalize_label(label) not in seen:
                seen.add(_normalize_label(label))
                definitions.append((label, dest.strip("<>")))
            i += 1 if match else 2
            # A title may continue on the line after the destination,
            # unless the definition already has one: then a quoted next
            # line is visible text, not a second title.
            if not title and i < len(lines) and _LINK_REF_NEXT_TITLE.match(lines[i]):
                i += 1
            in_paragraph = False
            continue
        kept.append(line)
        stripped = line.strip()
        in_paragraph = bool(stripped) and not (
            _ATX_HEADING.match(stripped)
            or _THEMATIC_BREAK.match(stripped)
            or _SETEXT_UNDERLINE.match(stripped))
        i += 1
    return "\n".join(kept), definitions


def _without_code_spans(text):
    """Text with code spans blanked: a reference inside one is no link."""
    out, i = [], 0
    while i < len(text):
        if text[i] != "`" or (i and text[i - 1] == "\\"):
            out.append(text[i])
            i += 1
            continue
        run = len(text[i:]) - len(text[i:].lstrip("`"))
        closing = re.search(r"(?<!`)" + "`" * run + r"(?!`)", text[i + run:])
        if closing is None:
            out.append(text[i:i + run])
            i += run
            continue
        end = i + run + closing.end()
        out.append("".join("\n" if ch == "\n" else " " for ch in text[i:end]))
        i = end
    return "".join(out)


def _bracket_end(text, start):
    """Index just past the ']' balancing text[start] == '[', or None."""
    depth, i = 0, start
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "[":
            depth += 1
        elif text[i] == "]":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return None


def _reference_link_labels(text):
    """Labels reference links use; images and code spans use none."""
    text = _without_code_spans(text)
    labels, i = set(), 0
    while i < len(text):
        image = text[i] == "!" and text[i + 1:i + 2] == "["
        if not image and not (text[i] == "[" and not (i and text[i - 1] == "\\")):
            i += 1
            continue
        end = _bracket_end(text, i + 1 if image else i)
        if end is None:
            break
        label = text[(i + 2 if image else i + 1):end - 1]
        second_end = _bracket_end(text, end) if text[end:end + 1] == "[" else None
        if second_end is not None:
            if not image:
                labels.add(_normalize_label(text[end + 1:second_end - 1] or label))
            i = second_end
        elif text[end:end + 1] in ("(", ":"):
            i = end  # inline link, or a definition: not a reference use
        else:
            if not image:
                labels.add(_normalize_label(label))
            i = end
    return labels


def _visible_text(lines):
    """The visible lines joined, minus link reference definitions."""
    return _split_link_reference_definitions(lines)[0]


def _readme_links_offer(readme):
    text, definitions = _split_link_reference_definitions(_visible_lines(readme))
    if "docs/offer.md" in text:
        return True
    # A definition a reference link actually uses is a real link; one
    # nothing uses renders nothing and links nowhere. "./docs/offer.md"
    # and "docs/offer.md#how-to-order" link to the same page.
    used = _reference_link_labels(text)
    return any(dest.split("#", 1)[0].removeprefix("./") == "docs/offer.md"
               and _normalize_label(label) in used
               for label, dest in definitions)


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
    text = _visible_text(lines)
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
    if not _readme_links_offer(readme):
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
