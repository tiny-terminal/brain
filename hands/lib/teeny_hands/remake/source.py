"""One video fetched through the ingest service and its files kept: the half
of hands/remake study that is not the model. The videos are kept under a
folder root, state/media/<root>/ (`remake`), one folder per video.

  checked_fetch  the service's fetch answer held to the shape asked for, or
                 a `fetch` problem
  source_fields  the source's facts from it, every string capped and cleaned
  screen_source  the source's own words the guard's screen stops, blanked
  pull           each file into a staging folder, within its cap and with the
                 magic bytes its name says
  keep           what is left on disk: a usable video's media moved in whole
                 beside its answer, an unusable one's answer alone, an
                 unreadable one nothing
  sweep          folders not touched for a while removed
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from .. import hand
from ..guard.screen import INBOUND, screen_text
from ..guard.skit import NOT_A_FIGURE
from ..guard.skit import SOURCE_HARM as HARM  # strangers' footage keeps the whole list (guard/skit.py)
from .service import IngestError, clean_text, source_of

Json = dict[str, Any]

MAX_SOURCE_BYTES = 60 * 1024 * 1024
MAX_AUDIO_BYTES = 15 * 1024 * 1024
MAX_FRAME_BYTES = 2 * 1024 * 1024
MAX_SHOTS = 9
#: What a reading must say false, every one, for the video to be usable.
FLAGS = ("minors", "news", "tragedy", "sexual", "violence", "identifiable_private")
CODES = {"youtube": "yt", "tiktok": "tt", "instagram": "ig"}
ASPECTS = ("16:9", "9:16", "1:1")
SOURCE_CAPS = {"title": 300, "uploader": 100, "category": 60, "published_at": 40}
VIDEO_ID = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,63}")

_NAME = re.compile(r"source\.mp4|audio\.m4a|shot-[1-9]\.jpg")
_FETCH_ID = re.compile(r"[0-9a-f]{32}")


class Problem(Exception):
    """The work stopped under a rule: `rule` and the message."""

    def __init__(self, rule: str, message: str) -> None:
        super().__init__(message)
        self.rule = rule


def rule_of(exc: IngestError) -> str:
    """The rule an ingest failure is: down, busy or broken is `ingest`; a
    request it will not take is `source`; the rest (it tried and could not,
    or would not take that video) is `fetch`."""
    if exc.status is None or exc.status == 429 or exc.status >= 500:
        return "ingest"
    return "source" if exc.status == 400 else "fetch"


def number(value: Any, low: float, high: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high


# --- the fetch --------------------------------------------------------------------------------


def checked_fetch(got: Any, video_id: str) -> Json:
    """The ingest service's fetch answer, or a `fetch` problem when it is not
    the shape (and the video) asked for."""
    def bad(why: str) -> Problem:
        return Problem("fetch", f"the ingest service's fetch is not usable: {why}")

    if not isinstance(got, dict) or not isinstance(got.get("fetch_id"), str) or not _FETCH_ID.fullmatch(got["fetch_id"]):
        raise bad("no fetch id")
    files, shots, source, excerpt = got.get("files"), got.get("shots"), got.get("source"), got.get("excerpt")
    if not isinstance(files, list) or not all(isinstance(f, str) and _NAME.fullmatch(f) for f in files) \
            or len(set(files)) != len(files) or "source.mp4" not in files:
        raise bad("its files")
    if not isinstance(shots, list) or not 1 <= len(shots) <= MAX_SHOTS:
        raise bad("its shots")
    for n, shot in enumerate(shots, 1):
        start = shot.get("start") if isinstance(shot, dict) else None
        if not isinstance(shot, dict) or shot.get("n") != n or isinstance(shot.get("n"), bool) \
                or (start is not None and not number(start, 0, 3600)) \
                or not number(shot.get("seconds"), 0.01, 60) or shot.get("frame") != f"shot-{n}.jpg" \
                or shot["frame"] not in files:
            raise bad(f"shot {n}")
    allowed_files = {"source.mp4", "audio.m4a", *(s["frame"] for s in shots)}
    if not set(files) <= allowed_files:
        raise bad("its files")
    if not isinstance(source, dict) or source.get("video_id") != video_id:
        raise bad("it is not the video asked for")
    if not isinstance(excerpt, dict) or not number(excerpt.get("start"), 0, 3600) or not number(excerpt.get("seconds"), 0.01, 120):
        raise bad("its excerpt")
    if got.get("aspect") not in ASPECTS or not number(got.get("fps"), 1, 240):
        raise bad("its aspect or frame rate")
    return got


def _metric(value: Any) -> int | float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        finite = math.isfinite(value)
    except OverflowError:
        return None
    return value if finite and value >= 0 else None


def source_fields(got: Json, url: str) -> Json:
    source = got["source"]
    kind = source.get("source") if source.get("source") in CODES else None
    expected_host = kind or source_of(url)
    candidate_url = source.get("url")
    chosen_url = candidate_url if source_of(candidate_url) and (expected_host is None or source_of(candidate_url) == expected_host) else url
    out: Json = {"source": kind, "video_id": source["video_id"], "url": chosen_url}
    for key, cap in SOURCE_CAPS.items():
        out[key] = clean_text(source.get(key), cap) or None
    for key in ("seconds", "views", "age_limit", "width", "height"):
        out[key] = _metric(source.get(key))
    out["live"] = source.get("live") is True
    return out


def magic(name: str, data: bytes) -> bool:
    if name.endswith(".jpg"):
        return len(data) >= 4 and data[:3] == b"\xff\xd8\xff"
    if len(data) < 16 or data[4:8] != b"ftyp":
        return False
    raw_size = int.from_bytes(data[:4], "big")
    header = 8
    if raw_size == 1:
        if len(data) < 24:
            return False
        box_size = int.from_bytes(data[8:16], "big")
        header = 16
    elif raw_size == 0:
        box_size = len(data)
    else:
        box_size = raw_size
    return header + 8 <= box_size <= len(data)


def pull(ingest: Any, got: Json, folder: Path) -> dict[str, bytes]:
    """Every file of the fetch into `folder` (a staging folder), each within
    its cap and with the bytes its name says; the frames' bytes, by name."""
    frames: dict[str, bytes] = {}
    for name in got["files"]:
        limit = MAX_SOURCE_BYTES if name == "source.mp4" else MAX_AUDIO_BYTES if name == "audio.m4a" else MAX_FRAME_BYTES
        data = ingest.file(got["fetch_id"], name, limit)
        if not data or len(data) > limit or not magic(name, data):
            raise Problem("fetch", f"the ingest service's {name} is not the file it says")
        (folder / name).write_bytes(data)
        if name.endswith(".jpg"):
            frames[name] = data
    return frames


def forget(ingest: Any, fetch_id: str) -> None:
    try:
        ingest.delete(fetch_id)
    except IngestError:
        pass  # the service's own sweep removes it within the hour


# --- the screen -------------------------------------------------------------------------------


def tripped(text: Any, title: bool = False) -> bool:
    """Whether the guard's inbound screen stops the text (a title: or a word
    of the HARM or NOT_A_FIGURE lists)."""
    if not isinstance(text, str) or not text:
        return False
    if title and (HARM.search(text) or NOT_A_FIGURE.search(text)):
        return True
    return screen_text(text, INBOUND) is not None


def screen_source(source: Json) -> list[str]:
    """The source's own words the screen stops, blanked, and which."""
    hit = []
    for key in ("title", "uploader"):
        if tripped(source.get(key), title=key == "title"):
            source[key] = None
            hit.append(key)
    return hit


# --- what is kept -----------------------------------------------------------------------------


def media_dir(root: str) -> Path:
    """state/media/<root>/, made when missing."""
    path = hand.state_dir() / "media" / root
    path.mkdir(parents=True, exist_ok=True)
    return path


def rel(root: str, folder: str, name: str) -> str:
    """A kept file's path as an answer gives it: relative to the checkout."""
    return f"state/media/{root}/{folder}/{name}"


def sweep(root: str, keep_hours: int) -> None:
    """Removes the folders under state/media/<root>/ (and staging leftovers)
    not touched for `keep_hours`. The files' own times are real, so the real
    clock is the one to read."""
    if isinstance(keep_hours, bool) or not isinstance(keep_hours, (int, float)) or not math.isfinite(keep_hours) or keep_hours <= 0:
        return
    cutoff = time.time() - keep_hours * 3600
    for entry in media_dir(root).iterdir():
        try:
            if entry.lstat().st_mtime >= cutoff:
                continue
            if entry.is_symlink():
                entry.unlink(missing_ok=True)
            elif entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
        except OSError:
            pass


def keep(final: Path, answer_name: str, answer: Json, staging: Path | None, readable: bool) -> None:
    """What is left on disk in `final`: a usable answer, its media moved whole
    out of staging beside `answer_name`; an unusable one, only its answer (no
    media); one that could not be read, nothing."""
    if not (answer["usable"] and staging is not None) and not readable:
        shutil.rmtree(final, ignore_errors=True)
        return
    encoded = json.dumps(answer, ensure_ascii=False, allow_nan=False).encode("utf-8")
    shutil.rmtree(final, ignore_errors=True)
    if answer["usable"] and staging is not None:
        (staging / answer_name).write_bytes(encoded)
        os.replace(staging, final)
    else:
        final.mkdir(parents=True)
        (final / answer_name).write_bytes(encoded)
