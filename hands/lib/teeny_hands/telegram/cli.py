"""The verbs of hands/telegram (docs/hands.md, "telegram").

  R  whoami                          the bot's account
  J  ingest [--max N]                new messages, screened, handed to the mind
  R  chats                           the chats Teeny is in or was written to from
  J  queue [--status S]              the intake and what became of each message
  A  send {chat_id, text, reply_to?} into a chat Teeny has seen, never cold
"""

from __future__ import annotations

import argparse
from typing import Any, Mapping

from .. import hand
from . import actions, client, inbox


def _valid_utf8(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _bounded(low: int, high: int):
    def parse(value: str) -> int:
        if not isinstance(value, str):
            raise argparse.ArgumentTypeError(f"{low}..{high}")
        digits = value[1:] if low < 0 and value.startswith("-") and value != "-0" else value
        if not digits or not digits.isascii() or not digits.isdigit():
            raise argparse.ArgumentTypeError(f"{low}..{high}")
        try:
            number = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{low}..{high}") from None
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"{low}..{high}")
        return number

    return parse


def _whoami(_: argparse.Namespace, __: Any) -> dict:
    me = client.bot().call("getMe")
    if not isinstance(me, Mapping) or isinstance(me.get("id"), bool) or not isinstance(me.get("id"), int):
        raise hand.HandError("Telegram's getMe answered something unreadable")
    return {"id": me["id"], "username": me.get("username"), "name": me.get("first_name"),
            "reads_all_group_messages": bool(me.get("can_read_all_group_messages")),
            "owners": sorted(client.owners())}


def main(argv: list[str]) -> int:
    if not isinstance(argv, (list, tuple)) or not all(_valid_utf8(arg) for arg in argv):
        hand.emit({"ok": False, "error": "bad arguments to hands/telegram"})
        return 1
    root = argparse.ArgumentParser(prog="hands/telegram", description="The only holder of the Telegram bot token.")
    verbs = root.add_subparsers(dest="verb")
    verbs.add_parser("whoami", help="the bot's account").set_defaults(handler=_whoami)
    ingest = verbs.add_parser("ingest", help="new messages, screened, handed to the mind")
    ingest.add_argument("--max", type=_bounded(1, 100), default=100)
    ingest.set_defaults(handler=lambda a, _: inbox.ingest(a.max))
    verbs.add_parser("chats", help="the chats Teeny knows").set_defaults(handler=lambda a, _: inbox.chats())
    queue = verbs.add_parser("queue", help="the intake")
    queue.add_argument("--status", choices=inbox.STATUSES)
    queue.set_defaults(handler=lambda a, _: inbox.queue(a.status))
    verbs.add_parser("send", help="say something in a chat (JSON on stdin)").set_defaults(
        handler=lambda a, body: actions.send(body), takes_body=True)
    return hand.run("telegram", root, list(argv))
