"""A brain-owned peers file: one name a line, `#` starts a comment (the rest
of the line is a note, such as a `# community` tag). Teeny may edit these
files (they are under brain/, not frozen). Read by hands/moltbook
(`brain/moltbook-peers.txt`) and hands/x (`brain/x-peers.txt`), each with its
own idea of what a valid name is.
"""

from __future__ import annotations

import errno
import os
import stat
from pathlib import Path
from typing import Callable

from . import hand

_DIR_TRAVERSE_FLAGS = getattr(os, "O_PATH", getattr(os, "O_SEARCH", os.O_RDONLY)) | os.O_DIRECTORY
_ROOT_IGNORED_ERRNOS = frozenset({errno.ENOENT, errno.ENOTDIR})
_PARENT_IGNORED_ERRNOS = frozenset({errno.ENOENT, errno.ENOTDIR, errno.ELOOP})
_FILE_IGNORED_ERRNOS = frozenset({errno.ENOENT, errno.ENOTDIR, errno.ELOOP, errno.EISDIR, errno.ENXIO})


def _read_regular_peer_file(root: Path, relative: str) -> str | None:
    """Reads RELATIVE under ROOT without following symlinks on any directory
    component or the target file, and without blocking on a FIFO."""
    if not isinstance(relative, str) or not relative.strip() or "\x00" in relative:
        return None
    rel = Path(relative)
    if rel.is_absolute() or not rel.parts or any(part in ("", ".", "..") for part in rel.parts):
        return None
    try:
        dir_fd = os.open(root, _DIR_TRAVERSE_FLAGS)
    except OSError as exc:
        if exc.errno in _ROOT_IGNORED_ERRNOS:
            return None
        raise
    try:
        for part in rel.parts[:-1]:
            try:
                next_fd = os.open(part, _DIR_TRAVERSE_FLAGS | os.O_NOFOLLOW, dir_fd=dir_fd)
            except OSError as exc:
                if exc.errno in _PARENT_IGNORED_ERRNOS:
                    return None
                raise
            os.close(dir_fd)
            dir_fd = next_fd
        try:
            file_fd = os.open(rel.parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
        except OSError as exc:
            if exc.errno in _FILE_IGNORED_ERRNOS:
                return None
            raise
        try:
            if not stat.S_ISREG(os.fstat(file_fd).st_mode):
                return None
            chunks: list[bytes] = []
            while True:
                chunk = os.read(file_fd, 65536)
                if not chunk:
                    break
                chunks.append(chunk)
            return b"".join(chunks).decode("utf-8", errors="replace")
        finally:
            os.close(file_fd)
    finally:
        os.close(dir_fd)


def _scrub_skipped(text: str) -> str:
    cleaned = "".join(
        ch if ch.isprintable() and not (0xD800 <= ord(ch) <= 0xDFFF) else "?"
        for ch in text
    )
    return cleaned[:60]


def names(relative: str, parse: Callable[[str], str]) -> tuple[list[str], list[str]]:
    """The file's names, in order and once each (compared without case), and
    the lines that are not names (left out, and said so). `parse` turns a
    line into a name or raises `hand.HandError`. No file is no peers."""
    raw = _read_regular_peer_file(hand.root(), relative)
    if raw is None:
        return [], []
    lines = raw.lstrip("\ufeff").splitlines()
    kept: list[str] = []
    seen: set[str] = set()
    skipped: list[str] = []
    for line in lines:
        text = line.split("#", 1)[0].strip()
        if not text:
            continue
        try:
            name = parse(text)
        except hand.HandError:
            skipped.append(_scrub_skipped(text))
            continue
        if name.lower() not in seen:
            seen.add(name.lower())
            kept.append(name)
    return kept, skipped
