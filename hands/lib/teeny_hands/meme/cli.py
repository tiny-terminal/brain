"""The verbs of hands/meme (docs/hands.md, "meme").

  A  caption {image, top?, bottom?, style?, alt?}     words drawn on one picture: meme-<id>.jpg|png
  A  comic {panels: [{image, caption?}], layout?, captions?, alt?}
                                                      2 to 4 pictures in one frame, lettered: comic-<id>.jpg|png
  R  templates [--query WORDS] [--max N]               known meme templates {id, name, lines, overlays, keywords, example}
  A  template {template, lines, teeny?, alt?}         a known template lettered by memegen, Teeny pasted in: meme-<id>.png|jpg
  R  gif-search QUERY [--max N]                       Giphy candidates {id, title, url, rating} for a post's gif_id
  R  list [--max N]                                   the memes and comics made, newest first
  R  get ID                                           one

`templates` and `template` need the memegen service (MEMEGEN_URL,
templates.py); the service down is an `ok: false`, and the captioner and
the comics do not need it.

Making a meme or a comic costs nothing and publishes nothing: a post
attaches the file through `hands/x upload --file PATH --alt TEXT`, and a
GIF by its id through `gif_id` on `hands/x post`.
"""

from __future__ import annotations

import argparse
from typing import Any

from .. import hand
from . import giphy, memes, templates

_MAX_TEMPLATE_QUERY_LEN = 200


def _has_control_or_surrogate(value: str) -> bool:
    return any(
        ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F or 0xD800 <= ord(ch) <= 0xDFFF
        for ch in value
    )


def _has_nul_or_surrogate(value: Any) -> bool:
    if isinstance(value, str):
        return any(ch == "\x00" or 0xD800 <= ord(ch) <= 0xDFFF for ch in value)
    if isinstance(value, dict):
        return any(_has_nul_or_surrogate(k) or _has_nul_or_surrogate(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_nul_or_surrogate(item) for item in value)
    return False


def _clean_body(body: Any) -> Any:
    if _has_nul_or_surrogate(body):
        raise hand.HandError("stdin contains invalid NUL or surrogate characters")
    return body


def _bounded(low: int, high: int, what: str):
    def parse(value: str) -> int:
        neg = low < 0 and value.startswith("-")
        digits = value[1:] if neg else value
        if not digits or not digits.isascii() or not digits.isdigit():
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}")
        if neg and all(ch == "0" for ch in digits):
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}")
        try:
            number = int(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}") from exc
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"{what} is {low}..{high}")
        return number

    return parse


def _template_query(value: str) -> str:
    if _has_control_or_surrogate(value):
        raise argparse.ArgumentTypeError(f"--query is 1..{_MAX_TEMPLATE_QUERY_LEN} printable characters")
    text = value.strip()
    if not text or len(text) > _MAX_TEMPLATE_QUERY_LEN:
        raise argparse.ArgumentTypeError(f"--query is 1..{_MAX_TEMPLATE_QUERY_LEN} printable characters")
    return text


def _gif_search(query: str, limit: int) -> dict[str, Any]:
    if _has_control_or_surrogate(query):
        raise hand.Refused("gif-search query contains control or surrogate characters", rule="query")
    return giphy.search(query, limit)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hands/meme", description="Teeny's memes, comics and reaction GIFs.")
    verbs = root.add_subparsers(dest="verb")

    def verb(name: str, handler, help: str, body: bool = False) -> argparse.ArgumentParser:
        sub = verbs.add_parser(name, help=help)
        sub.set_defaults(handler=handler, takes_body=body)
        return sub

    verb("caption", lambda a, body: memes.caption(_clean_body(body)), "words drawn on one picture (JSON on stdin)", body=True)
    verb("comic", lambda a, body: memes.comic(_clean_body(body)), "2 to 4 pictures in one frame, lettered (JSON on stdin)", body=True)
    listing = verb("templates", lambda a, _: templates.listing(a.query, a.max),
                   "known meme templates, from the memegen service")
    listing.add_argument("--query", type=_template_query, default=None)
    listing.add_argument("--max", type=_bounded(1, templates.DEFAULT_LISTED, "--max"), default=templates.DEFAULT_LISTED)
    verb("template", lambda a, body: templates.render(_clean_body(body)), "a known meme template, lettered (JSON on stdin)",
         body=True)
    searching = verb("gif-search", lambda a, _: _gif_search(a.query, a.max), "reaction GIFs on Giphy, rated g or pg")
    searching.add_argument("query")
    searching.add_argument("--max", type=_bounded(1, giphy.MAX_RESULTS, "--max"), default=giphy.DEFAULT_RESULTS)
    verb("list", lambda a, _: memes.listing(a.max), "the memes and comics made, newest first").add_argument(
        "--max", type=_bounded(1, 100, "--max"), default=20
    )
    verb("get", lambda a, _: memes.get(a.id), "one meme or comic").add_argument(
        "id", type=_bounded(1, 2**62, "ID"), metavar="ID"
    )
    return root


def main(argv: list[str]) -> int:
    return hand.run("meme", parser(), argv)
