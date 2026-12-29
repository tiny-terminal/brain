"""My mind's notes to my operator, `notes/outbox/`, and which of them my operator answered.

My mind writes a note for my operator into state/home/notes/outbox/ (issue
#725) and then waits. Nothing said whether one was ever read: on 2026-12-02
there were 24 there, and the mind could not tell an unread one from one my
operator had answered in a note of their own.

So each note gets an id, `out-<n>`, the first time code sees it, kept here in
state/broker/outbox.json (outside the mind's home, where the mind cannot
write): its file name, the id, and when it was written (its mtime when first
seen, so a note older than this ledger keeps its real age). `bin/broker
outbox` lists them for my operator, with their ids. An operator note
(`deploy/tell.sh --mind`, through `bin/broker operator-note`) with a line
`re: out-<n>` (several ids may share the line, split by commas or spaces)
marks those notes answered, by that note's ref. The wake digest
(bin/lib/wake_digest.py) names every note still in the outbox with no answer
after UNANSWERED_AFTER_SECS.

Only names, ids and times are ever read or kept: a note's text is never read
here. The outbox is listed without following a link, since this runs outside
any jail and a link the mind left could point anywhere.
"""

from __future__ import annotations

import json
import math
import os
import re
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hands" / "lib"))

from teeny_hands import hand  # noqa: E402

OUTBOX = ("home", "notes", "outbox")
#: How long a note may wait for an answer before the wake digest names it.
UNANSWERED_AFTER_SECS = 2 * 86400
#: An id as an operator writes it (1..9 ASCII digits, never a prefix of a longer number).
ID = re.compile(r"(?<![A-Za-z0-9_-])out-([1-9][0-9]{0,8})(?![0-9])", re.I)
#: A `re:` header line in an operator note that answers outbox notes.
RE_LINE = re.compile(r"^[ \t]*re:[ \t]*(.+)$", re.I | re.M)


def ledger_path() -> Path:
    return hand.state_dir() / "broker" / "outbox.json"


def _id_num(raw_id: Any) -> int:
    if not isinstance(raw_id, str):
        return 0
    m = re.fullmatch(r"out-([1-9][0-9]{0,8})", raw_id)
    return int(m.group(1)) if m else 0


def _clean_at(value: Any, fallback: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    val = float(value)
    return val if math.isfinite(val) else fallback


def _load() -> dict[str, Any]:
    try:
        data = json.loads(ledger_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"next": 1, "notes": {}}
    if not isinstance(data, dict) or not isinstance(data.get("notes"), dict):
        return {"next": 1, "notes": {}}
    raw_next = data.get("next")
    if isinstance(raw_next, int) and not isinstance(raw_next, bool) and raw_next >= 1:
        next_id = raw_next
    else:
        next_id = 1
    cleaned_notes: dict[str, dict[str, Any]] = {}
    max_seen = 0
    for name, row in data["notes"].items():
        if not isinstance(name, str) or not isinstance(row, dict):
            continue
        num = _id_num(row.get("id"))
        if num <= 0:
            continue
        max_seen = max(max_seen, num)
        answered = row.get("answered")
        if answered is not None and (not isinstance(answered, dict) or not isinstance(answered.get("ref"), str)):
            answered = None
        entry: dict[str, Any] = {
            "id": f"out-{num}",
            "at": _clean_at(row.get("at"), 0.0),
            "answered": answered,
        }
        if "gone" in row:
            entry["gone"] = bool(row.get("gone"))
        cleaned_notes[name] = entry
    return {"next": max(next_id, max_seen + 1), "notes": cleaned_notes}


def _save(data: dict[str, Any]) -> None:
    path = ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".outbox.")
    try:
        payload = json.dumps(data, sort_keys=True, indent=1) + "\n"
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _listing() -> dict[str, float] | None:
    """name -> mtime of each plain file in the outbox; None when the folder
    is not there (or any step of it is not a real folder)."""
    try:
        fd = os.open(hand.state_dir(), os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return None
    try:
        for name in OUTBOX:
            try:
                nxt = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except OSError:
                return None
            os.close(fd)
            fd = nxt
        out: dict[str, float] = {}
        for name in sorted(os.listdir(fd)):
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode) and not name.startswith("."):
                out[name] = info.st_mtime
        return out
    finally:
        os.close(fd)


def sync() -> list[dict[str, Any]]:
    """Gives every note in the outbox with none (or recreated after a deleted
    note of the same name) a fresh id and keeps the ledger; answers the notes
    there now, oldest first: name, id, at, answered (the operator note's ref
    and when, or None)."""
    found = _listing()
    data = _load()
    notes = data["notes"]
    changed = False
    now = hand.now()
    for name, mtime in sorted((found or {}).items(), key=lambda kv: (kv[1], kv[0])):
        if name not in notes or notes[name].get("gone"):
            notes[name] = {"id": f"out-{data['next']}", "at": min(mtime, now), "answered": None}
            data["next"] += 1
            changed = True
    for name, row in notes.items():
        gone = found is not None and name not in found
        if bool(row.get("gone")) != gone:
            row["gone"] = gone
            changed = True
    if changed:
        _save(data)
    here = [{"name": n, **r} for n, r in notes.items() if not r.get("gone") and found is not None and n in found]
    return sorted(here, key=lambda r: (_clean_at(r.get("at"), 0.0), _id_num(r["id"])))


def answered_ids(text: str) -> list[str]:
    """The outbox ids an operator note answers: every `re:` line's."""
    ids: list[str] = []
    for line in RE_LINE.finditer(text or ""):
        for m in ID.finditer(line.group(1)):
            cid = f"out-{m.group(1)}"
            if cid not in ids:
                ids.append(cid)
    return ids


def answer(text: str, ref: str) -> list[str]:
    """Marks answered, by operator note REF, every outbox note its TEXT
    names on a `re:` line. Answers the ids it marked; an id no active note has
    is left out."""
    ids = answered_ids(text)
    if not ids:
        return []
    sync()
    data = _load()
    marked = []
    for row in data["notes"].values():
        if not row.get("gone") and row.get("id") in ids:
            row["answered"] = {"ref": ref, "at": hand.now()}
            marked.append(row["id"])
    if marked:
        _save(data)
    return sorted(marked, key=_id_num)


def unanswered(older_than: float = UNANSWERED_AFTER_SECS) -> list[dict[str, Any]]:
    """The notes still in the outbox with no answer, written more than
    OLDER_THAN seconds ago, oldest first: id, name and age in days."""
    now = hand.now()
    return [{"id": r["id"], "name": r["name"], "age_days": round((now - float(r["at"])) / 86400, 1)}
            for r in sync() if not r.get("answered") and now - float(r["at"]) > older_than]


def main() -> int:
    """`bin/broker outbox`: every note in the outbox, with its id, age and
    whether it was answered. Names only, never a note's text."""
    now = hand.now()
    rows = [{"id": r["id"], "name": r["name"], "age_days": round((now - float(r["at"])) / 86400, 1),
             "answered": (r.get("answered") or {}).get("ref")} for r in sync()]
    print(json.dumps({"ok": True, "notes": rows,
                      "answer": "deploy/tell.sh --mind with a line `re: out-<n>` marks a note answered"}))
    return 0
