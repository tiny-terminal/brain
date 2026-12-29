"""Telegram's Bot API, through the hands' REST client.

The token is part of every URL Telegram takes (`/bot<token>/<method>`), so
it lives only here: `RestApi` never names a URL in an error, and nothing
else in the hands builds one. Every method is a POST with a JSON body.
"""

from __future__ import annotations

import math
import re
import urllib.parse
from typing import Any, Mapping

from .. import hand
from ..rest import RestApi, RestError

DEFAULT_BASE = "https://api.telegram.org"
_LOCAL = ("127.0.0.1", "localhost", "::1")
_METHOD = re.compile(r"\A[A-Za-z][A-Za-z0-9_]{0,63}\Z")
_INT_ID = re.compile(r"\A-?[0-9]{1,20}\Z")


def _validate_base(base: str) -> str:
    if not isinstance(base, str):
        raise hand.HandError("TELEGRAM_API_BASE must be https")
    value = base.strip().rstrip("/")
    try:
        parts = urllib.parse.urlsplit(value)
    except ValueError:
        raise hand.HandError("TELEGRAM_API_BASE must be https") from None
    host = (parts.hostname or "").lower()
    ok_scheme = parts.scheme == "https" or (parts.scheme == "http" and host in _LOCAL)
    if (
        not ok_scheme
        or not host
        or parts.username is not None
        or parts.password is not None
        or "?" in value
        or "#" in value
        or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)
    ):
        raise hand.HandError("TELEGRAM_API_BASE must be https")
    return value


def _parse_ids(raw: str) -> set[int]:
    out = set()
    for part in raw.split(","):
        part = part.strip()
        if _INT_ID.match(part):
            out.add(int(part))
    return out


class Bot:
    def __init__(self, token: str, base: str | None = None) -> None:
        if not isinstance(token, str) or not token or any(ch.isspace() or ch in "/?#" for ch in token):
            raise hand.HandError("TELEGRAM_BOT_TOKEN is not a valid bot token")
        self._token = token
        resolved_base = DEFAULT_BASE if base is None or base == "" else _validate_base(base)
        self._api = RestApi("Telegram", resolved_base, None, "teeny-hands/telegram")

    def __repr__(self) -> str:
        return "Bot(telegram)"

    def call(self, method: str, **params: Any) -> Any:
        """One method; Telegram's `result`. A refusal from Telegram
        (`ok: false`) is a RestError with its description, never the URL."""
        if not isinstance(method, str) or not _METHOD.match(method):
            raise hand.HandError("Telegram method must be an identifier")
        try:
            got = self._api.call("POST", f"/bot{self._token}/{method}", body=params, auth=False)
        except RestError as error:
            body = error.body if isinstance(error.body, Mapping) else {}
            raise RestError(f"Telegram refused {method}: {str(body.get('description') or error)[:200]}",
                            error.status, _retry(body), body) from None
        if not isinstance(got, Mapping) or not got.get("ok"):
            raise RestError(f"Telegram refused {method}")
        return got.get("result")


def _retry(body: Mapping[str, Any]) -> float | None:
    params = body.get("parameters")
    if isinstance(params, Mapping):
        raw = params.get("retry_after")
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            seconds = float(raw)
            if math.isfinite(seconds) and seconds >= 0:
                return seconds
    return None


def bot() -> Bot:
    return Bot(hand.require("TELEGRAM_BOT_TOKEN"), hand.setting("TELEGRAM_API_BASE"))


def owners() -> set[int]:
    """The people Teeny's makers speak to it as (TELEGRAM_OWNERS: user ids,
    comma separated). Their DMs always reach the mind, even at night."""
    return _parse_ids(hand.setting("TELEGRAM_OWNERS") or "")


def open_dms() -> bool:
    """Whether a stranger's DM reaches the mind (TELEGRAM_OPEN_DMS, off)."""
    return hand.flag("TELEGRAM_OPEN_DMS", False)


def groups_on() -> bool:
    """Whether Teeny reads and writes in groups at all (TELEGRAM_GROUPS, off).
    Off, Telegram is DMs only: a group's messages never reach the mind and
    nothing is sent to a group, whatever TELEGRAM_CHATS says."""
    return hand.flag("TELEGRAM_GROUPS", False)


def allowed_chats() -> set[int] | None:
    """The groups Teeny takes part in (TELEGRAM_CHATS: chat ids). Unset: every
    group it was added to; someone had to add it."""
    raw = (hand.setting("TELEGRAM_CHATS") or "").strip()
    if not raw or raw == "*":
        return None
    return _parse_ids(raw)


def name_of(user: Mapping[str, Any] | None) -> str:
    if not isinstance(user, Mapping):
        return "someone"
    if user.get("username"):
        return "@" + str(user["username"])
    return " ".join(str(user.get(k)) for k in ("first_name", "last_name") if user.get(k)) or f"user {user.get('id')}"
