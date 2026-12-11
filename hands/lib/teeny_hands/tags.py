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
import unicodedata
from typing import Any, Mapping

from . import hand

#: Lowercase letters, digits, dashes and underscores, starting with a letter.
_FORMAT = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
FIELDS = ("format", "experiment")
#: The ledger columns that hold them, for `hand.add_columns`.
COLUMNS = {"format": "TEXT", "experiment": "INTEGER"}
#: The largest experiment id the ledger's INTEGER column can hold.
_MAX_EXPERIMENT = 2**63 - 1


def split(body: Any) -> tuple[Any, dict[str, Any]]:
    """The body without the tags, and the tags (each None when absent). A
    body that is not an object is returned as it is, for the hand to refuse."""
    if not isinstance(body, Mapping):
        return body, {"format": None, "experiment": None}
    rest = {k: v for k, v in body.items() if k not in FIELDS}
    fmt = body.get("format")
    if fmt is not None:
        if not isinstance(fmt, str) or not _FORMAT.match(fmt.strip().lower()):
            raise hand.HandError('"format" is a short tag: lowercase letters, digits, - and _, at most 32')
        fmt = fmt.strip().lower()
    experiment = body.get("experiment")
    if experiment is not None:
        if isinstance(experiment, str) and experiment.strip().isdecimal():
            # Refuse an over-long digit string before int(): past Python's
            # digit limit int() raises ValueError, and a bad tag is a
            # HandError before anything is sent, not a traceback.
            digits = "".join(str(unicodedata.digit(ch)) for ch in experiment.strip()).lstrip("0") or "0"
            experiment = int(digits) if len(digits) <= len(str(_MAX_EXPERIMENT)) else _MAX_EXPERIMENT + 1
        # The ledger column is a SQLite INTEGER: an id past its range
        # cannot be kept beside the write, so it is a bad tag here --
        # not a post that goes out and then cannot be recorded.
        if isinstance(experiment, bool) or not isinstance(experiment, int) or not 1 <= experiment <= _MAX_EXPERIMENT:
            raise hand.HandError('"experiment" is a lab experiment id (a positive whole number)')
    return rest, {"format": fmt, "experiment": experiment}
