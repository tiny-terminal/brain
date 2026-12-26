"""Verification codes and links, read out of a message.

A code is 4 to 8 capital letters and digits with at least one digit
("482913", "K7Q2PX", "123-456"), standing alone and within CONTEXT
characters of a word like code, verify, OTP or sign in. A four-digit year is
not a code. A link is returned only when the guard's link allowlist would
let it out (`guard.links`), and only from a message that talks about
verifying; every other link is counted as withheld, never shown, since a
"verify your account" mail is exactly what phishing looks like.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any

_KEYWORD = re.compile(
    r"\b(?:codes?|verify|verifying|verification|otp|one[- ]time|passcode|pin|security|confirm\w*|log\s?in|sign[- ]?in|2fa|two[- ]factor|activate|activation)\b",
    re.IGNORECASE,
)
_CODE = re.compile(
    r"(?<![\w/=._@-])"
    r"(?<!:[0-9A-Fa-f]:)(?<!:[0-9A-Fa-f]{2}:)(?<!:[0-9A-Fa-f]{3}:)(?<!:[0-9A-Fa-f]{4}:)"
    r"((?=[A-Z0-9-]*[0-9])(?:[A-Z0-9]{4,8}|[0-9]{3}[- ][0-9]{3}))"
    r"(?![\w/=_@-])(?!\.\w)(?!:[0-9A-Fa-f])"
)
_YEAR = re.compile(r"^(?:19|20)\d\d$")
CONTEXT = 80

_IPV6_CANDIDATE = re.compile(r"[0-9A-Fa-f:.]+")


def _ipv6_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for m in _IPV6_CANDIDATE.finditer(text):
        tok = m.group(0).strip(".")
        if tok.count(":") < 2:
            continue
        try:
            if isinstance(ipaddress.ip_address(tok), ipaddress.IPv6Address):
                spans.append(m.span())
        except ValueError:
            continue
    return spans


def find_codes(text: str) -> list[str]:
    """The codes in `text`, in order, without repeats."""
    if not isinstance(text, str) or not text:
        return []
    keywords = [m.span() for m in _KEYWORD.finditer(text)]
    if not keywords:
        return []
    ip6 = _ipv6_spans(text)
    found: list[str] = []
    for match in _CODE.finditer(text):
        raw = match.group(1)
        if _YEAR.match(raw):
            continue
        start, end = match.span(1)
        if any(i_start <= start and end <= i_end for i_start, i_end in ip6):
            continue
        if not any(k_start - CONTEXT <= end and start <= k_end + CONTEXT for k_start, k_end in keywords):
            continue
        code = raw.replace(" ", "").replace("-", "") if re.fullmatch(r"[0-9]{3}[- ][0-9]{3}", raw) else raw
        if code not in found:
            found.append(code)
    return found


def find_links(text: str) -> tuple[list[str], int]:
    """(allowlisted links in a message that talks about verifying, how many
    other links were withheld)."""
    if not isinstance(text, str) or not text:
        return [], 0
    from ..guard import gate, links

    found = links.find_links(text)
    if not found:
        return [], 0
    if not _KEYWORD.search(text):
        return [], len(found)
    allow = gate.allowlist()
    kept: list[str] = []
    withheld = 0
    for link in found:
        if links.judge_link(link, allow) is None:
            if link.raw not in kept:
                kept.append(link.raw)
        else:
            withheld += 1
    return kept, withheld


def extract(text: str) -> dict[str, Any]:
    kept, withheld = find_links(text)
    return {"codes": find_codes(text), "links": kept, "withheld_links": withheld}
