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
_FORMAT = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
#: The same tag before it is lowered: plain ASCII letters only, so a
#: look-alike like the Kelvin sign (which lowers to "k") is not a tag.
_FORMAT_RAW = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")
#: An experiment id is kept in an INTEGER ledger column.
_EXPERIMENT_MAX = 2**63 - 1
FIELDS = ("format", "experiment")
#: The ledger columns that hold them, for `hand.add_columns`.
COLUMNS = {"format": "TEXT", "experiment": "INTEGER"}


def split(body: Any) -> tuple[Any, dict[str, Any]]:
    """The body without the tags, and the tags (each None when absent). A
    body that is not an object is returned as it is, for the hand to refuse."""
    if not isinstance(body, Mapping):
        return body, {"format": None, "experiment": None}
    rest = {k: v for k, v in body.items() if k not in FIELDS}
    fmt = body.get("format")
    if fmt is not None:
        if not isinstance(fmt, str) or not _FORMAT_RAW.match(fmt.strip()) \
                or not _FORMAT.match(fmt.strip().lower()):
            raise hand.HandError('"format" is a short tag: lowercase letters, digits, - and _, at most 32')
        fmt = fmt.strip().lower()
    experiment = body.get("experiment")
    if experiment is not None:
        if isinstance(experiment, str) and re.fullmatch(r"[0-9]+", experiment.strip()):
            # Plain digits only: isdecimal()/int() would also read
            # Arabic-Indic or fullwidth digits as an id, and a digit
            # string past Python's conversion limit would crash here
            # instead of being refused like any other bad tag.
            digits = experiment.strip().lstrip("0") or "0"
            experiment = int(digits) if len(digits) <= 19 else _EXPERIMENT_MAX + 1
        if isinstance(experiment, bool) or not isinstance(experiment, int) \
                or not 1 <= experiment <= _EXPERIMENT_MAX:
            raise hand.HandError('"experiment" is a lab experiment id (a positive whole number)')
    return rest, {"format": fmt, "experiment": experiment}
