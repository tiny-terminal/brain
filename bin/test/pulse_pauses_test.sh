#!/usr/bin/env bash
# The pulse's X pause mirror reads the hand's credit ledger, distinguishes an
# open lane from an unreadable one, and never turns a read failure into a
# failed pulse. No network, X credentials, or core needed.
#
#   bin/test/pulse_pauses_test.sh
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
scratch="$(mktemp -d "${TMPDIR:-/tmp}/teeny-pulse-pauses.XXXXXX")"
trap 'rm -rf "$scratch"' EXIT

failures=0
pass() { printf 'ok   %s\n' "$1"; }
fail() { printf 'FAIL %s\n' "$1" >&2; failures=$((failures + 1)); }
check() { local name="$1"; shift; if "$@"; then pass "$name"; else fail "$name"; fi; }

export TEENY_NOW=1794484800
unset TEENY_STATE OPENHUMAN_WORKSPACE

# Each case gets a fresh root. The Python fixture uses credit.py's schema and
# calls pulse.pulse() itself, so the exit-0 contract is covered as well as the
# JSON shape. A locked store is simulated without SQLite's busy-timeout sleep.
case_root="$scratch/case"
run_case() {
  local name="$1" mode="$2"
  rm -rf "$case_root"
  mkdir -p "$case_root/state"
  if TEENY_ROOT="$case_root" PAUSE_CASE="$mode" python3 - "$repo" >"$scratch/$name.json" 2>"$scratch/$name.err" <<'PY'
import json
import os
import sqlite3
import sys
from pathlib import Path
from unittest import mock

repo = Path(sys.argv[1])
sys.path.insert(0, str(repo / "bin" / "lib"))
import pulse
from teeny_hands.x import credit

now = 1794484800.0
mode = os.environ["PAUSE_CASE"]
root = Path(os.environ["TEENY_ROOT"])

# No second SQL query belongs in pulse: its only pause-ledger access is the
# credit module's own status() reader. The docstring may name the table.
source = (repo / "bin" / "lib" / "pulse.py").read_text()
assert "credit.status()" in source
assert "SELECT" not in source[source.index("def pauses()"):source.index("def pulse(")]

if mode == "import-fails":
    real_import = __import__
    def no_credit(name, *args, **kwargs):
        if name == "teeny_hands.x" and "credit" in (args[3] if len(args) > 3 else kwargs.get("fromlist") or ()):
            raise ImportError("missing credit module")
        return real_import(name, *args, **kwargs)
    with mock.patch.dict(sys.modules):
        sys.modules.pop("teeny_hands.x.credit", None)
        with mock.patch("builtins.__import__", side_effect=no_credit):
            result = pulse.pulse(1)
    assert result["pauses"]["x"] == {"active": None, "error": "unreadable"}, result["pauses"]
    print(json.dumps(result["pauses"]))
    raise SystemExit(0)

if mode == "locked":
    with mock.patch("teeny_hands.x.credit.sqlite3.connect", side_effect=sqlite3.OperationalError("database is locked")):
        result = pulse.pulse(1)
    assert result["pauses"]["x"] == {"active": None, "error": "unreadable"}, result["pauses"]
    print(json.dumps(result["pauses"]))
    raise SystemExit(0)

if mode in ("unreadable", "missing"):
    # A malformed SQLite file is unreadable even when the test runs as root;
    # chmod-based permission tests would not exercise the same path. A missing
    # store is unknown too, and the observer must not create it.
    if mode == "unreadable":
        (root / "state" / "hands.db").write_bytes(b"not a sqlite database")
    result = pulse.pulse(1)
    assert result["pauses"]["x"] == {"active": None, "error": "unreadable"}, result["pauses"]
    assert (root / "state" / "hands.db").exists() == (mode == "unreadable")
    print(json.dumps(result["pauses"]))
    raise SystemExit(0)

conn = credit.open_db(credit.SCHEMA)
if mode == "active":
    conn.execute("INSERT INTO x_credit_pause (id, since, strikes, until) VALUES (1, ?, 2, ?)", (now - 120, now + 900))
elif mode == "expired":
    conn.execute("INSERT INTO x_credit_pause (id, since, strikes, until) VALUES (1, ?, 3, ?)", (now - 1200, now - 1))
elif mode == "open-ended":
    # Older ledgers may contain an open-ended row even though the current
    # schema declares until NOT NULL. Recreate that legacy shape explicitly.
    conn.execute("DROP TABLE x_credit_pause")
    conn.execute("CREATE TABLE x_credit_pause (id INTEGER PRIMARY KEY, since REAL NOT NULL, strikes INTEGER NOT NULL, until REAL, probe TEXT, probe_until REAL NOT NULL DEFAULT 0)")
    conn.execute("INSERT INTO x_credit_pause (id, since, strikes, until) VALUES (1, ?, 4, NULL)", (now - 2400,))
elif mode == "probe-expired":
    # An expired wait with a live probe lease is still open to the hand's next
    # probe; pulse must not turn the lease into a new pause deadline.
    conn.execute("INSERT INTO x_credit_pause (id, since, strikes, until, probe, probe_until) VALUES (1, ?, 1, ?, 'lease', ?)",
                 (now - 1200, now - 1, now + 120))
elif mode != "empty":
    raise AssertionError(mode)
conn.commit()
conn.close()

result = pulse.pulse(1)
got = result["pauses"]["x"]
if mode == "empty":
    assert got == {"active": False, "since": None, "until": None, "strikes": 0}, got
elif mode == "active":
    assert got == {"active": True, "since": "2026-11-12T11:58:00Z", "until": "2026-11-12T12:15:00Z", "strikes": 2}, got
elif mode == "expired":
    assert got == {"active": False, "since": "2026-11-12T11:40:00Z", "until": "2026-11-12T11:59:59Z", "strikes": 3}, got
elif mode == "open-ended":
    assert got == {"active": True, "since": "2026-11-12T11:20:00Z", "until": None, "strikes": 4}, got
elif mode == "probe-expired":
    assert got["active"] is False and got["until"] == "2026-11-12T11:59:59Z", got
print(json.dumps(result["pauses"]))
PY
  then
    pass "$name"
  else
    fail "$name"
    cat "$scratch/$name.err" >&2
  fi
}

run_case "no-row-is-open" empty
run_case "active-row" active
run_case "expired-row-is-open" expired
run_case "open-ended-row-is-active" open-ended
run_case "expired-row-with-probe-lease-is-open" probe-expired
run_case "missing-store-is-unknown" missing
run_case "locked-store-is-unknown" locked
run_case "unreadable-store-is-unknown" unreadable
run_case "credit-import-failure-is-unknown" import-fails

check "the prompt reads X from pulse instead of memory" \
  grep -F 'Paused by a person: mail, GitHub. X is paused only when `teeny pulse` shows `pauses.x.active: true`; `false` means X is open and I act; `null` means unknown and I make one bounded read, never a retry loop. My memory of a pause is not a pause.' \
  "$repo/brain/agents/mind.md"
check "the pulse documentation names all three cases" \
  grep -F 'unknown is not an open lane' "$repo/docs/mind.md"

if [ "$failures" -gt 0 ]; then
  printf '%d failure(s)\n' "$failures" >&2
  exit 1
fi
echo "all passed"
