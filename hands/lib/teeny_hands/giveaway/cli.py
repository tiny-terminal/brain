"""The verbs of hands/giveaway (docs/hands.md, "giveaway").

  A  open                {format, pool_tiny, winners, best_reply_tiny, prompt, deadline,
                         threshold?, text}: every cap checked, `text` posted through hands/x
  R  status [ID]         the season against the caps, and the rounds (or one)
  R  announcements       what the giveaway playbooks owe a post for
  A  judge               {round_id, entry_id, reasons, text}: the best reply, after the deadline
  J  entries [ID]        replies to the round post from hands.db only (no X call)
  J  draw [ID]           the seeded draw, past the deadline
  J  settle [ID]         the tree, the round file in the diary, the distribution
  J  clawback [ID]       close a distribution past its clawback time
  J  due                 entries, draw, settle and clawback for every round due

Only `open` and `judge` may be a playbook's output, and an input runs only
`status` and `announcements` (bin/lib/playbook.py, the `giveaway-pool` fence).
"""

from __future__ import annotations

import argparse
from typing import Any, Mapping

from .. import hand
from . import rounds

_MAX_ID = 2**63 - 1


def _round_id(value: str) -> int:
    if not value or not value.isascii() or not value.isdigit():
        raise argparse.ArgumentTypeError(f"ID is 1..{_MAX_ID}")
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"ID is 1..{_MAX_ID}") from exc
    if not 1 <= number <= _MAX_ID:
        raise argparse.ArgumentTypeError(f"ID is 1..{_MAX_ID}")
    return number


def _has_bad_char(value: Any) -> bool:
    if isinstance(value, str):
        return any(ch == "\x00" or 0xD800 <= ord(ch) <= 0xDFFF for ch in value)
    if isinstance(value, Mapping):
        return any(_has_bad_char(k) or _has_bad_char(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_bad_char(item) for item in value)
    return False


def _clean_body(body: Any) -> Any:
    if _has_bad_char(body):
        raise hand.HandError("stdin contains invalid NUL or surrogate characters")
    return body


def _valid_body_id(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return 1 <= value <= _MAX_ID
    if isinstance(value, str) and value.isascii() and value.isdigit():
        try:
            return 1 <= int(value) <= _MAX_ID
        except ValueError:
            return False
    return False


def _judge(body: Any) -> dict[str, Any]:
    body = _clean_body(body)
    if isinstance(body, Mapping) and (
        not _valid_body_id(body.get("round_id")) or not _valid_body_id(body.get("entry_id"))
    ):
        raise hand.Refused("round_id and entry_id are numbers from the inputs", rule="ids")
    return rounds.judge(body)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hands/giveaway", description="Tiny Drops: public $TINY rounds paid by code.")
    verbs = root.add_subparsers(dest="verb")

    def verb(name: str, handler: Any, help: str, body: bool = False, round_arg: bool = False) -> argparse.ArgumentParser:
        sub = verbs.add_parser(name, help=help)
        sub.set_defaults(handler=handler, takes_body=body)
        if round_arg:
            sub.add_argument("id", type=_round_id, nargs="?", metavar="ID")
        return sub

    verb("open", lambda a, body: rounds.open_round(_clean_body(body)), "open a round and post it", body=True)
    verb("status", lambda a, _: rounds.status(a.id), "the season and the rounds", round_arg=True)
    verb("announcements", lambda a, _: rounds.announcements(), "what the playbooks owe a post for")
    verb("judge", lambda a, body: _judge(body), "the best reply, announced", body=True)
    verb("entries", lambda a, _: rounds.entries(a.id), "collect entries from hands.db", round_arg=True)
    verb("draw", lambda a, _: rounds.draw_due(a.id), "the seeded draw", round_arg=True)
    verb("settle", lambda a, _: rounds.settle_due(a.id), "the tree, the diary and the distribution", round_arg=True)
    verb("clawback", lambda a, _: rounds.clawback_due(a.id), "close a distribution past its clawback", round_arg=True)
    verb("due", lambda a, _: rounds.due(), "every step every round is due for")
    return root


def main(argv: list[str]) -> int:
    return hand.run("giveaway", parser(), argv)
