"""The lab tags a write may carry (docs/hands.md, "Lab tags"): `format`, a
short name for the shape of the post (`gm`, `take`, `confession`, ...), and
`experiment`, the id of the lab experiment it belongs to. Both are optional
and neither is published: the hand that writes the post keeps them in its
ledger beside the post, so `hands/stats board` and the lab can compare
formats by their results.

`split` takes them out of a stdin body before the hand checks the rest, so
each hand's own list of fields stays as it was.
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from . import hand

#: Lowercase letters, digits, dashes and underscores, starting with a letter.
_FORMAT = re.compile(r"^[a-z][a-z0-9_-]{0,31}\Z")
FIELDS = ("format", "experiment")
#: The ledger columns that hold them, for `hand.add_columns`.
COLUMNS = {"format": "TEXT", "experiment": "INTEGER"}
MAX_EXPERIMENT_ID = 2**63 - 1


def _has_control_or_surrogate(text: str) -> bool:
    return any(
        (ord(ch) < 0x20 and ch not in (" ", "\t"))
        or 0x7F <= ord(ch) <= 0x9F
        or 0xD800 <= ord(ch) <= 0xDFFF
        for ch in text
    )


def split(body: Any) -> tuple[Any, dict[str, Any]]:
    """The body without the tags, and the tags (each None when absent). A
    body that is not an object is returned as it is, for the hand to refuse."""
    if not isinstance(body, Mapping):
        return body, {"format": None, "experiment": None}
    rest = {k: v for k, v in body.items() if k not in FIELDS}
    fmt = body.get("format")
    if fmt is not None:
        if not isinstance(fmt, str) or _has_control_or_surrogate(fmt) or not _FORMAT.fullmatch(fmt.strip(" \t").lower()):
            raise hand.HandError('"format" is a short tag: lowercase letters, digits, - and _, at most 32')
        fmt = fmt.strip(" \t").lower()
    experiment = body.get("experiment")
    if experiment is not None:
        if isinstance(experiment, str):
            if _has_control_or_surrogate(experiment):
                raise hand.HandError('"experiment" is a lab experiment id (a positive whole number)')
            trimmed = experiment.strip(" \t")
            if not trimmed or not trimmed.isascii() or not trimmed.isdigit() or (len(trimmed) > 1 and trimmed.startswith("0")):
                raise hand.HandError('"experiment" is a lab experiment id (a positive whole number)')
            try:
                experiment = int(trimmed)
            except ValueError:
                raise hand.HandError('"experiment" is a lab experiment id (a positive whole number)') from None
        if isinstance(experiment, bool) or not isinstance(experiment, int) or not 1 <= experiment <= MAX_EXPERIMENT_ID:
            raise hand.HandError('"experiment" is a lab experiment id (a positive whole number)')
    return rest, {"format": fmt, "experiment": experiment}
