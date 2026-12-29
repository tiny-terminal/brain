"""The verbs of hands/lab (docs/hands.md, "lab").

  A  propose [--source S]    stdin {surface, hypothesis, format, metric?, posts,
                             deadline_days | deadline}; at most 5 open, one per
                             surface and format
  J  score [--id N]          the open experiments (or one) against the surface's
                             average for the same period, recorded
  A  conclude                stdin {id, verdict: works|fails|unclear, lesson}; works
                             or fails only once the planned posts are measured
  R  list [--status S] [--limit N]   the experiments, newest first (open by default)
  R  lessons [--max N]       the concluded lessons, newest first (10, at most 20)

Local state only (state/hands.db); nothing is said anywhere, so DRY_RUN does
not apply.
"""

from __future__ import annotations

import argparse
from typing import Any

from .. import hand
from . import ledger


_MAX_SOURCE_LEN = 120


def _bounded(low: int, high: int, name: str):
    def parse(value: str) -> int:
        neg = low < 0 and value.startswith("-")
        digits = value[1:] if neg else value
        if not digits or not digits.isascii() or not digits.isdigit():
            raise argparse.ArgumentTypeError(f"{name} is {low}..{high}")
        if neg and all(ch == "0" for ch in digits):
            raise argparse.ArgumentTypeError(f"{name} is {low}..{high}")
        try:
            number = int(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"{name} is {low}..{high}") from exc
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"{name} is {low}..{high}")
        return number

    return parse


def _source(value: str) -> str:
    if any(ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F or 0xD800 <= ord(ch) <= 0xDFFF for ch in value):
        raise argparse.ArgumentTypeError(f"--source is 1..{_MAX_SOURCE_LEN} printable characters")
    text = value.strip()
    if not text or len(text) > _MAX_SOURCE_LEN:
        raise argparse.ArgumentTypeError(f"--source is 1..{_MAX_SOURCE_LEN} printable characters")
    return text


def _has_bad_char(value: Any) -> bool:
    if isinstance(value, str):
        return any(
            (ord(ch) < 0x20 and ch not in "\t\n\r")
            or 0x7F <= ord(ch) <= 0x9F
            or 0xD800 <= ord(ch) <= 0xDFFF
            for ch in value
        )
    if isinstance(value, dict):
        return any(_has_bad_char(k) or _has_bad_char(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_bad_char(item) for item in value)
    return False


def _clean_body(body: Any) -> Any:
    if _has_bad_char(body):
        raise hand.HandError("stdin contains invalid control or surrogate characters")
    return body


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hands/lab", description="The lab ledger.")
    verbs = root.add_subparsers(dest="verb")

    def verb(name: str, handler: Any, help: str, body: bool = False) -> argparse.ArgumentParser:
        sub = verbs.add_parser(name, help=help)
        sub.set_defaults(handler=handler, takes_body=body)
        return sub

    proposing = verb("propose", lambda a, body: ledger.propose(_clean_body(body), source=a.source), "propose one experiment", body=True)
    proposing.add_argument("--source", type=_source, default=None, help="who proposed it: dream, mind, a playbook, operator")
    verb("score", lambda a, _: ledger.score(a.id), "score the open experiments").add_argument(
        "--id", type=_bounded(1, 10**9, "--id"), default=None)
    verb("conclude", lambda a, body: ledger.conclude(_clean_body(body)), "conclude one experiment", body=True)
    listing = verb("list", lambda a, _: ledger.listing(None if a.status == "all" else a.status, a.limit),
                   "the experiments, newest first")
    listing.add_argument("--status", choices=(*ledger.STATUSES, "all"), default="open")
    listing.add_argument("--limit", type=_bounded(1, 100, "--limit"), default=20)
    verb("lessons", lambda a, _: ledger.lessons(a.max), "what the lab has learned").add_argument(
        "--max", type=_bounded(1, ledger.MAX_LESSONS, "--max"), default=10)
    return root


def main(argv: list[str]) -> int:
    return hand.run("lab", parser(), argv)
