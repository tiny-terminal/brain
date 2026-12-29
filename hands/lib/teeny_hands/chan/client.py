"""Where 4chan's read-only API is, which boards Teeny may read, and the pace.

The API (https://a.4cdn.org) serves boards, catalogs and threads as JSON. It
takes no key, so every call is made with `auth=False`; the transport
(`teeny_hands.rest`) never follows a redirect or names a URL in an error.
4chan's API rules ask for at most one request a second: `pace` keeps a
process to that (`CHAN_MIN_INTERVAL_MS`), and the read cache keeps most calls
from being made at all.

Only the boards in SAFE_BOARDS are ever read. `CHAN_BOARDS` narrows the
default set; it can never add a board outside SAFE_BOARDS. /pol/, /b/,
/r9k/ and the adult boards are not in it and cannot be put in it.
"""

from __future__ import annotations

import ipaddress
import math
import re
import time
import unicodedata
import urllib.parse

from .. import hand
from ..rest import RestApi

#: `CHAN_API_BASE` moves it (the tests' fake).
API_BASE = "https://a.4cdn.org"
#: Where a person reads a thread.
THREAD_PAGE = "https://boards.4chan.org/{board}/thread/{no}"
_LOCAL = ("127.0.0.1", "localhost", "::1")

#: Every board Teeny may read, with what it is for. Worksafe, and the strange
#: ideas live here: /x/ is paranormal and conspiracies, the rest are the
#: hobby boards where people theorise about their own corner.
SAFE_BOARDS: dict[str, str] = {
    "x": "paranormal, conspiracies, the unexplained",
    "lit": "books and writing",
    "sci": "science and maths",
    "his": "history and humanities",
    "tv": "film and television",
    "g": "technology",
    "biz": "business and finance",
    "ck": "food and cooking",
    "diy": "do it yourself",
    "out": "the outdoors",
    "an": "animals and nature",
    "mu": "music",
    "tg": "tabletop games",
    "co": "comics and cartoons",
    "v": "video games",
}
#: Read when CHAN_BOARDS is unset: the boards most likely to hold a premise.
#: /his/ is readable but not a default: on 2026-11-20 its liveliest threads
#: were arguments about race and religion, which no bit of Teeny's touches.
DEFAULT_BOARDS = ("x", "lit", "sci", "tv", "g", "diy")

_BOARD = re.compile(r"\A[a-z0-9]{1,6}\Z")
_ASCII_DIGITS = re.compile(r"\A[1-9][0-9]*\Z")
_DNS_LABEL = re.compile(r"\A[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")
_NUMERIC_IPV4_PART = re.compile(r"\A(?:[0-9]+|0x[0-9a-f]+)\Z")
_PORT_DIGITS = re.compile(r"\A[1-9][0-9]{0,4}\Z")
_MAX_NO = 10**12
_last_request: list[float | None] = [None]


def _invalid_url_char(ch: str) -> bool:
    code = ord(ch)
    return (
        ch.isspace()
        or code < 32
        or 0x7F <= code <= 0x9F
        or 0xD800 <= code <= 0xDFFF
        or ch in ("?", "#", ";", "\\")
    )


def _has_non_hspace_control(text: str) -> bool:
    for ch in text:
        if ch in (" ", "\t"):
            continue
        code = ord(ch)
        if ch.isspace() or code < 32 or 0x7F <= code <= 0x9F or 0xD800 <= code <= 0xDFFF or ch == "\ufeff":
            return True
    return False


_INVISIBLE_FILLERS = frozenset(
    {"\u115f", "\u1160", "\u17b4", "\u17b5", "\u180e", "\u2800", "\u3164", "\uffa0"}
)


def _has_invisible_filler(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if (
            ch in _INVISIBLE_FILLERS
            or 0xFE00 <= code <= 0xFE0F
            or 0xE0100 <= code <= 0xE01EF
            or unicodedata.category(ch) == "Cf"
        ):
            return True
    return False


def _is_local_host(host: str) -> bool:
    if host in _LOCAL:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _allowed_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return addr.is_loopback or (
        addr.is_global
        and not addr.is_private
        and not addr.is_link_local
        and not addr.is_multicast
        and not addr.is_reserved
        and not addr.is_unspecified
    )


def _valid_host(host: str, hostport: str) -> bool:
    if not host or "%" in host or "%" in hostport:
        return False
    if hostport.startswith("["):
        try:
            addr = ipaddress.ip_address(host)
            return isinstance(addr, ipaddress.IPv6Address) and _allowed_ip(addr)
        except ValueError:
            return False
    try:
        addr = ipaddress.ip_address(host)
        return isinstance(addr, ipaddress.IPv4Address) and _allowed_ip(addr)
    except ValueError:
        pass
    if len(host) > 253 or not host.isascii():
        return False
    labels = host.split(".")
    if labels[-1].isdigit() or all(bool(_NUMERIC_IPV4_PART.fullmatch(label)) for label in labels):
        return False
    return all(bool(_DNS_LABEL.fullmatch(label)) for label in labels)


def _valid_port_syntax(hostport: str) -> bool:
    if hostport.startswith("["):
        end = hostport.find("]")
        if end == -1:
            return False
        rest = hostport[end + 1 :]
        if not rest:
            return True
        if not rest.startswith(":"):
            return False
        port_text = rest[1:]
    elif ":" in hostport:
        if hostport.count(":") > 1:
            return False
        _, port_text = hostport.split(":", 1)
    else:
        return True
    return bool(_PORT_DIGITS.fullmatch(port_text)) and 1 <= int(port_text) <= 65535


def _base() -> str:
    value = hand.setting("CHAN_API_BASE", API_BASE) or API_BASE
    if not isinstance(value, str) or any(_invalid_url_char(ch) for ch in value):
        raise hand.HandError("CHAN_API_BASE must be https without query or fragment")
    try:
        parts = urllib.parse.urlsplit(value)
        port = parts.port
    except ValueError as exc:
        raise hand.HandError(f"CHAN_API_BASE is not a valid URL: {exc}") from None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if parts.username is not None or parts.password is not None:
        raise hand.HandError("CHAN_API_BASE must be https without credentials")
    hostport = parts.netloc.rsplit("@", 1)[-1]
    if (
        hostport.endswith(":")
        or port == 0
        or not _valid_port_syntax(hostport)
        or not _valid_host(host, hostport)
        or "//" in parts.path
        or any(urllib.parse.unquote(seg) in (".", "..") for seg in parts.path.split("/"))
    ):
        raise hand.HandError("CHAN_API_BASE is not a valid URL")
    if not ((scheme == "https" and host) or (scheme == "http" and _is_local_host(host))) or parts.query or parts.fragment:
        raise hand.HandError("CHAN_API_BASE must be https without query or fragment")
    return value.rstrip("/")


def api() -> RestApi:
    return RestApi("4chan", _base(), None, "teeny-hands-chan")


def pace() -> None:
    """Waits until CHAN_MIN_INTERVAL_MS (1100 ms) have passed since this
    process's last request to 4chan."""
    gap = float(hand.number("CHAN_MIN_INTERVAL_MS", 1100, 0, 10_000)) / 1000
    now = time.monotonic()
    last = _last_request[0]
    if not isinstance(last, bool) and isinstance(last, (int, float)) and math.isfinite(last) and now >= last:
        wait = last + gap - now
        if wait > 0:
            time.sleep(wait)
    _last_request[0] = time.monotonic()


def _trim_board_slashes(raw: str) -> str:
    return raw.strip(" \t").removeprefix("/").removesuffix("/").lower()


def board(value: object, what: str = "BOARD") -> str:
    """A board Teeny may read, without slashes: "/x/" is "x"."""
    if not isinstance(value, str) or len(value) > 256 or _has_non_hspace_control(value) or _has_invisible_filler(value):
        raise hand.HandError(f'"{what}" must be a 4chan board, like x or lit')
    name = _trim_board_slashes(value)
    if not _BOARD.fullmatch(name):
        raise hand.HandError(f'"{what}" must be a 4chan board, like x or lit')
    if name not in SAFE_BOARDS:
        raise hand.HandError(f"/{name}/ is not a board Teeny reads (one of {', '.join(sorted(SAFE_BOARDS))})")
    return name


def boards(value: str | None = None) -> list[str]:
    """The boards to read: VALUE (comma-separated), else CHAN_BOARDS, else
    DEFAULT_BOARDS. A board outside SAFE_BOARDS in CHAN_BOARDS is skipped;
    one named in VALUE is an error."""
    if value is not None:
        if not isinstance(value, str) or len(value) > 256 or _has_non_hspace_control(value) or _has_invisible_filler(value):
            raise hand.HandError('"BOARDS" must name a board Teeny reads, like x or lit')
        names = list(dict.fromkeys(board(v) for v in value.split(",") if v.strip(" \t")))
        if not names:
            raise hand.HandError('"BOARDS" must name a board Teeny reads, like x or lit')
        return names
    configured = hand.setting("CHAN_BOARDS")
    if isinstance(configured, str) and configured:
        cleaned_entries: list[str] = []
        for raw_entry in configured.split(","):
            trimmed = raw_entry.strip(" \t\r\n")
            if not trimmed or _has_non_hspace_control(trimmed):
                continue
            cleaned_entries.append(_trim_board_slashes(trimmed))
        kept = [n for n in dict.fromkeys(cleaned_entries) if n in SAFE_BOARDS]
        if kept:
            return kept
    return list(DEFAULT_BOARDS)


def thread_no(value: object, what: str = "NO") -> int:
    if isinstance(value, bool):
        raise hand.HandError(f'"{what}" must be a 4chan thread number')
    if isinstance(value, int):
        number = value
    elif isinstance(value, str):
        if _has_non_hspace_control(value):
            raise hand.HandError(f'"{what}" must be a 4chan thread number')
        raw = value.strip(" \t")
        if not _ASCII_DIGITS.fullmatch(raw) or len(raw) > 12:
            raise hand.HandError(f'"{what}" must be a 4chan thread number')
        number = int(raw)
    else:
        raise hand.HandError(f'"{what}" must be a 4chan thread number')
    if not 0 < number < _MAX_NO:
        raise hand.HandError(f'"{what}" must be a 4chan thread number')
    return number
