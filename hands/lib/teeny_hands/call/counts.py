"""The call log (`call_log` in state/hands.db) and the day's caps it counts.

One row a call, whatever became of it: the service, the method, the path,
read or write, whether it was sent, the outcome, the service's status and a
reason clipped to DETAIL_CHARS. Never the body, the query or the key.

The caps are settings in secrets/teeny.env, per service:

  CALL_<SERVICE>_READS_PER_DAY    GETs a UTC day (default 0: off; at most 5000)
  CALL_<SERVICE>_WRITES_PER_DAY   every other method  (default 0: off; at most 500)

A call counts once it is sent: its row is written, `sent` = 1, in the same
transaction that finds the day's count under the cap, so two calls at once
cannot both take the last one. A call refused before that (a rule, the
guard, a rehearsed write) spends nothing; one the service failed was sent,
and counts.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from .. import hand
from .services import MAX_READS_PER_DAY, MAX_WRITES_PER_DAY, Service

_SURROGATE = re.compile(r"[\ud800-\udfff]")
_SQLITE_I64_MIN = -(1 << 63)
_SQLITE_I64_MAX = (1 << 63) - 1
KINDS = ("read", "write")

SCHEMA = """
CREATE TABLE IF NOT EXISTS call_log (
  id INTEGER PRIMARY KEY,
  at REAL NOT NULL,
  service TEXT NOT NULL,
  method TEXT,
  path TEXT,
  kind TEXT,
  sent INTEGER NOT NULL DEFAULT 0,
  outcome TEXT NOT NULL,
  status INTEGER,
  detail TEXT
);
CREATE INDEX IF NOT EXISTS call_log_day ON call_log (service, kind, sent, at);
"""

DETAIL_CHARS = 200
SERVICE_CHARS = 40


def db() -> sqlite3.Connection:
    return hand.open_db(SCHEMA)


#: What a service gets a UTC day when secrets/teeny.env names no number: a
#: listed service works without a setting, and 0 there turns it off.
DEFAULT_READS_PER_DAY = 500
DEFAULT_WRITES_PER_DAY = 50


def _scrub(value: str) -> str:
    return _SURROGATE.sub("\ufffd", value)


def _opt_str(value: Any, cap: int | None = None) -> str | None:
    if not isinstance(value, str):
        return None
    clean = _scrub(value)
    return clean[:cap] if cap is not None else clean


def limit(svc: Service, kind: str) -> tuple[str, int]:
    """The setting that caps KIND ("read" or "write") on SVC, and its value."""
    if kind not in KINDS:
        raise ValueError(f"unknown call kind: {kind!r}")
    if kind == "read":
        return svc.reads_setting, hand.number(svc.reads_setting, DEFAULT_READS_PER_DAY, 0, MAX_READS_PER_DAY)
    return svc.writes_setting, hand.number(svc.writes_setting, DEFAULT_WRITES_PER_DAY, 0, MAX_WRITES_PER_DAY)


def _sent_today(conn: sqlite3.Connection, svc: Service, kind: str) -> int:
    row = conn.execute("SELECT COUNT(*) FROM call_log WHERE service = ? AND kind = ? AND sent = 1 AND at >= ?",
                       (_scrub(svc.name), kind, hand.day_start())).fetchone()
    return int(row[0])


def _check(conn: sqlite3.Connection, svc: Service, kind: str) -> None:
    setting, most = limit(svc, kind)
    plural = "reads" if kind == "read" else "writes"
    if most == 0:
        raise hand.Refused(f"{plural} on {svc.name} are off ({setting} is 0 or unset in secrets/teeny.env)",
                           rule="cap")
    if _sent_today(conn, svc, kind) >= most:
        raise hand.Refused(f"today's {most} {plural} on {svc.name} are spent ({setting}); the count starts again "
                           "at 00:00 UTC", rule="cap")


def check(svc: Service, kind: str) -> None:
    """Refused when KIND is off on SVC or today's are spent; counts nothing."""
    conn = db()
    try:
        _check(conn, svc, kind)
    finally:
        conn.close()


def reserve(svc: Service, kind: str, method: str, path: str) -> int:
    """Counts one call as sent, under the cap, and answers its row."""
    clean_method = _opt_str(method)
    clean_path = _opt_str(path)
    conn = db()
    try:
        with hand.transaction(conn):
            _check(conn, svc, kind)
            cur = conn.execute("INSERT INTO call_log (at, service, method, path, kind, sent, outcome) "
                               "VALUES (?, ?, ?, ?, ?, 1, 'sending')",
                               (hand.now(), _scrub(svc.name), clean_method, clean_path, kind))
            return int(cur.lastrowid)
    finally:
        conn.close()


def record(row: dict[str, Any], outcome: str, detail: str | None = None, status: int | None = None) -> None:
    """ROW's outcome: the row reserve wrote when it has an `id`, else a new
    row for a call that was never sent."""
    if not isinstance(row, dict):
        row = {}
    clean_outcome = _scrub(outcome if isinstance(outcome, str) else str(outcome or "error"))
    clean_detail = _scrub(detail if isinstance(detail, str) else str(detail))[:DETAIL_CHARS] if detail not in (None, "") else None
    clean_status = (status if isinstance(status, int) and not isinstance(status, bool)
                    and _SQLITE_I64_MIN <= status <= _SQLITE_I64_MAX else None)
    row_id = row.get("id")
    valid_id = isinstance(row_id, int) and not isinstance(row_id, bool) and 0 < row_id <= _SQLITE_I64_MAX
    conn = db()
    try:
        if valid_id:
            conn.execute("UPDATE call_log SET outcome = ?, status = ?, detail = ? WHERE id = ?",
                         (clean_outcome, clean_status, clean_detail, row_id))
        else:
            raw_service = row.get("service")
            service = _scrub(raw_service if isinstance(raw_service, str) and raw_service else str(raw_service or "?"))[:SERVICE_CHARS]
            kind = row.get("kind") if row.get("kind") in KINDS else None
            conn.execute("INSERT INTO call_log (at, service, method, path, kind, sent, outcome, status, detail) "
                         "VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)",
                         (hand.now(), service, _opt_str(row.get("method")),
                          _opt_str(row.get("path")), kind, clean_outcome, clean_status, clean_detail))
    finally:
        conn.close()
