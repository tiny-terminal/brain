"""The verbs of hands/lore (docs/hands.md, "lore").

  R  events [--days N]    the proof events of the last N days (1..14, default 1)
"""

from __future__ import annotations

import argparse
from typing import Any

from .. import hand
from . import events


def _days(value: str) -> int:
    # Plain digits only: int() also reads "1_0", "+5", " 5" and other
    # scripts' digits, and past Python's digit limit it raises a
    # ValueError argparse echoes whole.
    if not value.isascii() or not value.isdigit():
        raise argparse.ArgumentTypeError("--days is 1..14")
    stripped = value.lstrip("0") or "0"
    if len(stripped) > 2 or not 1 <= int(stripped) <= 14:
        raise argparse.ArgumentTypeError("--days is 1..14")
    return int(stripped)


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
    return hand.run("lore", parser(), argv)
