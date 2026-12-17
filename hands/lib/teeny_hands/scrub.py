"""One line of text, safe to keep and to publish: no URL (and so no query
string), no address, nothing that looks like a key, and not too long.
bin/health scrubs the errors it quotes with it; hands/moltbook material
scrubs Teeny's receipts."""

from __future__ import annotations

import re

MAX_CHARS = 300

_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.IGNORECASE)
#: A bare link with no scheme ("www.example.com/secret", "//example.com/x",
#: "discord.gg/abcdef", "example.com?x=1"): _URL takes a link with a scheme,
#: but a bare host left a scrubbed line verbatim, path and all. There is no
#: fixed suffix list: a dotted host whose last label is an alphabetic
#: suffix of two or more letters (or a punycode label), or a dotted-quad
#: IP host, is a link when it carries a port, a path, a query or a
#: fragment, or password userinfo ("user:pass@example.com/path") -- so
#: "example.ai/secret" and "192.0.2.1:8080/secret" go whole, while a bare
#: host alone ("example.com"), a dotted filename ("file.txt", "node.js",
#: "main.py/src": a common filename extension as the last label reads as
#: a file, not a host, unless www, // or userinfo says otherwise), a
#: version ("version 1.2.3") and prose stay. A host may carry its root
#: dot ("example.com./secret", "example.com.:8080/x"): that dot is the
#: host's, taken only before a port, path, query or fragment, so a sentence
#: dot after a bare host ("www.example.com.") stays the sentence's, as do
#: sentence punctuation and closing brackets or quotes after the link.
_HOST_LABEL = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
_FILE_EXT = (r"(?:py|js|mjs|cjs|ts|tsx|jsx|txt|md|rst|json|jsonl|html|htm|"
             r"css|scss|png|jpg|jpeg|gif|svg|webp|ico|pdf|zip|tar|gz|bz2|"
             r"xz|rs|go|java|class|rb|php|sh|bash|zsh|yml|yaml|toml|ini|"
             r"cfg|conf|xml|csv|tsv|log|mp3|mp4|wav|mov|avi|mkv|doc|docx|"
             r"xls|xlsx|ppt|pptx|cpp|cxx|hpp|cs|swift|kt|scala|pl|pm|lua|"
             r"sql|db|sqlite|bin|exe|dll|so|dylib)")
_ANY_DOTTED_HOST = rf"(?:{_HOST_LABEL}\.)+(?:[a-z]{{2,}}|xn--[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)"
_DOTTED_HOST = rf"(?:{_HOST_LABEL}\.)+(?!{_FILE_EXT}(?![a-z0-9-]))(?:[a-z]{{2,}}|xn--[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)"
_IP_HOST = r"\d{1,3}(?:\.\d{1,3}){3}"
_ROOT_DOT = r"(?:\.(?=:\d|[/?#]))?"
_TAIL = r"[/?#][^\s<>]*"
#: What makes a bare host a link: a port (path/query/fragment optional)
#: or a path, query or fragment (port optional).
_TRIGGER = rf"(?:(?::\d+(?:{_TAIL}|(?![0-9A-Za-z])))|{_TAIL})"
_BARE_URL = re.compile(
    r"(?<![\w@./-])(?:"
    rf"(?:[^\s/@:<>]+(?::[^\s/@<>]*)?@)?(?:www\.|//)(?:{_HOST_LABEL}\.)+{_HOST_LABEL}{_ROOT_DOT}(?::\d+(?:{_TAIL}|(?![0-9A-Za-z]))|{_TAIL})?"
    rf"|[^\s/@:<>]+:[^\s/@<>]+@(?:{_ANY_DOTTED_HOST}|{_IP_HOST}){_ROOT_DOT}{_TRIGGER}?"
    rf"|[^\s/@:<>]+@(?:{_ANY_DOTTED_HOST}|{_IP_HOST}){_ROOT_DOT}{_TRIGGER}"
    rf"|{_DOTTED_HOST}{_ROOT_DOT}{_TRIGGER}"
    # An IP host with a port alone is already one [host] below; it is a
    # link here only when a path, query or fragment follows.
    rf"|(?:[^\s/@:<>]+@)?{_IP_HOST}{_ROOT_DOT}(?::\d+)?{_TAIL}"
    r")",
    re.IGNORECASE,
)


def _bare_url(match: re.Match[str]) -> str:
    text = match.group(0)
    kept = text.rstrip(".,!?;:)\]}'\"")
    return "[url]" + text[len(kept):]

_HOST = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b")
#: An email is an address too; chan/reads already took these out locally,
#: but every other scrub consumer (moltbook material, bin/health) left
#: them standing.
_EMAIL = re.compile(r"\b[\w.%+-]+@[\w.-]+\.[^\W\d_]{2,}\b")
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


def scrub(text: str, max_chars: int = MAX_CHARS) -> str:
    line = " ".join(str(text).split())
    line = _URL.sub("[url]", line)
    # Bare links before addresses: an address inside a bare link's query
    # ("example.com/?email=a@b.com") goes with the link as one [url],
    # while a plain address carries no port/path/query/fragment, so it
    # still falls through to _EMAIL.
    line = _BARE_URL.sub(_bare_url, line)
    line = _EMAIL.sub("[address]", line)
    line = _IPV6_QUAD.sub("[host]", line)
    line = _IPV6.sub("[host]", line)
    line = _HOST.sub("[host]", line)
    line = _KEYISH.sub("[redacted]", line)
    return line if len(line) <= max_chars else line[:max_chars].rstrip() + "..."
