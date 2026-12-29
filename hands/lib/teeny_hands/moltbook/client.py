"""Where Moltbook's API is, and the names that may reach a path.

Moltbook's own warning: always https://www.moltbook.com. The bare domain
redirects to www and the redirect drops (or, followed naively, replays) the
Authorization header. So the base is refused if it names the bare domain, and
the transport (`teeny_hands.rest`) never follows a redirect at all.
"""

from __future__ import annotations

import re
import urllib.parse

from .. import hand
from ..rest import RestApi

#: `MOLTBOOK_API_BASE` moves it (the tests' fake).
API_BASE = "https://www.moltbook.com/api/v1"
_LOCAL = ("127.0.0.1", "localhost", "::1")

_AGENT = re.compile(r"\A[A-Za-z0-9_-]{1,40}\Z")
_SUBMOLT = re.compile(r"\A[a-z0-9][a-z0-9_-]{1,29}\Z")
_ID = re.compile(r"\A[A-Za-z0-9_-]{1,100}\Z")


def base() -> str:
    value = hand.setting("MOLTBOOK_API_BASE", API_BASE) or API_BASE
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value) or "?" in value or "#" in value:
        raise hand.HandError("MOLTBOOK_API_BASE must be https")
    try:
        parts = urllib.parse.urlsplit(value)
        _ = parts.port
    except ValueError:
        raise hand.HandError("MOLTBOOK_API_BASE must be https") from None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if host.rstrip(".") == "moltbook.com":
        raise hand.HandError("MOLTBOOK_API_BASE must be https://www.moltbook.com: the bare domain redirects and drops the key")
    if parts.username is not None or parts.password is not None:
        raise hand.HandError("MOLTBOOK_API_BASE must be https")
    if not ((scheme == "https" and host) or (scheme == "http" and host in _LOCAL)):
        raise hand.HandError("MOLTBOOK_API_BASE must be https")
    return value


def api(auth: bool = True) -> RestApi:
    """The client secrets/teeny.env describes. `auth` False needs no key
    (registration is the one call made without one)."""
    return RestApi("Moltbook", base(), hand.require("MOLTBOOK_API_KEY") if auth else None, "teeny-hands-moltbook")


def agent_name(value: object, what: str = "name") -> str:
    if not isinstance(value, str):
        raise hand.HandError(f'"{what}" must be a Moltbook agent name (letters, digits, _ and -)')
    cleaned = value.strip()
    if cleaned[:2].lower() == "u/":
        cleaned = cleaned[2:]
    if not _AGENT.fullmatch(cleaned):
        raise hand.HandError(f'"{what}" must be a Moltbook agent name (letters, digits, _ and -)')
    return cleaned


def submolt_name(value: object, what: str = "submolt") -> str:
    if not isinstance(value, str):
        raise hand.HandError(f'"{what}" must be a submolt name')
    name = value.strip().lower().removeprefix("m/")
    if not _SUBMOLT.fullmatch(name):
        raise hand.HandError(f'"{what}" must be a submolt name (2-30 lowercase letters, digits, _ and -)')
    return name


def object_id(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise hand.HandError(f'"{what}" must be a Moltbook id')
    cleaned = value.strip()
    if not _ID.fullmatch(cleaned):
        raise hand.HandError(f'"{what}" must be a Moltbook id')
    return cleaned
