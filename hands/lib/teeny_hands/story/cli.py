"""The verbs of hands/story (docs/hands.md, "story").

  R  state                 the active storylines, each with its last 3 beats
  R  due [--days N]        storylines whose open question has waited N days (default 3)
  R  desk [--hours N]      what happened in the last N hours (1..168, default 24), with stakes
  R  audit [--storyline K] every beat's refs resolve to a real row or file
  A  beat                  record a posted beat (JSON on stdin); DRY_RUN writes nothing
  O  seed                  insert the seed storylines the ledger lacks
  J  record-run            keep one bin/studio run record (JSON on stdin), under DRY_RUN too
  R  runs [--limit N] [--full]  the newest studio runs (runs.py)
  J  slot-claim            a slot's one run (JSON on stdin): {claimed} (runs.py)
  J  slot-mark             the run's progress on its slot (JSON on stdin)
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Mapping
import contextvars
import errno
import io
import itertools
import json
import os
import select
import sys
from typing import Any, NoReturn
import unicodedata

from .. import hand
from . import audit, desk, runs, store

_MAX_STORYLINE_LEN = 128
_INVISIBLE_FILLERS = frozenset(
    {"\u115f", "\u1160", "\u17b4", "\u17b5", "\u180e", "\u2800", "\u3164", "\uffa0"}
)
_STDOUT_WRITE_ERRNOS = frozenset(
    getattr(errno, name)
    for name in ("EBADF", "EPIPE", "EIO", "ENOSPC", "EDQUOT", "EFBIG", "EINVAL", "ECONNRESET")
    if hasattr(errno, name)
)


class _StoryParser(argparse.ArgumentParser):
    """ArgumentParser that disables flag abbreviations, routes help/usage text
    away from stdout so stdout stays single-line JSON, and tolerates broken/closed stderr."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def _print_message(self, message: str, file: Any = None) -> None:
        if not message:
            return
        target = sys.stderr if file is None or file is sys.stdout else file
        if target is None:
            return
        try:
            target.write(message)
        except (OSError, UnicodeEncodeError, ValueError):
            pass

    def exit(self, status: int = 0, message: str | None = None) -> NoReturn:
        if message:
            self._print_message(message, sys.stderr)
        raise SystemExit(status or 2)


def _storyline_key(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > _MAX_STORYLINE_LEN:
        raise argparse.ArgumentTypeError("--storyline must be 1..128 printable characters")
    has_visible = False
    for ch in value:
        code = ord(ch)
        if 0xD800 <= code <= 0xDFFF:
            has_visible = True
            continue
        cat = unicodedata.category(ch)
        if (
            not ch.isprintable()
            or code < 0x20
            or 0x7F <= code <= 0x9F
            or ch in _INVISIBLE_FILLERS
            or 0xFE00 <= code <= 0xFE0F
            or 0xE0100 <= code <= 0xE01EF
            or cat in ("Cf", "Cc", "Zl", "Zp")
        ):
            raise argparse.ArgumentTypeError("--storyline must be 1..128 printable characters")
        if not ch.isspace() and cat not in ("Mn", "Mc", "Me"):
            has_visible = True
    if not has_visible:
        raise argparse.ArgumentTypeError("--storyline must be 1..128 printable characters")
    return value


def _bounded(low: int, high: int, name: str):
    def parse(value: str) -> int:
        if not isinstance(value, str):
            raise argparse.ArgumentTypeError(f"{name} is {low}..{high}")
        neg = low < 0 and value.startswith("-")
        digits = value[1:] if neg else value
        if not digits or len(digits) > 16 or not digits.isascii() or not digits.isdigit():
            raise argparse.ArgumentTypeError(f"{name} is {low}..{high}")
        if neg and all(ch == "0" for ch in digits):
            raise argparse.ArgumentTypeError(f"{name} is {low}..{high}")
        if len(digits) > 1 and digits.startswith("0"):
            raise argparse.ArgumentTypeError(f"{name} is {low}..{high}")
        try:
            number = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{name} is {low}..{high}") from None
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"{name} is {low}..{high}")
        return number
    return parse


def parser() -> argparse.ArgumentParser:
    root = _StoryParser(prog="hands/story", description="The story so far, and the studio's desk.")
    verbs = root.add_subparsers(dest="verb", parser_class=_StoryParser)

    def verb(name: str, handler: Any, help: str, takes_body: bool = False) -> argparse.ArgumentParser:
        sub = verbs.add_parser(name, help=help)
        sub.set_defaults(handler=handler, takes_body=takes_body)
        return sub

    verb("state", lambda a, _: store.state(), "the active storylines with their last beats")
    verb("due", lambda a, _: store.due(a.days), "storylines waiting too long for a beat").add_argument(
        "--days", type=_bounded(1, 30, "--days"), default=store.DUE_DAYS)
    verb("desk", lambda a, _: desk.desk(a.hours), "what happened lately, each with its stake").add_argument(
        "--hours", type=_bounded(1, 168, "--hours"), default=24)
    verb("audit", lambda a, _: audit.audit(a.storyline), "check every beat's refs resolve").add_argument(
        "--storyline", type=_storyline_key, default=None)
    verb("beat", lambda a, body: store.beat(body), "record a posted beat (JSON on stdin)", takes_body=True)
    verb("seed", lambda a, _: store.seed(), "insert the seed storylines the ledger lacks")
    verb("record-run", lambda a, body: runs.record(body), "keep one studio run record (JSON on stdin)",
         takes_body=True)
    verb("slot-claim", lambda a, body: runs.claim_slot(body), "claim a slot's one run (JSON on stdin)",
         takes_body=True)
    verb("slot-mark", lambda a, body: runs.mark_slot(body), "mark a run's progress on its slot (JSON on stdin)",
         takes_body=True)
    listed = verb("runs", lambda a, _: runs.runs(a.limit, a.full), "the newest studio runs")
    listed.add_argument("--limit", type=_bounded(1, 100, "--limit"), default=runs.LIMIT_DEFAULT)
    listed.add_argument("--full", action="store_true")
    return root


_MAX_ARGV = 64
_SERIALIZATION_FALLBACK: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "story_cli_serialization_fallback", default=False
)


class _StdoutWriteError(Exception):
    """Raised when writing or flushing a JSON line to sys.stdout fails."""


def _stdout_fd_broken(stream: object) -> bool:
    if stream is None or getattr(stream, "closed", False):
        return True
    try:
        fd = stream.fileno()  # type: ignore[attr-defined]
    except (AttributeError, io.UnsupportedOperation):
        return not callable(getattr(stream, "write", None))
    except (OSError, ValueError):
        return True
    if not isinstance(fd, int) or fd < 0:
        return True
    try:
        os.fstat(fd)
    except OSError:
        return True
    if hasattr(select, "poll"):
        poller = select.poll()
        poller.register(fd, select.POLLOUT)
        for _, event in poller.poll(0):
            if event & (select.POLLERR | select.POLLNVAL):
                return True
    return False


def _silence_broken_stdout(stream: object | None = None, *, force: bool = False) -> None:
    target = sys.stdout if stream is None else stream
    try:
        fd = target.fileno()  # type: ignore[attr-defined]
    except (AttributeError, OSError, ValueError):
        return
    if not isinstance(fd, int) or fd < 0:
        return
    if not force and not _stdout_fd_broken(target):
        return
    devnull = -1
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        if devnull != fd:
            os.dup2(devnull, fd)
    except OSError:
        pass
    finally:
        if devnull >= 0 and devnull != fd:
            try:
                os.close(devnull)
            except OSError:
                pass


def _safe_emit(obj: Mapping[str, Any]) -> None:
    out = sys.stdout
    if out is None or getattr(out, "closed", False):
        raise _StdoutWriteError("stdout closed")
    try:
        line = json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n"
    except (TypeError, ValueError):
        _SERIALIZATION_FALLBACK.set(True)
        line = json.dumps({"ok": False, "error": "non-serializable story output"}, ensure_ascii=True, sort_keys=True) + "\n"
    try:
        out.write(line)
        out.flush()
    except UnicodeEncodeError:
        ascii_line = json.dumps(obj, ensure_ascii=True, sort_keys=True, allow_nan=False) + "\n"
        try:
            out.write(ascii_line)
            out.flush()
        except (BrokenPipeError, OSError, ValueError) as exc:
            raise _StdoutWriteError("stdout write failed") from exc
    except (BrokenPipeError, OSError, ValueError) as exc:
        raise _StdoutWriteError("stdout write failed") from exc


def main(argv: Iterable[str]) -> int:
    try:
        out = sys.stdout
        if out is None or getattr(out, "closed", False):
            return 1
        if _stdout_fd_broken(out):
            _silence_broken_stdout(out, force=True)
            return 1
        if isinstance(argv, (str, bytes, bytearray, memoryview, range, Mapping)) or not isinstance(argv, Iterable):
            _safe_emit({"ok": False, "error": "bad arguments to hands/story"})
            return 1
        items = list(itertools.islice(iter(argv), _MAX_ARGV + 1))
        if len(items) > _MAX_ARGV or not all(isinstance(arg, str) for arg in items):
            _safe_emit({"ok": False, "error": "bad arguments to hands/story"})
            return 1
        original_emit = hand.emit
        fallback_token = _SERIALIZATION_FALLBACK.set(False)
        hand.emit = _safe_emit  # type: ignore[assignment]
        try:
            code = hand.run("story", parser(), items)
            if _SERIALIZATION_FALLBACK.get() and code == 0:
                code = 1
        except UnicodeEncodeError:
            _safe_emit({"ok": False, "error": "bad arguments to hands/story"})
            return 1
        finally:
            hand.emit = original_emit  # type: ignore[assignment]
            _SERIALIZATION_FALLBACK.reset(fallback_token)
        try:
            out.flush()
        except BrokenPipeError:
            _silence_broken_stdout(out, force=True)
            return 1
        except OSError as exc:
            if exc.errno in _STDOUT_WRITE_ERRNOS or getattr(out, "closed", False) or _stdout_fd_broken(out):
                _silence_broken_stdout(out, force=True)
                return 1
            raise
        except ValueError:
            if getattr(out, "closed", False) or _stdout_fd_broken(out):
                _silence_broken_stdout(out, force=True)
                return 1
            raise
        return code
    except KeyboardInterrupt:
        return 130
    except _StdoutWriteError:
        _silence_broken_stdout(sys.stdout, force=True)
        return 1
