"""A read-through cache in state/hands.db, for the hands that came after
hands/gh (which keeps its own `gh_cache`): one table per hand, keyed on a
digest of the kind, the arguments and the hand's key (another key can see
other things). A store that cannot be read or written is a miss, never a
failed read; an error is never cached; writes never come near it."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import sys
from typing import Any, Callable, Mapping

from . import hand

_MISS = object()
_TABLE = re.compile(r"^[a-z][a-z0-9_]*_cache\Z")


def _reject_nonfinite(token: str) -> Any:
    raise ValueError(f"non-finite JSON constant {token!r}")


class ReadCache:
    """`table` (`<hand>_cache`), the secret whose digest scopes it, the TTL of
    each kind in seconds, and the setting that turns it off."""

    def __init__(self, table: str, key_setting: str, ttl: Mapping[str, float], enabled_setting: str) -> None:
        if not isinstance(table, str) or not _TABLE.fullmatch(table):
            raise ValueError(f"bad cache table name {table!r}")
        self.table = table
        self.key_setting = key_setting
        self.ttl = dict(ttl)
        self.enabled_setting = enabled_setting
        self.schema = (
            f"CREATE TABLE IF NOT EXISTS {table} (key TEXT PRIMARY KEY, kind TEXT NOT NULL,"
            " value TEXT NOT NULL, expires_at REAL NOT NULL);"
        )

    def _key(self, kind: str, parts: tuple[Any, ...]) -> str:
        secret = (hand.setting(self.key_setting) or "").encode("utf-8", "surrogatepass")
        scope = hashlib.sha256(secret).hexdigest()[:16]
        raw = json.dumps([kind, scope, *parts], default=str)
        return f"{kind}:{hashlib.sha256(raw.encode('utf-8', 'surrogatepass')).hexdigest()[:32]}"

    def _warn(self, message: str) -> None:
        print(f"hands/{self.table[: -len('_cache')]}: {message}", file=sys.stderr)

    def _read(self, key: str) -> Any:
        try:
            now = hand.now()
            if not math.isfinite(now):
                raise ValueError("non-finite clock")
            conn = hand.open_db(self.schema)
            try:
                row = conn.execute(
                    f"SELECT value FROM {self.table} WHERE key = ? AND expires_at > ?", (key, now)
                ).fetchone()
            finally:
                conn.close()
            if row is None:
                return _MISS
            if not isinstance(row[0], (str, bytes, bytearray)):
                raise TypeError("cached value is not text")
            return json.loads(row[0], parse_constant=_reject_nonfinite)
        except (sqlite3.Error, OSError, TypeError, ValueError) as exc:
            self._warn(f"cache unreadable ({type(exc).__name__}); asking the service")
            return _MISS

    def _write(self, key: str, kind: str, value: Any) -> None:
        try:
            ttl = self.ttl[kind]
            if isinstance(ttl, bool) or not isinstance(ttl, (int, float)) or not math.isfinite(ttl):
                raise ValueError(f"bad cache ttl for {kind!r}")
            if ttl <= 0:
                return
            encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
            at = hand.now()
            expires_at = at + float(ttl)
            if not (math.isfinite(at) and math.isfinite(expires_at)):
                raise ValueError("non-finite cache expiry")
            conn = hand.open_db(self.schema)
            try:
                conn.execute(
                    f"INSERT OR REPLACE INTO {self.table} (key, kind, value, expires_at) VALUES (?, ?, ?, ?)",
                    (key, kind, encoded, expires_at),
                )
                conn.execute(f"DELETE FROM {self.table} WHERE expires_at <= ?", (at,))
            finally:
                conn.close()
        except (sqlite3.Error, OSError, TypeError, ValueError, KeyError, OverflowError) as exc:
            self._warn(f"could not cache ({type(exc).__name__})")

    def cached(self, kind: str, parts: tuple[Any, ...], fetch: Callable[[], Any]) -> Any:
        """`fetch()`'s answer, from the store while it is fresh."""
        if not hand.flag(self.enabled_setting, True):
            return fetch()
        key = self._key(kind, parts)
        hit = self._read(key)
        if hit is not _MISS:
            return hit
        value = fetch()
        self._write(key, kind, value)
        return value
