"""The verbs of hands/stats (docs/hands.md, "stats").

  J  snapshot              today's numbers from X, Moltbook and GitHub into `stats`
  R  report [--days N]     every metric's latest value and its change over N days (7)
  R  get METRIC            one metric's latest value: source.metric (x.followers) or a
                           metric only one source keeps (karma)
  R  board [--days N]      the scoreboard: audience with 1-day and 7-day change, the best
                           and worst own writes of the last N days (7) per surface, and the
                           average result per format, plus three short lines for a prompt

A post may only quote a number that came from here.
"""

from __future__ import annotations

import argparse
import re
from typing import Any

from .. import hand
from . import board, collect

_METRIC = re.compile(r"[A-Za-z0-9_]{1,64}(?:\.[A-Za-z0-9_]{1,64})?")


def _valid_utf8(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _bounded_days(low: int, high: int):
    def parse(value: str) -> int:
        if not isinstance(value, str) or not value or not value.isascii() or not value.isdigit():
            raise argparse.ArgumentTypeError(f"--days is {low}..{high}")
        try:
            number = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError(f"--days is {low}..{high}") from None
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"--days is {low}..{high}")
        return number

    return parse


def _days(value: str) -> int:
    return _bounded_days(1, 365)(value)


def _metric(value: str) -> str:
    if not isinstance(value, str) or _METRIC.fullmatch(value) is None:
        raise argparse.ArgumentTypeError("METRIC is <metric> or <source>.<metric>")
    return value


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hands/stats", description="Teeny's numbers, as the services report them.")
    verbs = root.add_subparsers(dest="verb")

    def verb(name: str, handler: Any, help: str) -> argparse.ArgumentParser:
        sub = verbs.add_parser(name, help=help)
        sub.set_defaults(handler=handler, takes_body=False)
        return sub

    verb("snapshot", lambda a, _: collect.snapshot(), "today's numbers into the stats table")
    verb("report", lambda a, _: collect.report(a.days), "latest values and their change").add_argument("--days", type=_days, default=7)
    verb("get", lambda a, _: collect.get(a.metric), "one metric's latest value").add_argument(
        "metric", type=_metric, metavar="METRIC"
    )
    verb("board", lambda a, _: board.board(a.days), "the scoreboard").add_argument("--days", type=_board_days, default=7)
    return root


def _board_days(value: str) -> int:
    return _bounded_days(1, 30)(value)


def main(argv: list[str]) -> int:
    if not isinstance(argv, (list, tuple)) or not all(_valid_utf8(arg) for arg in argv):
        hand.emit({"ok": False, "error": "bad arguments to hands/stats"})
        return 1
    return hand.run("stats", parser(), list(argv))
