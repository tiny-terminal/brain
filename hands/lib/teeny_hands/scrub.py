"""One line of text, safe to keep and to publish: no URL (and so no query
string), no address, nothing that looks like a key, and not too long.
bin/health scrubs the errors it quotes with it; hands/moltbook material
scrubs Teeny's receipts."""

from __future__ import annotations

import re

MAX_CHARS = 300

_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
# Whitespace-class C0/C1 controls other than standard text delimiters (\t, \n, \r)
# would otherwise break \S+ inside URLs and expose query tails.
_URL_CTRL_BREAK = re.compile(r"[\x0b\x0c\x1c-\x1f\x85]")
_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.IGNORECASE)
_HOST = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b")
#: An email is an address too; chan/reads already took these out locally,
#: but every other scrub consumer (moltbook material, bin/health) left
#: them standing.
_EMAIL = re.compile(r"\b[\w.%+-]+@[\w.-]+\.[^\W\d_]{2,}\b")
_EMAIL_MARKED = re.compile(
    r"\b[\w.%+-](?:\x01*[\w.%+-])*@[\w.-](?:\x01*[\w.-])*\.[^\W\d_](?:\x01*[^\W\d_])+\b"
)
#: An IPv6 literal: full form is eight hex groups; the compressed form
#: must hold "::" with hex on at least one side, so a clock time
#: (12:34:56) or a scope separator (std::vector) never matches.
_IPV6 = re.compile(r"\b(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}\b"
                   r"|\b(?:[0-9A-Fa-f]{1,4}:)*[0-9A-Fa-f]{1,4}::(?:[0-9A-Fa-f]{1,4}:)*[0-9A-Fa-f]{0,4}(?![0-9A-Za-z])"
                   r"|(?<![0-9A-Za-z_])::[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4})*\b")
#: An IPv6 literal that ends in a dotted quad (::ffff:192.0.2.1,
#: 2001:db8::192.0.2.1, or six groups then the quad). It goes first and
#: whole: left to _IPV6, the hex-looking first octet ("192") is taken as
#: the last group and the rest of the quad (".0.2.1") leaks.
_IPV6_QUAD = re.compile(r"(?<![0-9A-Za-z_:])(?:(?:[0-9A-Fa-f]{1,4}:){6}"
                        r"|(?:[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4})*)?::(?:[0-9A-Fa-f]{1,4}:)*)"
                        r"(?:\d{1,3}\.){3}\d{1,3}(?!\d|\.\d)")
_KEYISH = re.compile(r"\b(?:sk|pk|ghp|gho|github_pat|xox[a-z]?|AKIA)[-_A-Za-z0-9]{6,}|[A-Za-z0-9_-]{32,}")
_KEYISH_MARKED = re.compile(
    r"\b(?:sk|pk|ghp|gho|github_pat|xox[a-z]?|AKIA)(?:\x01*[-_A-Za-z0-9]){6,}"
    r"|[A-Za-z0-9_-](?:\x01*[A-Za-z0-9_-]){31,}"
)


def _redact(text: str, *, allow_ansi_markers: bool = False) -> str:
    text = _URL.sub("[url]", text)
    email_pattern = _EMAIL_MARKED if allow_ansi_markers else _EMAIL
    text = email_pattern.sub("[address]", text)
    text = _IPV6_QUAD.sub("[host]", text)
    text = _IPV6.sub("[host]", text)
    text = _HOST.sub("[host]", text)
    key_pattern = _KEYISH_MARKED if allow_ansi_markers else _KEYISH
    text = key_pattern.sub("[redacted]", text)
    return text


def scrub(text: str, max_chars: int = MAX_CHARS) -> str:
    if isinstance(max_chars, bool) or not isinstance(max_chars, int):
        raise TypeError("max_chars must be an integer")
    cleaned = str(text).encode("utf-8", "replace").decode("utf-8")
    # Replace CSI sequences with a non-word, non-whitespace marker (\x01) and
    # non-delimiter whitespace controls (e.g. U+0085, \x0b, \x0c) with \x02
    # so leading word boundaries survive while URLs, emails, and long keys with
    # embedded escapes redact whole.
    marked = _ANSI.sub("\x01", cleaned)
    marked = _URL_CTRL_BREAK.sub("\x02", marked)
    marked = _redact(marked, allow_ansi_markers=True)
    collapsed = marked.replace("\x01", "")
    collapsed = _redact(collapsed)
    collapsed = _CTRL.sub(" ", collapsed)
    line = " ".join(collapsed.split())
    line = _redact(line)
    if max_chars <= 0:
        return "..." if line else ""
    return line if len(line) <= max_chars else line[:max_chars].rstrip() + "..."
