"""The verbs of hands/chart (docs/hands.md, "chart").

  R  read [--coin COIN] [--days N]
       fetch the candles, draw the PNG, answer the numbers a post may quote.
       A post attaches the PNG at `path` and quotes only the numbers here:
       last_close, change_pct, high, low. No key, no wallet, no trade.

Defaults: the solana token Teeny holds (CoinGecko id tiny-humans-ai; the bare id "tiny" is a different asset), over the last 7 days.
"""

from __future__ import annotations

import argparse
from typing import Any

from .. import hand
from . import candles, render


_MAX_COIN_LEN = 64


def _coin(value: str) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= _MAX_COIN_LEN
        or not (value[0].isascii() and value[0].isalnum())
        or not all(ch.isascii() and (ch.isalnum() or ch in "-_") for ch in value)
    ):
        raise argparse.ArgumentTypeError("--coin is a bare name: ASCII letters, digits, - and _")
    return value


DAYS = (1, 7, 14, 30, 90, 180, 365)


def _days(value: str) -> int:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 3
        or value.startswith("0")
        or not value.isascii()
        or not value.isdigit()
    ):
        raise argparse.ArgumentTypeError(f"--days is one of {', '.join(map(str, DAYS))}")
    number = int(value)
    if number not in DAYS:
        raise argparse.ArgumentTypeError(f"--days is one of {', '.join(map(str, DAYS))}")
    return number


def _read(args: argparse.Namespace, _body: Any) -> dict[str, Any]:
    try:
        coin = _coin(args.coin)
    except argparse.ArgumentTypeError as exc:
        raise hand.Refused(f"chart: {exc}") from None
    if isinstance(args.days, bool) or not isinstance(args.days, int) or args.days not in DAYS:
        raise hand.Refused(f"chart: --days is one of {', '.join(map(str, DAYS))}")
    target = render.path_for(coin, args.days)
    fetched = candles.fetch(coin, args.days)
    out = render.render(candles.rows(coin, args.days), target)
    return {**out, "coin": fetched["coin"], "days": fetched["days"]}


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hands/chart", description="The candles of the token Teeny holds, drawn.")
    verbs = root.add_subparsers(dest="verb")

    def verb(name: str, handler: Any, help: str) -> argparse.ArgumentParser:
        sub = verbs.add_parser(name, help=help)
        sub.set_defaults(handler=handler, takes_body=False)
        return sub

    read = verb("read", _read, "fetch, render, and answer the numbers a post may quote")
    read.add_argument("--coin", type=_coin, default="tiny-humans-ai")
    read.add_argument("--days", type=_days, default=7)
    return root


def main(argv: list[str]) -> int:
    return hand.run("chart", parser(), argv)
