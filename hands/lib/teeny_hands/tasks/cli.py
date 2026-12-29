"""The verbs of hands/tasks (docs/hands.md, "tasks"). `desk` runs from cron
(bin/tasks-desk); the operator agent only reads and writes the desk files.

  A  add                       stdin {goal, start_url, done_when, kind?}; the start page is
                               any public https page off deploy/browser-deny.txt; from the
                               mind or a playbook, off the reviewed list, a reputed link
  A  next                      claim a task: the operator's open one, else the oldest pending
  A  done                      stdin {task_id, outcome: ok|failed|needs_human, notes,
                               screenshots?: [paths], account?: {handle}}; images are copied under
                               state/media/tasks/<id>/ for hands/x upload; a signup that ended
                               ok names its account, which lands in `accounts`
  O  resolve ID --by-person --note TEXT [--failed]
                               a needs_human task a person settled by hand: ok (or failed),
                               their note kept; whoever queued it hears, as an operator report
  J  desk                      settle the operator's report (state/workbench/desk/task-done.json)
                               with `done`, then write its next task to state/workbench/desk/task.json
  R  list [--status S] [--limit N]   the tasks, newest first
  R  accounts                  the accounts Teeny signed up for: site, handle, why, when
"""

from __future__ import annotations

import argparse
from typing import Any

from .. import hand
from . import queue


MAX_SQLITE_ID = 2**63 - 1
MAX_SOURCE_CHARS = 64


def _valid_utf8(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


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


def _limit(value: str) -> int:
    return _bounded(1, 500, "--limit")(value)


def _source(value: str) -> str:
    if not _valid_utf8(value) or any(ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F for ch in value):
        raise argparse.ArgumentTypeError("--source must not contain control characters")
    cleaned = value.strip()
    if not 1 <= len(cleaned) <= MAX_SOURCE_CHARS:
        raise argparse.ArgumentTypeError(f"--source is 1..{MAX_SOURCE_CHARS} characters")
    return cleaned


def _note(value: str) -> str:
    if not _valid_utf8(value) or any(
        (ord(ch) < 0x20 and ch not in (" ", "\t", "\n", "\r")) or 0x7F <= ord(ch) <= 0x9F for ch in value
    ):
        raise argparse.ArgumentTypeError("--note must not contain control characters")
    return value


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hands/tasks", description="The browser operator's queue.")
    verbs = root.add_subparsers(dest="verb")

    def verb(name: str, handler: Any, help: str, body: bool = False) -> argparse.ArgumentParser:
        sub = verbs.add_parser(name, help=help)
        sub.set_defaults(handler=handler, takes_body=body)
        return sub

    adding = verb("add", lambda a, body: queue.add(body, source=a.source), "queue a browser task (JSON on stdin)",
                  body=True)
    adding.add_argument("--source", type=_source, default=None, help="who asked: a playbook name, 'operator', ...")
    verb("next", lambda a, _: queue.next_task(), "claim the next task for the operator")
    verb("done", lambda a, body: queue.done(body), "finish the claimed task (JSON on stdin)", body=True)
    verb("desk", lambda a, _: queue.desk(), "settle the operator's report and lay out its next task")
    resolving = verb("resolve", lambda a, _: queue.resolve(a.id, a.note, failed=a.failed),
                     "a needs_human task a person settled by hand")
    resolving.add_argument("id", type=_bounded(1, MAX_SQLITE_ID, "ID"))
    resolving.add_argument("--by-person", action="store_true", required=True,
                           help="a person did it (the only way a needs_human task is settled)")
    resolving.add_argument("--note", type=_note, required=True, help="what the person did, in a sentence")
    resolving.add_argument("--failed", action="store_true", help="they could not do it either")
    verb("accounts", lambda a, _: queue.accounts(), "the accounts signup tasks recorded")
    listing = verb("list", lambda a, _: queue.listing(a.status, a.limit), "the tasks, newest first")
    listing.add_argument("--status", choices=queue.STATUSES, default=None)
    listing.add_argument("--limit", type=_limit, default=50)
    return root


def main(argv: list[str]) -> int:
    if not isinstance(argv, (list, tuple)) or not all(_valid_utf8(arg) for arg in argv):
        hand.emit({"ok": False, "error": "bad arguments to hands/tasks"})
        return 1
    return hand.run("tasks", parser(), list(argv))
