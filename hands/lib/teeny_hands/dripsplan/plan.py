"""Build and serialize validated Drips call plans (teeny_hands.dripsplan.plan)."""
from __future__ import annotations

import json
import os
from typing import Any
import unicodedata

from teeny_hands.dripsplan import config

_INVISIBLE_FILLERS = frozenset(
    {"\u115f", "\u1160", "\u17b4", "\u17b5", "\u180e", "\u2800", "\u3164", "\uffa0"}
)


def _is_variation_selector(code: int) -> bool:
    return 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF


def _has_bad_char(value: str) -> bool:
    if not value.strip() or not value.isprintable():
        return True
    has_visible_base = False
    for ch in value:
        code = ord(ch)
        cat = unicodedata.category(ch)
        if (
            code < 0x20
            or 0x7F <= code <= 0x9F
            or 0xD800 <= code <= 0xDFFF
            or ch in _INVISIBLE_FILLERS
            or _is_variation_selector(code)
            or cat in ("Cf", "Cc", "Cs", "Zl", "Zp")
        ):
            return True
        if not ch.isspace() and cat not in ("Mn", "Mc", "Me"):
            has_visible_base = True
    return not has_visible_base


def _clean_path(path: Any) -> str:
    if isinstance(path, (str, os.PathLike)):
        try:
            raw = os.fspath(path)
        except Exception:
            raise config.ConfigError(["invalid config path"]) from None
        if isinstance(raw, str) and raw and not _has_bad_char(raw):
            return raw
    raise config.ConfigError(["invalid config path"])


def _clean_source(source: Any) -> str:
    if isinstance(source, (str, os.PathLike)):
        try:
            raw = os.fspath(source)
        except Exception:
            raise config.ConfigError(["invalid config source"]) from None
        if isinstance(raw, str) and raw and not _has_bad_char(raw):
            return raw
    raise config.ConfigError(["invalid config source"])


def emit(doc: Any, source: Any = "<config>") -> dict[str, Any]:
    """Validate `doc` and emit the deterministic ordered call plan."""
    label = _clean_source(source)
    validated = config.validate(doc, label)
    return config.emit(validated, label)


def plan(path: Any, source: Any = None) -> dict[str, Any]:
    """Read and validate a config file (str or PathLike), then emit its call plan."""
    path_str = _clean_path(path)
    label = _clean_source(path_str if source is None else source)
    doc = config.read(path_str)
    return emit(doc, label)


def write_json(value: Any) -> str:
    """Deterministic strict RFC 8259 JSON: sorted keys, fixed separators, no NaN/Inf or lone surrogates."""
    json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-16-le", "surrogatepass").decode("utf-16-le")
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
