"""The verbs of hands/x402 (docs/hands.md, "x402").

  J  fund                          top Base USDC up to the target when it is under the floor (fund.py; bin/x402-fund)
  R  fund status                   the floor and target, Base USDC now, the last runs
  R  log [--max N]                 the paid requests (`x402_requests`) and the fund runs, newest first
  A  search QUERY [--n N] [--type auto|fast|deep] [--contents text|highlights|summary]   Exa search, paid (search.py)
  A  contents URL...               Exa contents of up to ten pages, paid
  A  crawl QUERY [--n N] [--scrape]   Firecrawl's x402 search, paid; off unless X402_FIRECRAWL=1

`search`, `contents` and `crawl` spend the wallet's money, so no playbook
reaches them (bin/lib/playbook.py); the mind reaches the first two through
its `web_search` and `read_page` intents (bin/lib/tick.py), each held to
MIND_SEARCHES_PER_DAY. `fund` is the pinned x402-fund job's, never a model's.
"""

from __future__ import annotations

import argparse
from typing import Any

from .. import hand
from . import fund, search


def _valid_utf8(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _ascii_int(what: str):
    def parse(value: str) -> int:
        if not isinstance(value, str):
            raise argparse.ArgumentTypeError(f"{what} is an integer")
        digits = value[1:] if value.startswith("-") and value != "-0" else value
        if not digits or not digits.isascii() or not digits.isdigit():
            raise argparse.ArgumentTypeError(f"{what} is an integer")
        try:
            return int(value)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{what} is an integer") from None

    return parse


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


def _clean_query(query: str) -> str:
    if not isinstance(query, str) or any(
        (ord(ch) < 0x20 and ch not in (" ", "\t")) or 0x7F <= ord(ch) <= 0x9F for ch in query
    ):
        raise hand.Refused("the query must not contain control characters", rule="query")
    return query


def _clean_urls(urls: list[str]) -> list[str]:
    for raw in urls:
        trimmed = raw.strip() if isinstance(raw, str) else ""
        if any(ch.isspace() or ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F for ch in trimmed):
            raise hand.Refused("each url is an http(s) URL without whitespace or control characters", rule="urls")
    return urls


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hands/x402", description="Teeny's x402 rail: funded from its own wallet, paying for web search.")
    verbs = root.add_subparsers(dest="verb")

    def verb(name: str, handler: Any, help: str) -> argparse.ArgumentParser:
        sub = verbs.add_parser(name, help=help)
        sub.set_defaults(handler=handler, takes_body=False)
        return sub

    f = verb("fund", lambda a, _: fund.status() if a.what == "status" else fund.fund(), "top up Base USDC (the pinned job), or `fund status`")
    f.add_argument("what", nargs="?", choices=("status",))
    verb("log", lambda a, _: fund.log(a.max), "paid requests and fund runs, newest first").add_argument(
        "--max", type=_bounded(1, 500, "--max"), default=20)

    s = verb("search", lambda a, _: search.search(_clean_query(a.query), a.n, a.type, a.contents), "web search through Exa, paid over x402")
    s.add_argument("query", metavar="QUERY")
    s.add_argument("--n", type=_ascii_int("--n"), default=5)
    s.add_argument("--type", choices=search.TYPES, default="auto")
    s.add_argument("--contents", choices=search.CONTENTS, default="text")
    verb("contents", lambda a, _: search.contents(_clean_urls(a.urls)), "the text of up to ten pages, through Exa").add_argument(
        "urls", metavar="URL", nargs="+")
    c = verb("crawl", lambda a, _: search.crawl(_clean_query(a.query), a.n, a.scrape), "Firecrawl's x402 search (off by default)")
    c.add_argument("query", metavar="QUERY")
    c.add_argument("--n", type=_ascii_int("--n"), default=5)
    c.add_argument("--scrape", action="store_true")
    return root


def main(argv: list[str]) -> int:
    if not isinstance(argv, (list, tuple)) or not all(_valid_utf8(arg) for arg in argv):
        hand.emit({"ok": False, "error": "bad arguments to hands/x402"})
        return 1
    return hand.run("x402", parser(), list(argv))
