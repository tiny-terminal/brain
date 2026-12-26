"""The verbs of hands/rent (docs/hands.md, "rent").

  A  post                {title, brief, done, price_usd, why, city|remote, ...}: priced by a
                         dry run, held to the caps, posted once
  A  accept              {job, application}: hire one applicant
  A  review              {job, verdict: approve|redo|reject, reason}: approve pays, once
  A  message             {job, text}: to the person hired
  J  poll                applications, work and messages to the mind; auto-accept (bin/rent-poll)
  R  status              the caps, today's spend, open jobs, the RentAHuman wallet
  R  list [--status S]   the jobs, newest first
  R  get ID              one job and what poll has passed on
  R  humans [--skill --city --country --limit N]   who is on RentAHuman
  O  cancel ID [--reason R]   end an unhired bounty
  O  resolve ID --as paid|submitted   settle a pay in doubt after checking rentahuman.ai

The mind reaches post, accept, review and message through its rent_* intents
(bin/lib/tick.py); no playbook reaches a verb that spends (bin/lib/playbook.py).
"""

from __future__ import annotations

import argparse
from typing import Any

from .. import hand
from . import actions, store

CANCEL_REASONS = ("not_enough_applicants", "applicants_not_fit", "task_no_longer_needed",
                  "budget_timing_requirements_changed", "other")
MAX_SQLITE_ID = 2**63 - 1
MAX_FILTER_CHARS = 120


def _valid_utf8(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _has_control(text: str) -> bool:
    return any(ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F for ch in text)


def _bounded(low: int, high: int, what: str):
    def parse(value: str) -> int:
        if not isinstance(value, str):
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}")
        digits = value[1:] if low < 0 and value.startswith("-") and value != "-0" else value
        if not digits or not digits.isascii() or not digits.isdigit():
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}")
        try:
            number = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}") from None
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}")
        return number

    return parse


def _filter_text(what: str):
    def parse(value: str) -> str:
        if not _valid_utf8(value) or _has_control(value):
            raise argparse.ArgumentTypeError(f"{what} must be printable text without control characters")
        cleaned = value.strip()
        if not 1 <= len(cleaned) <= MAX_FILTER_CHARS:
            raise argparse.ArgumentTypeError(f"{what} is 1..{MAX_FILTER_CHARS} characters")
        return cleaned

    return parse


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hands/rent", description="People Teeny rents on RentAHuman.ai.")
    verbs = root.add_subparsers(dest="verb")

    def verb(name: str, handler: Any, help: str, body: bool = False) -> argparse.ArgumentParser:
        sub = verbs.add_parser(name, help=help)
        sub.set_defaults(handler=handler, takes_body=body)
        return sub

    verb("post", lambda a, body: actions.post(body), "post a bounty", body=True)
    verb("accept", lambda a, body: actions.accept(body), "hire an applicant", body=True)
    verb("review", lambda a, body: actions.review(body), "approve and pay, redo or reject", body=True)
    verb("message", lambda a, body: actions.message(body), "write to the person hired", body=True)
    verb("poll", lambda a, _: actions.poll(), "follow every open job (the pinned job)")
    verb("status", lambda a, _: actions.status(), "caps, spend, open jobs, wallet")
    verb("list", lambda a, _: actions.listing(a.status), "the jobs").add_argument("--status", choices=store.STATUSES)
    verb("get", lambda a, _: actions.get(a.id), "one job").add_argument(
        "id", type=_bounded(1, MAX_SQLITE_ID, "ID"), metavar="ID"
    )
    humans = verb("humans", lambda a, _: actions.humans(a.skill, a.city, a.country, a.limit), "who is on RentAHuman")
    humans.add_argument("--skill", type=_filter_text("--skill"))
    humans.add_argument("--city", type=_filter_text("--city"))
    humans.add_argument("--country", type=_filter_text("--country"))
    humans.add_argument("--limit", type=_bounded(1, 50, "--limit"), default=10, metavar="1..50")
    resolve = verb("resolve", lambda a, _: actions.resolve(a.id, a.outcome), "settle a pay in doubt (operator)")
    resolve.add_argument("id", type=_bounded(1, MAX_SQLITE_ID, "ID"), metavar="ID")
    resolve.add_argument("--as", dest="outcome", choices=("paid", "submitted"), required=True)
    cancel = verb("cancel", lambda a, _: actions.cancel(a.id, a.reason), "end an unhired bounty (operator)")
    cancel.add_argument("id", type=_bounded(1, MAX_SQLITE_ID, "ID"), metavar="ID")
    cancel.add_argument("--reason", choices=CANCEL_REASONS, default="task_no_longer_needed")
    return root


def main(argv: list[str]) -> int:
    if not isinstance(argv, (list, tuple)) or not all(_valid_utf8(arg) for arg in argv):
        hand.emit({"ok": False, "error": "bad arguments to hands/rent"})
        return 1
    return hand.run("rent", parser(), list(argv))
