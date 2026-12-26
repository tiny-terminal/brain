"""The verbs of hands/lore (docs/hands.md, "lore").

  R  events [--days N]    the proof events of the last N days (1..14, default 1)
"""

from __future__ import annotations

import argparse
from typing import Any

from .. import hand
from . import events


def _valid_utf8(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _days(value: str) -> int:
    if not isinstance(value, str) or not value or not value.isascii() or not value.isdigit():
        raise argparse.ArgumentTypeError("--days is 1..14")
    if len(value) > 1 and value.startswith("0"):
        raise argparse.ArgumentTypeError("--days is 1..14")
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("--days is 1..14") from exc
    if not 1 <= number <= 14:
        raise argparse.ArgumentTypeError("--days is 1..14")
    return number


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hands/lore", description="Proof events for lore episodes.")
    verbs = root.add_subparsers(dest="verb")

    def verb(name: str, handler: Any, help: str) -> argparse.ArgumentParser:
        sub = verbs.add_parser(name, help=help)
        sub.set_defaults(handler=handler, takes_body=False)
        return sub

    verb("events", lambda a, _: events.recent(a.days), "the proof events of the last days").add_argument(
        "--days", type=_days, default=1)
    return root


def main(argv: list[str]) -> int:
    if not isinstance(argv, (list, tuple)) or not all(_valid_utf8(arg) for arg in argv):
        hand.emit({"ok": False, "error": "bad arguments to hands/lore"})
        return 1
    return hand.run("lore", parser(), list(argv))
