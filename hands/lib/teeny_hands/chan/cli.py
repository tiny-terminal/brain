"""The verbs of hands/chan (docs/hands.md, "chan"). Every verb is a read (R)
through the read cache; nothing here writes to 4chan, whose API is read
only. Only the boards in `client.SAFE_BOARDS` are ever read.

  R  boards                                    the boards Teeny may read, and the default ones
  R  catalog BOARD [--max N]                   a board's liveliest threads, each as a premise
  R  thread BOARD NO [--max N]                 a thread's first post and first replies
  R  sparks [--boards a,b] [--max N] [--seed S]
                                               N random premises across the boards, for the
                                               backroom and the studio's wildcard
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any, NoReturn
import unicodedata

from .. import hand
from . import reads


_MAX_SEED_LEN = 128
_MAX_INT_DIGITS = 16
_MAX_ARGV_LEN = 32
_MAX_BOARDS_LEN = 256
_MAX_BOARD_ITEMS = 32
_INVISIBLE_FILLERS = frozenset(
    {"\u115f", "\u1160", "\u17b4", "\u17b5", "\u180e", "\u2800", "\u3164", "\uffa0"}
)


def _is_variation_selector(code: int) -> bool:
    return 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF


class _ChanParser(argparse.ArgumentParser):
    """ArgumentParser that disables flag abbreviations, keeps help/usage off
    stdout so stdout stays single-line JSON, and tolerates broken/closed stderr."""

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


def _has_control_or_surrogate(value: str) -> bool:
    return any(
        ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F or 0xD800 <= ord(ch) <= 0xDFFF
        for ch in value
    )


def _has_bad_or_invisible_text(value: str) -> bool:
    if _has_control_or_surrogate(value) or not value.isprintable():
        return True
    has_visible_base = False
    for ch in value:
        code = ord(ch)
        cat = unicodedata.category(ch)
        if ch in _INVISIBLE_FILLERS or _is_variation_selector(code) or cat in ("Cf", "Cc", "Cs", "Zl", "Zp"):
            return True
        if not ch.isspace() and cat not in ("Mn", "Mc", "Me"):
            has_visible_base = True
    return not has_visible_base


def _text_arg(what: str):
    def parse(value: str) -> str:
        if not isinstance(value, str) or not value.strip() or _has_bad_or_invisible_text(value):
            raise argparse.ArgumentTypeError(f"{what} must be printable text")
        return value

    return parse


def _bounded(low: int, high: int, what: str):
    def parse(value: str) -> int:
        if not isinstance(value, str):
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}")
        neg = low < 0 and value.startswith("-")
        digits = value[1:] if neg else value
        if not digits or len(digits) > _MAX_INT_DIGITS or not digits.isascii() or not digits.isdigit():
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}")
        if neg and all(ch == "0" for ch in digits):
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}")
        if len(digits) > 1 and digits.startswith("0"):
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}")
        try:
            number = int(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}") from exc
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}")
        return number

    return parse


def _boards(value: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) > _MAX_BOARDS_LEN
        or not value.strip()
        or _has_bad_or_invisible_text(value)
    ):
        raise argparse.ArgumentTypeError("--boards must name one or more comma-separated boards")
    raw_parts = value.split(",")
    if len(raw_parts) > _MAX_BOARD_ITEMS:
        raise argparse.ArgumentTypeError("--boards lists too many board entries")
    parts = [part.strip() for part in raw_parts]
    if any(not part or _has_bad_or_invisible_text(part) for part in parts):
        raise argparse.ArgumentTypeError("--boards must not contain empty board entries")
    return ",".join(parts)


def _seed(value: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or not value.strip()
        or len(value) > _MAX_SEED_LEN
        or _has_bad_or_invisible_text(value)
    ):
        raise argparse.ArgumentTypeError(f"--seed is 1..{_MAX_SEED_LEN} printable characters")
    return value


def parser() -> argparse.ArgumentParser:
    root = _ChanParser(prog="hands/chan", description="4chan, read only, for absurd premises.")
    verbs = root.add_subparsers(dest="verb", parser_class=_ChanParser)

    def verb(name: str, handler: Any, help: str) -> argparse.ArgumentParser:
        sub = verbs.add_parser(name, help=help)
        sub.set_defaults(handler=handler, takes_body=False)
        return sub

    verb("boards", lambda a, _: reads.boards(), "the boards Teeny may read")
    listing = verb("catalog", lambda a, _: reads.catalog(a.board, a.max), "a board's liveliest threads")
    listing.add_argument("board", metavar="BOARD", type=_text_arg("BOARD"))
    listing.add_argument("--max", type=_bounded(1, 50, "--max"), default=15)
    one = verb("thread", lambda a, _: reads.thread(a.board, a.no, a.max), "one thread")
    one.add_argument("board", metavar="BOARD", type=_text_arg("BOARD"))
    one.add_argument("no", metavar="NO", type=_text_arg("NO"))
    one.add_argument("--max", type=_bounded(1, 100, "--max"), default=20)
    drawn = verb("sparks", lambda a, _: reads.sparks(a.boards, a.max, a.seed), "random premises across the boards")
    drawn.add_argument("--boards", type=_boards, default=None, help="comma-separated; default CHAN_BOARDS")
    drawn.add_argument("--max", type=_bounded(1, 20, "--max"), default=3)
    drawn.add_argument("--seed", type=_seed, default=None)
    return root


def _silence_broken_stdout() -> None:
    try:
        fd = sys.stdout.fileno()
    except (AttributeError, OSError, ValueError):
        return
    devnull = -1
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, fd)
    except OSError:
        pass
    finally:
        if devnull >= 0 and devnull != fd:
            try:
                os.close(devnull)
            except OSError:
                pass
    try:
        sys.stdout.flush()
    except (OSError, UnicodeEncodeError, ValueError):
        pass


def _safe_emit_bad_args() -> int:
    try:
        hand.emit({"ok": False, "error": "bad arguments to hands/chan"})
        sys.stdout.flush()
    except (OSError, ValueError):
        _silence_broken_stdout()
    except UnicodeEncodeError:
        pass
    return 1


def main(argv: list[str]) -> int:
    if (
        not isinstance(argv, (list, tuple))
        or len(argv) > _MAX_ARGV_LEN
        or not all(isinstance(arg, str) for arg in argv)
    ):
        return _safe_emit_bad_args()
    try:
        code = hand.run("chan", parser(), list(argv))
        sys.stdout.flush()
        return code
    except UnicodeEncodeError:
        return _safe_emit_bad_args()
    except (OSError, ValueError):
        _silence_broken_stdout()
        return 1
