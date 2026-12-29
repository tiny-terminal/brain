"""hands/chan: 4chan, read only (docs/hands.md, "chan").

Teeny never posts to 4chan: its API (https://github.com/4chan/4chan-API) is
read only and needs no key. What it reads there is raw material for the
backroom and the studio: an anonymous stranger's conspiracy, theory or
premise, to collide with an idea of Teeny's own. It is never a fact, never
quoted, never credited.

  client  where the API is, the boards Teeny may read, and the one-a-second pace
  reads   the read verbs, through the read cache (`chan_cache`); 4chan's HTML as
          text; every post screened by the guard's lexicon before it leaves
  cli     the verbs
"""
from __future__ import annotations

from collections.abc import Sequence
import itertools
import sys
from typing import Any
import unicodedata

__all__ = ["boards", "catalog", "main", "sparks", "thread"]

_MAX_SEED_LEN = 128
_MAX_BOARDS_LEN = 256
_MAX_BOARD_ITEMS = 32
_MAX_ARGV_LEN = 32
_INVISIBLE_FILLERS = frozenset(
    {"\u115f", "\u1160", "\u17b4", "\u17b5", "\u180e", "\u2800", "\u3164", "\uffa0"}
)


class _TruthyApiProxy:
    """Preserves falsy custom api objects across downstream `api or client.api()` checks."""

    __slots__ = ("_api",)

    def __init__(self, api: Any) -> None:
        self._api = api

    def __bool__(self) -> bool:
        return True

    def call(self, *args: Any, **kwargs: Any) -> Any:
        return self._api.call(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._api, name)


def _is_variation_selector(code: int) -> bool:
    return 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF


def _has_control_or_surrogate(value: str) -> bool:
    return any(
        ord(ch) < 32 or ord(ch) == 127 or 0x80 <= ord(ch) <= 0x9F or 0xD800 <= ord(ch) <= 0xDFFF
        for ch in value
    )


def _has_bad_or_invisible_text(value: str) -> bool:
    if _has_control_or_surrogate(value) or not value.isprintable():
        return True
    has_visible_base = False
    for ch in value:
        code = ord(ch)
        cat = unicodedata.category(ch)
        if ch in _INVISIBLE_FILLERS or _is_variation_selector(code) or cat in ("Cf", "Cc", "Cs", "Zl", "Zp"):
            return True
        if not ch.isspace() and cat not in ("Mn", "Mc", "Me"):
            has_visible_base = True
    return not has_visible_base


def _coerce_api(api: Any) -> Any:
    from .. import hand

    if api is None:
        return None
    if not callable(getattr(api, "call", None)):
        raise hand.HandError("api must provide a callable call method")
    if not bool(api):
        return _TruthyApiProxy(api)
    return api


def _require_int_in_range(value: Any, low: int, high: int, name: str) -> int:
    from .. import hand

    if isinstance(value, bool) or not isinstance(value, int) or value < low or value > high:
        raise hand.HandError(f"{name} must be an integer in {low}..{high}")
    return value


def _clean_boards(boards_value: Any) -> str | None:
    from .. import hand

    if boards_value is None:
        return None
    if (
        not isinstance(boards_value, str)
        or len(boards_value) > _MAX_BOARDS_LEN
        or not boards_value.strip()
        or _has_bad_or_invisible_text(boards_value)
    ):
        raise hand.HandError("boards must name one or more comma-separated printable boards")
    raw_parts = boards_value.split(",")
    if len(raw_parts) > _MAX_BOARD_ITEMS:
        raise hand.HandError("boards lists too many board entries")
    parts = [part.strip() for part in raw_parts]
    if any(not part or _has_bad_or_invisible_text(part) for part in parts):
        raise hand.HandError("boards must not contain empty board entries")
    return ",".join(dict.fromkeys(parts))


def _clean_seed(seed: Any) -> str | None:
    from .. import hand

    if seed is None:
        return None
    if (
        not isinstance(seed, str)
        or not seed
        or not seed.strip()
        or len(seed) > _MAX_SEED_LEN
        or _has_bad_or_invisible_text(seed)
    ):
        raise hand.HandError(f"seed is 1..{_MAX_SEED_LEN} printable characters")
    return seed


def boards() -> dict[str, Any]:
    from . import reads

    return reads.boards()


def catalog(board: Any, max_results: int = 15, *, api: Any = None) -> dict[str, Any]:
    from . import reads

    resolved_api = _coerce_api(api)
    limit = _require_int_in_range(max_results, 1, 50, "max_results")
    return reads.catalog(board, limit, api=resolved_api)


def thread(board: Any, no: Any, max_posts: int = 20, *, api: Any = None) -> dict[str, Any]:
    from . import reads

    resolved_api = _coerce_api(api)
    limit = _require_int_in_range(max_posts, 1, 100, "max_posts")
    return reads.thread(board, no, limit, api=resolved_api)


def sparks(
    boards_value: str | None = None,
    max_results: int = 3,
    seed: str | None = None,
    *,
    per_board: int = 40,
    api: Any = None,
) -> dict[str, Any]:
    from . import reads

    resolved_api = _coerce_api(api)
    clean_b = _clean_boards(boards_value)
    limit = _require_int_in_range(max_results, 1, 20, "max_results")
    clean_s = _clean_seed(seed)
    pool_limit = _require_int_in_range(per_board, 1, 100, "per_board")
    return reads.sparks(clean_b, limit, seed=clean_s, per_board=pool_limit, api=resolved_api)


def main(argv: Sequence[str] | None = None) -> int:
    from . import cli

    if argv is None:
        return cli.main(sys.argv[1:])
    if isinstance(argv, (str, bytes, bytearray, memoryview, range)) or not isinstance(argv, Sequence):
        return cli.main(None)  # type: ignore[arg-type]
    bounded = list(itertools.islice(argv, _MAX_ARGV_LEN + 1))
    if len(bounded) > _MAX_ARGV_LEN:
        return cli.main(None)  # type: ignore[arg-type]
    return cli.main(bounded)
