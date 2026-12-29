"""The verbs of hands/people (docs/hands.md, "people").

  R  list [--all]               regulars (and anyone with an open promise),
                                most recent first; --all lists everyone who wrote
  R  get SURFACE WHO            one person's record
  A  promise                    {surface, who, what, due_in_hours | due_at, ref?}
  A  kept                       {id, note?}: a promise kept; its follow-up cleared
  A  drop                       {id, note?}: a promise Teeny won't keep
  O  forget SURFACE WHO         a person's promises gone, at their request

It writes only state/hands.db and tells nobody, so DRY_RUN does not apply.
"""

from __future__ import annotations

import argparse
import math
from typing import Any, Mapping

from .. import hand
from . import records

_MAX_ID = 2**63 - 1


def _has_control_or_surrogate(value: str, *, allow_ws: bool = False) -> bool:
    for ch in value:
        code = ord(ch)
        if allow_ws and ch in "\t\n\r":
            continue
        if code < 0x20 or 0x7F <= code <= 0x9F or 0xD800 <= code <= 0xDFFF:
            return True
    return False


def _has_bad_body(value: Any) -> bool:
    if isinstance(value, str):
        return _has_control_or_surrogate(value, allow_ws=True)
    if isinstance(value, Mapping):
        return any(_has_bad_body(k) or _has_bad_body(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_bad_body(item) for item in value)
    return False


def _clean_who(who: str) -> str:
    if _has_control_or_surrogate(who):
        raise hand.HandError("who is the handle or address they wrote from")
    return who


def _finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _promise(body: Any) -> dict[str, Any]:
    if _has_bad_body(body):
        raise hand.HandError("stdin contains invalid control or surrogate characters")
    if isinstance(body, Mapping):
        who = body.get("who")
        if isinstance(who, str) and _has_control_or_surrogate(who):
            raise hand.HandError("who is the handle or address they wrote from")
        if body.get("due_at") is not None:
            if not _finite_number(body["due_at"]):
                raise hand.HandError(f"a promise comes due within {records.MAX_PROMISE_DAYS} days")
        elif body.get("due_in_hours") is not None:
            if not _finite_number(body["due_in_hours"]):
                raise hand.HandError("due_in_hours is a number")
    return records.promise(body)


def _close(body: Any, status: str) -> dict[str, Any]:
    if _has_bad_body(body):
        raise hand.HandError("stdin contains invalid control or surrogate characters")
    if isinstance(body, Mapping):
        pid = body.get("id")
        if isinstance(pid, bool) or not isinstance(pid, int) or not 1 <= pid <= _MAX_ID:
            raise hand.HandError("needs {id}")
    return records.close(body, status)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hands/people", description="Who Teeny talks to, and what it promised them.")
    verbs = root.add_subparsers(dest="verb")

    def verb(name: str, handler: Any, help: str, takes_body: bool = False) -> argparse.ArgumentParser:
        sub = verbs.add_parser(name, help=help)
        sub.set_defaults(handler=handler, takes_body=takes_body)
        return sub

    verb("list", lambda a, _: records.listing(regulars_only=not a.all), "regulars and open promises").add_argument(
        "--all", action="store_true")
    get = verb("get", lambda a, _: _get(a.surface, _clean_who(a.who)), "one person's record")
    get.add_argument("surface", choices=records.SURFACES)
    get.add_argument("who")
    verb("promise", lambda a, body: _promise(body), "record a promise, and its follow-up", takes_body=True)
    verb("kept", lambda a, body: _close(body, "kept"), "a promise kept", takes_body=True)
    verb("drop", lambda a, body: _close(body, "dropped"), "a promise dropped", takes_body=True)
    forget = verb("forget", lambda a, _: records.forget(a.surface, _clean_who(a.who)), "forget a person's promises (operator)")
    forget.add_argument("surface", choices=records.SURFACES)
    forget.add_argument("who")
    return root


def _get(surface: str, who: str) -> dict:
    rec = records.record(surface, who)
    if rec is None:
        raise hand.Refused(f"no record of {who} on {surface}", rule="unknown")
    return {"person": rec}


def main(argv: list[str]) -> int:
    return hand.run("people", parser(), argv)
