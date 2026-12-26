"""The `reel` service over HTTP: MoneyPrinterTurbo behind Teeny's own front
(deploy/reel/serve.py), on the compose network at REEL_URL.

These calls, and the front answers 403 to anything else:

  POST   /teeny/v1/reels                        a job; its task id
  GET    /api/v1/tasks/{id}                     the task's state
  GET    /api/v1/download/{id}/final-1.mp4      the render
  DELETE /api/v1/tasks/{id}                     the task and its files
  GET    /ping                                  the service is up
  POST   /teeny/v1/cuts                         a skit's or a remake's cut (deploy/reel/skitcut.py):
                                                its id, length, frames and label, once it is made
  GET    /teeny/v1/cuts/{id}/cut.mp4            the cut
  GET    /teeny/v1/cuts/{id}/frame-N.jpg        one of its frames
  DELETE /teeny/v1/cuts/{id}                    the cut and its frames
  POST   /teeny/v1/films                        a story film's cut (deploy/reel/filmcut.py),
                                                served and deleted as a cut

No key: the service binds the compose network only. Redirects are not
followed, and an error says the status and the service's short message.
"""

from __future__ import annotations

import json
import re
import urllib.error
from urllib.parse import urlsplit
import urllib.request
from typing import Any

from .. import hand

DEFAULT_URL = "http://reel:8080"
_TASK = re.compile(r"[0-9a-f-]{36}")
_MESSAGE_CHARS = 300
_ERROR_READ_BYTES = 65536

#: Upstream's task states (app/models/const.py).
STATE_FAILED = -1
STATE_COMPLETE = 1
STATE_PROCESSING = 4


class ReelError(hand.HandError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # noqa: D401 - urllib's hook
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _scrub(value: Any) -> Any:
    if isinstance(value, str):
        return value.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    if isinstance(value, dict):
        return {_scrub(k): _scrub(v) for k, v in value.items()}
    return value


def _clean_message(value: Any) -> str:
    text = _scrub(str(value))
    return "".join(ch for ch in " ".join(text.split()) if ch.isprintable())[:_MESSAGE_CHARS]


def _format_size(limit: int) -> str:
    if limit >= 1 << 20:
        return f"{limit // (1024 * 1024)} MB"
    if limit >= 1024:
        return f"{limit // 1024} KB"
    return f"{limit} B"


def _check_base(url: str) -> str:
    cleaned = url.strip().rstrip("/")
    parts = urlsplit(cleaned)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ReelError("REEL_URL must be an http(s) URL")
    return cleaned


def _task(task_id: Any) -> str:
    if not isinstance(task_id, str) or not _TASK.fullmatch(task_id):
        raise ReelError("the reel service answered a task id that is not one")
    return task_id


class Reel:
    def __init__(self, base: str | None = None) -> None:
        raw = base if base is not None else (hand.setting("REEL_URL") or DEFAULT_URL)
        if not isinstance(raw, str) or not raw.strip():
            raise ReelError("REEL_URL must be an http(s) URL")
        self._base = _check_base(raw)

    def _open(self, method: str, path: str, body: Any = None, timeout: float = 30.0, limit: int = 1 << 20) -> bytes:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ReelError("download limit must be a positive integer")
        data = None
        if body is not None:
            try:
                encoded_json = json.dumps(body, allow_nan=False, ensure_ascii=False)
                data = encoded_json.encode("utf-8")
            except (TypeError, ValueError, UnicodeEncodeError) as exc:
                raise ReelError(f"invalid reel request payload ({type(exc).__name__})") from None
        headers = {"accept": "application/json", "user-agent": "teeny-hands-reel"}
        if data is not None:
            headers["content-type"] = "application/json"
        request = urllib.request.Request(self._base + path, data=data, headers=headers, method=method)
        try:
            with _OPENER.open(request, timeout=timeout) as response:
                raw = response.read(limit + 1)
        except urllib.error.HTTPError as exc:
            try:
                parsed = json.loads(exc.read(_ERROR_READ_BYTES) or b"{}")
                raw_msg = parsed.get("message") if isinstance(parsed, dict) else None
                message = _clean_message(raw_msg) if raw_msg not in (None, "") else ""
            except (ValueError, OSError):
                message = ""
            text = f"the reel service answered {exc.code}"
            raise ReelError(f"{text}: {message}" if message else text, exc.code) from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise ReelError(f"could not reach the reel service ({type(getattr(exc, 'reason', exc)).__name__})") from None
        if len(raw) > limit:
            raise ReelError(f"the reel service sent more than {_format_size(limit)}")
        return raw

    def _json(self, method: str, path: str, body: Any = None, timeout: float = 30.0) -> dict:
        raw = self._open(method, path, body, timeout=timeout)
        try:
            parsed = json.loads(raw or b"{}")
        except ValueError:
            raise ReelError("the reel service sent something unreadable") from None
        if not isinstance(parsed, dict):
            raise ReelError("the reel service sent something unreadable")
        return _scrub(parsed)

    def submit(self, job: dict) -> str:
        data = self._json("POST", "/teeny/v1/reels", job).get("data")
        if not isinstance(data, dict):
            raise ReelError("the reel service answered a task with nothing in it")
        return _task(data.get("task_id"))

    def status(self, task_id: str) -> dict:
        data = self._json("GET", f"/api/v1/tasks/{_task(task_id)}").get("data")
        if not isinstance(data, dict):
            raise ReelError("the reel service sent a task with no state")
        return data

    def download(self, task_id: str, limit: int) -> bytes:
        return self._open("GET", f"/api/v1/download/{_task(task_id)}/final-1.mp4", timeout=120.0, limit=limit)

    def delete(self, task_id: str) -> None:
        self._open("DELETE", f"/api/v1/tasks/{_task(task_id)}")

    def ping(self) -> None:
        """Nothing when the service answers; ReelError when it does not."""
        self._open("GET", "/ping", timeout=10.0)

    def cut(self, job: dict, timeout: float = 600.0) -> dict:
        """A skit's or a remake's cut, made before the answer comes:
        {cut_id, seconds, shots, frames, label, labelled, audio}. The job
        goes as it is: a remake's `trims` and `sound` reach the front,
        which checks them (skitcut.check_cut) and answers {sound, trimmed,
        padded} too."""
        data = self._json("POST", "/teeny/v1/cuts", job, timeout=timeout).get("data")
        if not isinstance(data, dict):
            raise ReelError("the reel service answered a cut with nothing in it")
        _task(data.get("cut_id"))
        return data

    def film(self, job: dict, timeout: float = 600.0) -> dict:
        """A story film's cut (deploy/reel/filmcut.py), made before the
        answer comes: {cut_id, seconds, beats, frames, label, labelled,
        loudness, captions, stills}. It is served and deleted as a cut."""
        data = self._json("POST", "/teeny/v1/films", job, timeout=timeout).get("data")
        if not isinstance(data, dict):
            raise ReelError("the reel service answered a film with nothing in it")
        _task(data.get("cut_id"))
        return data

    def cut_file(self, cut_id: str, name: str, limit: int) -> bytes:
        if not isinstance(name, str) or not re.fullmatch(r"cut\.mp4|frame-[0-9]\.jpg", name):
            raise ReelError("the reel service named a file a cut does not have")
        return self._open("GET", f"/teeny/v1/cuts/{_task(cut_id)}/{name}", timeout=120.0, limit=limit)

    def cut_delete(self, cut_id: str) -> None:
        self._open("DELETE", f"/teeny/v1/cuts/{_task(cut_id)}")
