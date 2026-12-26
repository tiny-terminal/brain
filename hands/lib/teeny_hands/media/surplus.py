"""Surplus Intelligence (api.surplusintelligence.ai), the marketplace the
image and video hands buy from with SURPLUS_API_KEY.

Like hands/lib/teeny_hands/rest.py, nothing that leaves here names a URL, a
header or the key: an error says the status and Surplus's own short message.
Two differences: generations take longer than rest.py's 30 s, and a finished
video's artifact URL answers a redirect to short-lived storage, which is
followed here once, without the key (the key never goes to another host).
"""

from __future__ import annotations

import http.client
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

from .. import hand

BASE = "https://api.surplusintelligence.ai"
AGENT = "teeny-hands/1 (+https://github.com/tiny-terminal/brain)"
_MESSAGE_CHARS = 200
_SURROGATE = re.compile(r"[\ud800-\udfff]")
_BAD_URL_CHARS = re.compile(r"[\x00-\x20\x7f]")
_SQLITE_I64_MAX = (1 << 63) - 1


def _scrub(value: Any) -> Any:
    if isinstance(value, str):
        return _SURROGATE.sub("\ufffd", value)
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    if isinstance(value, tuple):
        return [_scrub(v) for v in value]
    if isinstance(value, dict):
        return {(_scrub(k) if isinstance(k, str) else k): _scrub(v) for k, v in value.items()}
    return value


def _check_timeout(timeout: float) -> float:
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise SurplusError("invalid Surplus timeout")
    return float(timeout)


def _check_limit(limit: int) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise SurplusError("invalid Surplus byte limit")
    return limit


class SurplusError(hand.HandError):
    def __init__(self, message: str, status: int | None = None, body: Any = None,
                 cost_micro: int | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.body = body
        #: What Surplus billed for the call when it said so before failing.
        self.cost_micro = cost_micro


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # noqa: D401 - urllib's hook
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _message(raw: bytes) -> tuple[str | None, Any]:
    try:
        parsed = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None, None
    error = parsed.get("error") if isinstance(parsed, dict) else None
    if isinstance(error, dict):
        error = error.get("message") or error.get("code") or error.get("type")
    if isinstance(error, str):
        return _SURROGATE.sub("\ufffd", error).split(" Unusual bug?")[0][:_MESSAGE_CHARS], _scrub(parsed)
    return None, _scrub(parsed)


class Surplus:
    def __init__(self, key: str | None = None, base: str | None = None) -> None:
        self._key = key if key is not None else hand.setting("SURPLUS_API_KEY")
        self._base = (base or hand.setting("SURPLUS_BASE_URL") or BASE).rstrip("/")

    def __repr__(self) -> str:
        return "Surplus()"

    def _request(self, method: str, path: str, body: Any = None, timeout: float = 60.0, headers: dict | None = None):
        timeout = _check_timeout(timeout)
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("//") or _BAD_URL_CHARS.search(path):
            raise SurplusError("invalid Surplus request path")
        if not self._key:
            raise hand.HandError("SURPLUS_API_KEY is not set in secrets/teeny.env")
        all_headers = {"accept": "application/json", "user-agent": AGENT, "authorization": f"Bearer {self._key}"}
        all_headers.update(headers or {})
        data = None
        if body is not None:
            try:
                data = json.dumps(_scrub(body), allow_nan=False).encode("utf-8")
            except (TypeError, ValueError):
                raise SurplusError("Surplus request body is not valid JSON") from None
            all_headers["content-type"] = "application/json"
        return urllib.request.Request(self._base + path, data=data, headers=all_headers, method=method), timeout

    def call(self, method: str, path: str, body: Any = None, timeout: float = 60.0, headers: dict | None = None) -> Any:
        request, timeout = self._request(method, path, body, timeout, headers)
        try:
            with _OPENER.open(request, timeout=timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read()
            except OSError:
                raw = b""
            message, parsed = _message(raw)
            raise SurplusError(
                f"Surplus answered {exc.code}: {message}" if message else f"Surplus answered {exc.code}", exc.code, parsed
            ) from None
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as exc:
            raise SurplusError(f"could not reach Surplus ({type(getattr(exc, 'reason', exc)).__name__})") from None
        if not raw:
            return {}
        try:
            return _scrub(json.loads(raw))
        except ValueError:
            raise SurplusError("Surplus sent something unreadable") from None

    def send(self, path: str, body: Any = None, limit: int = 32 * 1024 * 1024, timeout: float = 120.0,
             fields: dict[str, str] | None = None, file: tuple[str, bytes, str] | None = None) -> tuple[bytes, int | None]:
        """One POST whose answer may be bytes (the Provider Market's audio
        routes answer an mp3, not JSON): the body as it came, at most `limit`
        bytes, and what Surplus billed for it (its x-si-buyer-cost-micro
        header, None when absent). `fields` and `file` (name, bytes, type)
        make it a multipart upload instead of a JSON body."""
        limit = _check_limit(limit)
        if fields is not None or file is not None:
            request, timeout = self._request("POST", path, None, timeout, {"accept": "*/*"})
            boundary = "teeny" + uuid.uuid4().hex
            request.data = _multipart(boundary, fields or {}, file)
            request.add_header("content-type", f"multipart/form-data; boundary={boundary}")
        else:
            request, timeout = self._request("POST", path, body, timeout, {"accept": "*/*"})
        cost: str | None = None
        try:
            with _OPENER.open(request, timeout=timeout) as response:
                cost = response.headers.get("x-si-buyer-cost-micro")
                data = _whole(response, limit)
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read()
            except OSError:
                raw = b""
            message, parsed = _message(raw)
            raise SurplusError(
                f"Surplus answered {exc.code}: {message}" if message else f"Surplus answered {exc.code}", exc.code, parsed,
                _billed(exc.headers.get("x-si-buyer-cost-micro") if exc.headers else None),
            ) from None
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as exc:
            raise SurplusError(f"could not reach Surplus ({type(getattr(exc, 'reason', exc)).__name__})",
                               cost_micro=_billed(cost)) from None
        billed = _billed(cost)
        if len(data) > limit:
            raise SurplusError(f"the answer is over {limit // (1024 * 1024)} MB", cost_micro=billed)
        return data, billed

    def download(self, path_or_url: str, limit: int, timeout: float = 120.0) -> bytes:
        """An artifact: on Surplus's host with the key; a redirect it answers
        is followed once, to wherever it points, without the key."""
        limit = _check_limit(limit)
        timeout = _check_timeout(timeout)
        if not isinstance(path_or_url, str) or not path_or_url or _BAD_URL_CHARS.search(path_or_url):
            raise SurplusError("invalid Surplus download URL")
        parsed = urllib.parse.urlparse(path_or_url)
        own = urllib.parse.urlparse(self._base)
        if parsed.scheme or parsed.netloc:
            if parsed.netloc == own.netloc and parsed.scheme == own.scheme:
                path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
            else:
                if parsed.scheme != "https" or not parsed.netloc:
                    raise SurplusError("Surplus download URL is not https")
                return _fetch(urllib.request.Request(path_or_url, headers={"user-agent": AGENT}), limit, timeout)
        else:
            path = path_or_url
        request, timeout = self._request("GET", path, None, timeout, {"accept": "*/*"})
        try:
            return _fetch(request, limit, timeout)
        except _Redirect as moved:
            target = urllib.parse.urlparse(moved.location)
            if target.scheme != "https" or not target.netloc or _BAD_URL_CHARS.search(moved.location):
                raise SurplusError("Surplus redirected the download somewhere that is not https") from None
            return _fetch(urllib.request.Request(moved.location, headers={"user-agent": AGENT}), limit, timeout)


def _billed(header: str | None) -> int | None:
    if not isinstance(header, str):
        return None
    text = header.strip()
    if not text or not text.isascii() or not text.isdigit():
        return None
    value = int(text)
    return value if 0 <= value <= _SQLITE_I64_MAX else None


def _safe_header_token(value: str) -> str:
    clean = _SURROGATE.sub("\ufffd", str(value))
    return clean.replace("\r", "").replace("\n", "").replace("\x00", "").replace('"', "%22")


def _multipart(boundary: str, fields: dict[str, str], file: tuple[str, bytes, str] | None) -> bytes:
    parts: list[bytes] = []
    for name, value in fields.items():
        safe_name = _safe_header_token(name)
        safe_val = _SURROGATE.sub("\ufffd", str(value))
        parts.append(
            f'--{boundary}\r\ncontent-disposition: form-data; name="{safe_name}"\r\n\r\n{safe_val}\r\n'.encode("utf-8")
        )
    if file is not None:
        name, data, kind = file
        safe_file = _safe_header_token(name)
        safe_kind = _safe_header_token(kind)
        parts.append(f'--{boundary}\r\ncontent-disposition: form-data; name="file"; filename="{safe_file}"\r\n'
                     f"content-type: {safe_kind}\r\n\r\n".encode("utf-8") + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts)


class _Redirect(Exception):
    def __init__(self, location: str) -> None:
        super().__init__("redirect")
        self.location = location

def _whole(response, limit: int) -> bytes:
    """Up to limit + 1 bytes of the answer, refusing one the connection cut
    short of its Content-Length: a bounded read returns what came rather than
    raising, so a truncated picture or track would pass as whole."""
    data = response.read(limit + 1)
    expected = response.headers.get("content-length")
    if expected and expected.isascii() and expected.isdigit() and len(data) <= limit and len(data) < int(expected):
        raise http.client.IncompleteRead(data, int(expected) - len(data))
    return data



def _fetch(request: urllib.request.Request, limit: int, timeout: float) -> bytes:
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            data = _whole(response, limit)
    except urllib.error.HTTPError as exc:
        if 300 <= exc.code < 400 and exc.headers.get("location"):
            raise _Redirect(exc.headers["location"]) from None
        raise SurplusError(f"the download answered {exc.code}", exc.code) from None
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as exc:
        raise SurplusError(f"could not download ({type(getattr(exc, 'reason', exc)).__name__})") from None
    if len(data) > limit:
        raise SurplusError(f"the download is over {limit // (1024 * 1024)} MB")
    return data
