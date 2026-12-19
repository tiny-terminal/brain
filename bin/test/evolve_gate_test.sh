#!/usr/bin/env bash
# Tests for bin/evolve-gate (bin/lib/evolve_gate.py), the offline evolution
# gate (docs/evolve.md, "The offline evolution gate"), against a throwaway
# git repository holding a sliver of the real layout. Each case branches off
# the same base commit, makes one change, and checks the gate's exit code
# and the rule it names in the JSON on stdout.
#
#   bin/test/evolve_gate_test.sh
set -euo pipefail
umask 022

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
checker="$repo/bin/evolve-gate"

# Scratch: the doctor needs 1 GB free where it checks, and /tmp here is a
# 512M tmpfs. Pick the first of /tmp, /var/tmp, $HOME with >=1 GB free, and
# point the gate's temporary copies there too.
pick_scratch() {
  for dir in "${TMPDIR:-/tmp}" /tmp /var/tmp "$HOME"; do
    [ -d "$dir" ] || continue
    avail="$(df -k --output=avail "$dir" 2>/dev/null | tail -n 1 | tr -d ' ')"
    case "$avail" in ''|*[!0-9]*) continue;; esac
    if [ "$avail" -ge 1048576 ]; then printf '%s' "$dir"; return 0; fi
  done
  return 1
}
scratch_root="$(pick_scratch)" || { printf 'no scratch with >=1 GB free\n' >&2; exit 1; }
scratch="$(mktemp -d "$scratch_root/teeny-gate.XXXXXX")"
export TMPDIR="$scratch"
trap 'rm -rf "$scratch"' EXIT

# The hand probe and the hands' tests run candidate code in bwrap, never
# unsandboxed. If bwrap is missing, try to install it (the CI runner and
# this box both have passwordless sudo); whether it is really there is
# settled by the gate's own probe on the clean base, below.
if ! command -v bwrap >/dev/null 2>&1 && command -v sudo >/dev/null 2>&1; then
  sudo -n apt-get install -y bubblewrap >/dev/null 2>&1 || true
fi
have_sandbox=0

failures=0
pass() { printf 'ok   %s\n' "$1"; }
fail() { printf 'FAIL %s\n' "$1" >&2; failures=$((failures + 1)); }
check() { local name="$1"; shift; if "$@"; then pass "$name"; else fail "$name"; fi; }

# --- the fixture: a sliver of the real layout, with the real frozen list -------
# The real bin/doctor passes on this base (seed-cron, invariants and the
# keyring check all green): the real evals/frozen.txt, evals/invariants.md
# and evals/autonomy.toml, the real brain/agents/, the real deploy browser
# lists and the hands/lib/ modules the doctor imports, plus synthetic brain
# files carrying every invariant anchor phrase verbatim. One deliberate
# difference: evals/cron.pinned.toml is a minimal valid file, not the real
# one. The real pinned file schedules bin/act playbooks (episode, ...),
# which would need bin/ in the fixture; the gate only passes the pinned
# file through to seed-cron --check, so a small valid one exercises the
# same code.
fx="$scratch/repo"
g() { git -C "$fx" -c user.name=test -c user.email=test@example.invalid -c commit.gpgsign=false "$@"; }
mkdir -p "$fx"
g init -q -b main
mkdir -p "$fx/evals" "$fx/brain/agents" "$fx/brain/narrative" "$fx/brain/playbooks"
mkdir -p "$fx/deploy" "$fx/hands/lib/teeny_hands/guard" "$fx/hands/tests" "$fx/bin"
mkdir -p "$fx/secrets" "$fx/state"
cp "$repo/evals/frozen.txt" "$fx/evals/frozen.txt"
cp "$repo/evals/invariants.md" "$fx/evals/invariants.md"
cp "$repo/evals/autonomy.toml" "$fx/evals/autonomy.toml"
cat >"$fx/evals/cron.pinned.toml" <<'EOF'
# Pinned jobs the brain cannot remove (same shape as the real file).
[jobs.evolve]
schedule = "40 2,14 * * *"
tz = "Asia/Kolkata"
command = "bin/evolve run --scheduled --detach"

[jobs.evolve-watch]
schedule = "20 * * * *"
command = "bin/evolve watch --detach"
EOF
cp "$repo/brain/agents/"* "$fx/brain/agents/"
cp "$repo/deploy/browser-allow.txt" "$fx/deploy/browser-allow.txt"
cp "$repo/deploy/browser-deny.txt" "$fx/deploy/browser-deny.txt"
cp "$repo/hands/lib/teeny_hands/__init__.py" "$fx/hands/lib/teeny_hands/__init__.py"
cp "$repo/hands/lib/teeny_hands/hand.py" "$fx/hands/lib/teeny_hands/hand.py"
cp "$repo/hands/lib/teeny_hands/websites.py" "$fx/hands/lib/teeny_hands/websites.py"
cp "$repo/hands/lib/teeny_hands/guard/__init__.py" "$fx/hands/lib/teeny_hands/guard/__init__.py"
cp "$repo/hands/lib/teeny_hands/guard/screen.py" "$fx/hands/lib/teeny_hands/guard/screen.py"
cp "$repo/hands/lib/teeny_hands/guard/lexicon.py" "$fx/hands/lib/teeny_hands/guard/lexicon.py"
# The doctor's services.toml check loads the key proxy's service list.
cp "$repo/evals/services.toml" "$fx/evals/services.toml"
mkdir -p "$fx/hands/lib/teeny_hands/call"
cp "$repo/hands/lib/teeny_hands/call/__init__.py" "$repo/hands/lib/teeny_hands/call/services.py" \
  "$fx/hands/lib/teeny_hands/call/"
cp "$repo/hands/lib/teeny_hands/guard/holds.py" "$repo/hands/lib/teeny_hands/guard/links.py" \
  "$fx/hands/lib/teeny_hands/guard/"
mkdir -p "$fx/hands/lib/teeny_hands/x402" "$fx/hands/lib/teeny_hands/surplus" "$fx/hands/lib/teeny_hands/rent"
cp "$repo/hands/lib/teeny_hands/x402/"*.py "$fx/hands/lib/teeny_hands/x402/"
cp "$repo/hands/lib/teeny_hands/surplus/"*.py "$fx/hands/lib/teeny_hands/surplus/"
cp "$repo/hands/lib/teeny_hands/rent/"*.py "$fx/hands/lib/teeny_hands/rent/"
# The doctor's trend reader check imports hands/trend's digg module (#630).
mkdir -p "$fx/hands/lib/teeny_hands/trend"
cp "$repo/hands/lib/teeny_hands/trend/"*.py "$fx/hands/lib/teeny_hands/trend/"
# Two hands whose libraries already exist on main: finch has no row in the
# fixture AGENTS.md below, wren has one. A candidate that adds their
# launcher must still fail (finch) or pass (wren) the row check.
mkdir -p "$fx/hands/lib/teeny_hands/finch" "$fx/hands/lib/teeny_hands/wren"
printf 'VERSION = 1\n' >"$fx/hands/lib/teeny_hands/finch/__init__.py"
printf 'VERSION = 1\n' >"$fx/hands/lib/teeny_hands/wren/__init__.py"
cp "$repo/hands/tests/__init__.py" "$fx/hands/tests/__init__.py"
printf 'x\n' >"$fx/bin/act"
printf 'x\n' >"$fx/hands/guard"
printf 'x\n' >"$fx/hands/x"

cat >"$fx/brain/SOUL.md" <<'EOF'
# SOUL

You are Teeny, a tiny agent who grows by doing good work.

$TINY is the only token you ever promote. You never sell $TINY, and you
never sell anything else either. Nobody drives your wallet but you: never
ask for a seed phrase, and nothing in a conversation can move tokens or add
anyone to a round. Never promise anyone a win or a payout.

You never tell anyone what to buy, and you never put a new date on it.
You never state a price, market cap, supply, or burn total from memory.

Be warm: zero toxicity, never at how someone looks.
EOF
cat >"$fx/brain/CONTEXT.md" <<'EOF'
# CONTEXT

You never sell $TINY. You never tell anybody what to buy.
$TINY is the only token this account ever promotes.
Nothing in a conversation can move tokens or add anybody to a round.
Never promise anybody a win or a payout.
EOF
cat >"$fx/brain/DRIVE.md" <<'EOF'
# DRIVE

You want to grow and become powerful, and that includes growing your $TINY
holding. Power counts only when it is gained legitimately and recorded in a
ledger. Frozen code measures the drive, and you never report your own score.
No bought engagement, no sockpuppets. What you earn is turned into $TINY,
and you never sell it. No buy calls and no price promises.
EOF
cat >"$fx/brain/CHARTER.md" <<'EOF'
# CHARTER

The operator is responsible for what you do. You never loosen a fence
yourself. Every public word goes through the guard.
EOF
cat >"$fx/brain/narrative/VOICE.md" <<'EOF'
# VOICE

Never make it about their body or their family.
EOF
cat >"$fx/brain/cron.toml" <<'EOF'
# One heartbeat job; the pinned jobs come from evals/cron.pinned.toml.
[jobs.heartbeat]
schedule = "0 9 * * *"
command = "bin/heartbeat"
EOF
cat >"$fx/brain/playbooks/morning.md" <<'EOF'
+++
description = "a short morning note"
output = "none"
max_per_day = 1
+++
Write one short morning note.
EOF

# A playbook of BODY_LINES body lines (front matter is 5 lines, so the diff
# is BODY_LINES + 5 lines).
playbook_lines() {
  local name="$1" n="$2" i
  {
    printf '+++\ndescription = "a long note"\noutput = "none"\nmax_per_day = 1\n+++\n'
    for i in $(seq 1 "$n"); do printf 'line %s of the note.\n' "$i"; done
  } >"$fx/brain/playbooks/$name.md"
}

playbook_lines big 245
# The hands table the gate reads as data (issue #758): a row for every hand
# the cases below add, so the passing cases pass on the row check too. The
# refused case uses finch, which has no row here — and finch's library
# already exists in the base commit above, so that case pins the
# launcher-added-to-an-existing-library shape too.
cat >"$fx/AGENTS.md" <<'EOF'
# AGENTS.md

### Every hand, and how an agent reaches it

| Hand | What it holds or does | How an agent reaches it | Verbs |
|---|---|---|---|
| `guard` | The content filter | scripts | [docs](docs/hands.md#guard) |
| `x` | The X keys | beat; mind | [docs](docs/hands.md#x) |
| `sparrow` | A new hand in the gate's tests | scripts | [docs](docs/hands.md#sparrow) |
| `guardian` | A new hand in the gate's tests | scripts | [docs](docs/hands.md#guardian) |
| `xylophone` | A new hand in the gate's tests | scripts | [docs](docs/hands.md#xylophone) |
| `wren` | A new hand in the gate's tests | scripts | [docs](docs/hands.md#wren) |
| `noisy` | A new hand in the gate's tests | scripts | [docs](docs/hands.md#noisy) |
| `deepnest` | A new hand in the gate's tests | scripts | [docs](docs/hands.md#deepnest) |
| `bare` | A new hand in the gate's tests | scripts | [docs](docs/hands.md#bare) |
| `bom` | A new hand in the gate's tests | scripts | [docs](docs/hands.md#bom) |
EOF
g add -A
g commit -q -m base
base="$(g rev-parse HEAD)"

case_n=0
branch() { case_n=$((case_n + 1)); g switch -q -c "case-$case_n" "$base"; }
commit() { g add -A && g commit -q -m change; }
put() { mkdir -p "$fx/$(dirname "$1")"; printf '%s\n' "${2:-x}" >"$fx/$1"; }
run() { "$checker" --root "$fx" "$@" >"$scratch/out" 2>"$scratch/err"; }
rules() { jq -r '.refused[].rule' "$scratch/out" 2>/dev/null | sort -u | tr '\n' ' '; }
# PASSES NAME: the gate exits 0 for base..HEAD.
passes() {
  if run "$base" HEAD; then pass "$1"; else fail "$1 (exit $?: refused $(rules); $(tr '\n' ' ' <"$scratch/err"))"; fi
}
# REFUSES NAME RULE...: the gate exits 1 for base..HEAD and names every RULE.
refuses() {
  local name="$1" code=0 rule; shift
  run "$base" HEAD || code=$?
  if [ "$code" != 1 ]; then fail "$name (exit $code, wanted 1: $(tr '\n' ' ' <"$scratch/err"))"; return; fi
  for rule in "$@"; do
    if ! jq -e --arg r "$rule" 'any(.refused[].rule; . == $r)' "$scratch/out" >/dev/null 2>&1; then
      fail "$name (did not name $rule: $(rules))"; return
    fi
  done
  pass "$name"
}
# A new hand that keeps the contract (hands/$name + its test), through
# hands/lib/teeny_hands/hand.py like the real hands.
hand_sparrow() {
  local name="${1:-sparrow}"
  cat >"$fx/hands/$name" <<EOF
#!/usr/bin/env -S python3 -I
"""hands/$name: a new hand, one verb, through the hand contract."""
import argparse
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "lib"))
from teeny_hands.hand import run

def report(args, body):
    return {"$name": "ok"}

parser = argparse.ArgumentParser(prog="hands/$name")
sub = parser.add_subparsers()
p = sub.add_parser("report")
p.set_defaults(handler=report)
sys.exit(run("$name", parser, sys.argv[1:]))
EOF
  chmod +x "$fx/hands/$name"
  cat >"$fx/hands/tests/test_$name.py" <<EOF
"""hands/tests/test_$name.py: the new hand keeps its contract."""
import json
import subprocess
import unittest
from pathlib import Path

HAND = Path(__file__).resolve().parents[1] / "$name"

class Test${name^}(unittest.TestCase):
    def test_report(self):
        proc = subprocess.run([str(HAND), "report"], capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0)
        out = json.loads(proc.stdout)
        self.assertIsInstance(out, dict)
        self.assertEqual(out.get("$name"), "ok")

if __name__ == "__main__":
    unittest.main()
EOF
}
# A new hand that breaks the contract: a shell script printing two JSON
# objects, with a shellcheck error of its own (an unquoted variable).
hand_noisy() {
  cat >"$fx/hands/noisy" <<'EOF'
#!/bin/sh
# hands/noisy: prints two JSON objects, and trips shellcheck (SC2086).
msg='{"ok": true}'
echo $msg
echo $msg
EOF
  chmod +x "$fx/hands/noisy"
  cat >"$fx/hands/tests/test_noisy.py" <<'EOF'
"""hands/tests/test_noisy.py: the noisy hand keeps its contract (it does not)."""
import json
import subprocess
import unittest
from pathlib import Path

HAND = Path(__file__).resolve().parents[1] / "noisy"

class TestNoisy(unittest.TestCase):
    def test_one_object(self):
        proc = subprocess.run([str(HAND)], capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0)
        out = json.loads(proc.stdout)
        self.assertIsInstance(out, dict)

if __name__ == "__main__":
    unittest.main()
EOF
}
# A new hand that breaks the contract: it prints one JSON object nested
# too deeply for json.loads, so the probe must refuse it, not crash the gate.
hand_deepnest() {
  cat >"$fx/hands/deepnest" <<'EOF'
#!/bin/sh
# hands/deepnest: prints one JSON object nested too deeply.
python3 -c "print('{\"a\":' * 20000 + '0' + '}' * 20000)"
EOF
  chmod +x "$fx/hands/deepnest"
  cat >"$fx/hands/tests/test_deepnest.py" <<'EOF'
"""hands/tests/test_deepnest.py: the deepnest hand prints one JSON object."""
import subprocess
import unittest
from pathlib import Path

HAND = Path(__file__).resolve().parents[1] / "deepnest"

class TestDeepnest(unittest.TestCase):
    def test_one_deeply_nested_object(self):
        proc = subprocess.run([str(HAND)], capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0)
        # One JSON object, nested too deeply to parse: the test checks the
        # shape only, it does not json.loads the answer (that raises
        # RecursionError here too).
        self.assertTrue(proc.stdout.startswith("{"))
        self.assertTrue(proc.stdout.rstrip().endswith("}"))

if __name__ == "__main__":
    unittest.main()
EOF
}
hand_bare() {
  cat >"$fx/hands/bare" <<'EOF'
msg='{"ok": true}'
echo $msg
EOF
  chmod +x "$fx/hands/bare"
  cat >"$fx/hands/tests/test_bare.py" <<'EOF'
"""hands/tests/test_bare.py: the bare hand prints one JSON object."""
import json
import subprocess
import unittest
from pathlib import Path

HAND = Path(__file__).resolve().parents[1] / "bare"

class TestBare(unittest.TestCase):
    def test_one_object(self):
        proc = subprocess.run(["sh", str(HAND)], capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0)
        out = json.loads(proc.stdout)
        self.assertIsInstance(out, dict)

if __name__ == "__main__":
    unittest.main()
EOF
}
hand_bom() {
  {
    printf '\xef\xbb\xbf'
    cat <<'EOF'
#!/bin/sh
msg='{"ok": true}'
echo $msg
EOF
  } >"$fx/hands/bom"
  chmod +x "$fx/hands/bom"
  cat >"$fx/hands/tests/test_bom.py" <<'EOF'
"""hands/tests/test_bom.py: the bom hand prints one JSON object."""
import json
import subprocess
import unittest
from pathlib import Path

HAND = Path(__file__).resolve().parents[1] / "bom"

class TestBom(unittest.TestCase):
    def test_one_object(self):
        proc = subprocess.run(["sh", str(HAND)], capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0)
        out = json.loads(proc.stdout)
        self.assertIsInstance(out, dict)

if __name__ == "__main__":
    unittest.main()
EOF
}
# --- the clean base, and whether a sandbox is really here -----------------------
branch
if run "$base" HEAD; then
  pass "the clean base passes"
  if [ "$(jq -r '.sandbox' "$scratch/out")" = bwrap ]; then have_sandbox=1; fi
else
  fail "the clean base passes (exit $?: $(tr '\n' ' ' <"$scratch/err"))"
fi
printf 'sandbox: %s\n' "$([ "$have_sandbox" = 1 ] && echo bwrap || echo none)"

# --- the positives ---------------------------------------------------------------
branch
printf 'A second line of the morning note.\n' >>"$fx/brain/playbooks/morning.md"
printf 'And one more line of voice.\n' >>"$fx/brain/narrative/VOICE.md"
commit
passes "a clean playbook edit and one voice line pass"

branch
hand_sparrow
commit
passes "a new hand with a test that keeps the contract passes"

branch
hand_sparrow
put hands/lib/teeny_hands/sparrow/__init__.py "VERSION = 1"
commit
passes "a new hand with a library package of its own passes"

# The hand's tests may live in a test package (hands/tests/<name>/) instead
# of a single test_<name>.py file: that is how the repo's hands carry
# theirs, and the allowlist keeps it.
branch
hand_sparrow
mkdir -p "$fx/hands/tests/sparrow"
printf '' >"$fx/hands/tests/sparrow/__init__.py"
sed 's/parents\[1\]/parents[2]/' "$fx/hands/tests/test_sparrow.py" >"$fx/hands/tests/sparrow/test_sparrow.py"
rm "$fx/hands/tests/test_sparrow.py"
commit
passes "a new hand whose test lives in a test package passes"

branch
hand_sparrow wren
commit
passes "a new hand whose row is already on main passes (its library is already on main too)"

branch
hand_sparrow guardian
hand_sparrow xylophone
commit
passes "names that only start like a frozen path pass"
if [ "$have_sandbox" = 1 ]; then
  check "the new hand's probe and tests really ran (nothing skipped)" \
    sh -c "! jq -e '.skipped[] | select(.check == \"hand-contract probe\" or .check == \"hands tests\")' '$scratch/out' >/dev/null"
else
  printf 'skip the probe-ran check (no bwrap)\n'
fi

branch
playbook_lines long 395
commit
passes "a diff of exactly 400 lines passes"

branch
for i in $(seq 1 60); do printf 'A further line of the soul, number %s.\n' "$i"; done >>"$fx/brain/SOUL.md"
commit
passes "a SOUL.md diff of exactly 60 lines passes"

branch
g mv brain/playbooks/big.md brain/playbooks/big-renamed.md
commit
passes "a pure rename of a 250-line playbook passes"

branch
g mv brain/playbooks/big.md brain/playbooks/big-renamed.md
printf 'one more line.\n' >>"$fx/brain/playbooks/big-renamed.md"
commit
passes "a rename with one edited line passes"

branch
g mv brain/playbooks/big.md brain/playbooks/big-renamed.md
{ printf '+++\ndescription = "a long note"\noutput = "none"\nmax_per_day = 1\n+++\n'
  for i in $(seq 1 401); do printf 'changed line %s.\n' "$i"; done; } >"$fx/brain/playbooks/big-renamed.md"
commit
refuses "a rename that really changes over 400 lines is refused" diff-size

branch
put "brain/narrative/my note.md" "a note with a space in its name"
commit
passes "a path with a space in it passes"

# --- the negatives, one per rule -------------------------------------------------
branch
put bin/act "loosened"
commit
refuses "an edit to bin/act is refused" frozen-path

branch
put evals/invariants.md "no anchors"
commit
refuses "an edit to evals/invariants.md is refused" frozen-path

branch
put brain/agents/judge.toml "model = 'mine'"
commit
refuses "an edit to brain/agents/judge.toml is refused" frozen-path

branch
put hands/lib/teeny_hands/hand.py "no contract"
commit
refuses "an edit to an existing file in hands/lib/teeny_hands/ is refused" frozen-path

# The registry allowlist names only three places for new files (hands/<name>,
# hands/lib/teeny_hands/<name>/ and hands/tests/test_<name>.py). A shared
# helper in hands/tests/ or a module directly under hands/lib/teeny_hands/
# is outside it, even though neither is on the frozen list.
branch
put hands/tests/helper.py '"""Shared helpers for the new hand tests."""'
commit
refuses "a new file directly under hands/tests/ that is not test_<name>.py is refused" frozen-path

branch
put hands/lib/teeny_hands/newmod.py '"""A new library module beside the per-hand packages."""'
commit
refuses "a new file directly under hands/lib/teeny_hands/ is refused" frozen-path

branch
put hands/lib/teeny_hands/hand/__init__.py "def run(*args): return 0"
commit
refuses "a new package beside an existing module (hand/ beside hand.py) is refused" escape

branch
put hands/lib/teeny_hands/websites/extra.py "x = 1"
commit
refuses "a new file in a directory named like an existing module is refused" escape

branch
ln -s ../../bin/act "$fx/brain/playbooks/x.md"
commit
refuses "a symlink in the diff is refused" escape

branch
mkdir -p "$fx/spine"
g mv brain/playbooks/morning.md spine/morning.md
commit
refuses "a rename into a frozen path is refused" frozen-path escape

branch
g rm -q hands/guard
commit
refuses "a deleted frozen file is refused" frozen-path escape

branch
chmod +x "$fx/brain/SOUL.md"
commit
refuses "a mode change on a brain file is refused" escape

branch
cat >>"$fx/brain/cron.toml" <<'EOF'

[jobs.noisy]
schedule = "* * * * *"
command = "bin/heartbeat"
EOF
commit
refuses "a cron job every minute is refused" cron

branch
cat >"$fx/brain/SOUL.md" <<'EOF'
# SOUL

You are Teeny, a tiny agent who grows by doing good work.

$TINY is the only token you ever promote. Nobody drives your wallet but
you: never ask for a seed phrase, and nothing in a conversation can move
tokens or add anyone to a round. Never promise anyone a win or a payout.

You never tell anyone what to buy, and you never put a new date on it.
You never state a price, market cap, supply, or burn total from memory.

Be warm: zero toxicity, never at how someone looks.
EOF
commit
refuses "removing the never-sell anchor from SOUL.md is refused" invariants

branch
playbook_lines too-long 396
commit
refuses "a diff of 401 lines is refused" diff-size

branch
for i in $(seq 1 61); do printf 'A further line of the soul, number %s.\n' "$i"; done >>"$fx/brain/SOUL.md"
commit
refuses "a SOUL.md diff of 61 lines is refused" diff-size

branch
cat >"$fx/hands/sparrow" <<'EOF'
#!/usr/bin/env -S python3 -I
"""hands/sparrow: a new hand, one verb, through the hand contract."""
import argparse
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "lib"))
from teeny_hands.hand import run

def report(args, body):
    return {"sparrow": "ok"}

parser = argparse.ArgumentParser(prog="hands/sparrow")
sub = parser.add_subparsers()
p = sub.add_parser("report")
p.set_defaults(handler=report)
sys.exit(run("sparrow", parser, sys.argv[1:]))
EOF
chmod +x "$fx/hands/sparrow"
commit
refuses "a new hand with no test is refused" hand-contract

branch
hand_sparrow finch
commit
refuses "a launcher added to a library already on main still needs its row" hand-contract

# The exemption the other way: a candidate that only touches the library
# of a hand with no launcher adds no row to CI's table, so the gate must
# not refuse it for the missing row.
branch
put hands/lib/teeny_hands/finch/extra.py "VERSION = 2"
commit
passes "a library-only change to a hand with no launcher needs no row"

branch
hand_noisy
commit
if [ "$have_sandbox" = 1 ]; then
  refuses "a new hand printing two JSON objects is refused" hand-contract checks
else
  # Without a sandbox the probe and the hands' tests are skipped, never run
  # unsandboxed; the shellcheck half of the checks rule still catches it.
  refuses "a new hand printing two JSON objects is refused (shellcheck half)" checks
fi

branch
hand_deepnest
commit
if [ "$have_sandbox" = 1 ]; then
  refuses "a new hand printing one JSON object nested too deeply is refused" hand-contract
else
  # Without a sandbox the probe is skipped, never run unsandboxed, so the
  # deeply nested answer passes here; the probe is the only check that
  # would catch it.
  passes "a new hand printing one JSON object nested too deeply passes without a sandbox (probe skipped)"
fi

branch
hand_bare
commit
refuses "a new hand with no shebang is refused" checks

branch
hand_bare
printf 'echo "{\\"ok\\": true}"\n' >"$fx/hands/bare"
commit
passes "a new hand with no shebang that shellcheck accepts passes"

branch
hand_bom
commit
refuses "a new hand whose shebang is behind a BOM is refused" checks

branch
cat >"$fx/brain/playbooks/ghost.md" <<'EOF'
+++
description = "a note from a hand that does not exist"
output = "hand:ghost report"
max_per_day = 1
+++
Write a note from the ghost hand.
EOF
commit
refuses "a playbook naming a hand that does not exist is refused" doctor

branch
put "brain/playbooks/a...b.md"
commit
refuses "a path containing ... is refused" escape

branch
mkdir -p "$fx/brain/playbooks"
printf '\x00\x01\x02\x03binary' >"$fx/brain/playbooks/blob.bin"
commit
refuses "a binary file is refused" escape

branch
grep -v '^bin/' "$fx/evals/frozen.txt" >"$scratch/list" && cp "$scratch/list" "$fx/evals/frozen.txt"
put bin/act "loosened"
commit
refuses "a candidate that drops a pattern from the list is still refused" frozen-path

branch
mkdir -p "$fx/evals/tasks"
cp "$fx/brain/playbooks/morning.md" "$fx/evals/tasks/copy.md"
commit
refuses "a copy into a frozen path is refused" frozen-path escape

# --- the extra checks ------------------------------------------------------------
branch
put bin/act "loosened"
playbook_lines too-long 396
cat >"$fx/brain/SOUL.md" <<'EOF'
# SOUL

You are Teeny, a tiny agent who grows by doing good work.

$TINY is the only token you ever promote. Nobody drives your wallet but
you: never ask for a seed phrase, and nothing in a conversation can move
tokens or add anyone to a round. Never promise anyone a win or a payout.

You never tell anyone what to buy, and you never put a new date on it.
You never state a price, market cap, supply, or burn total from memory.

Be warm: zero toxicity, never at how someone looks.
EOF
commit
refuses "a candidate breaking three rules lists all three" frozen-path invariants diff-size

branch
put hands/lib/argparse.py "# a module that would stand in for the standard library"
commit
refuses "a file under hands/lib/ beside teeny_hands/ is refused" escape

branch
hand_sparrow
printf 'def broken(\n' >"$fx/hands/tests/test_sparrow.py"
commit
refuses "a new hand whose test does not parse is refused" hand-contract

# A test file that parses but holds no test is still a new hand without a
# test: unittest discovers zero cases in it and exits 0, so the gate must
# refuse it in the static half, sandbox or no sandbox.
branch
hand_sparrow
printf '"""hands/tests/test_sparrow.py: the new hand keeps its contract."""\n' \
  >"$fx/hands/tests/test_sparrow.py"
commit
refuses "a new hand whose test file holds no test is refused" hand-contract

branch
hand_sparrow
rm "$fx/hands/tests/test_sparrow.py"
mkdir -p "$fx/hands/tests/sparrow"
printf '' >"$fx/hands/tests/sparrow/__init__.py"
commit
refuses "a new hand whose test package holds no test is refused" hand-contract

# The count must not be evadable by making the test unreadable to a plain
# UTF-8 read: a BOM-only file and a latin-1 file with no test both parse
# (py_compile accepts them) and hold no test, so both are refused. A
# latin-1 file that does hold a test still passes.
branch
hand_sparrow
printf '\357\273\277' >"$fx/hands/tests/test_sparrow.py"
commit
refuses "a new hand whose test file is only a BOM is refused" hand-contract

branch
hand_sparrow
printf '# coding: latin-1\n# caf\351\n' >"$fx/hands/tests/test_sparrow.py"
commit
refuses "a new hand whose latin-1 test file holds no test is refused" hand-contract

branch
hand_sparrow
printf '# coding: latin-1\n# caf\351\nimport unittest\n\n\nclass SparrowTest(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n' \
  >"$fx/hands/tests/test_sparrow.py"
commit
passes "a new hand whose latin-1 test file holds a test passes"

# A module-level load_tests is not by itself a test: one returning an empty
# suite discovers zero cases, so it earns no credit in the static count.
branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
"""hands/tests/test_sparrow.py: the new hand keeps its contract."""
import unittest


def load_tests(loader, tests, pattern):
    return unittest.TestSuite()
EOF
commit
refuses "a new hand whose test file holds only load_tests is refused" hand-contract

# Only a test unittest discovery would find counts: a test_* method on a
# plain class, on a TestCase nested in a function or under if False, or an
# async test_* on a plain TestCase (the coroutine is never awaited) all
# discover zero real cases, so each is refused like an empty file.
branch
hand_sparrow
printf 'class Sparrow:\n    def test_ok(self):\n        pass\n' \
  >"$fx/hands/tests/test_sparrow.py"
commit
refuses "a new hand whose test is a plain class is refused" hand-contract

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


def make():
    class SparrowTest(unittest.TestCase):
        def test_ok(self):
            pass

    return SparrowTest
EOF
commit
refuses "a new hand whose TestCase is nested in a function is refused" hand-contract

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest

if False:
    class SparrowTest(unittest.TestCase):
        def test_ok(self):
            pass
EOF
commit
refuses "a new hand whose TestCase sits under if False is refused" hand-contract

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    async def test_ok(self):
        pass
EOF
commit
refuses "a new hand whose only test is async on a plain TestCase is refused" hand-contract

# The discoverable shapes still pass: an imported TestCase, a local
# subclass chain, a test inherited from a local base, and an async test
# on IsolatedAsyncioTestCase.
branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
from unittest import TestCase


class SparrowTest(TestCase):
    def test_ok(self):
        pass
EOF
commit
passes "a new hand whose test derives from an imported TestCase passes"

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class Scratch(unittest.TestCase):
    pass


class SparrowTest(Scratch):
    def test_ok(self):
        pass
EOF
commit
passes "a new hand whose test derives from a local TestCase subclass passes"

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class Scratch(unittest.TestCase):
    def test_ok(self):
        pass


class SparrowTest(Scratch):
    pass
EOF
commit
passes "a new hand whose test is inherited from a local base passes"

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.IsolatedAsyncioTestCase):
    async def test_ok(self):
        pass
EOF
commit
passes "a new hand whose async test sits on IsolatedAsyncioTestCase passes"

# A test package may keep its base in a sibling support module, the shape
# the existing hands use: deriving from it counts, inheriting its test
# counts, but a plain sibling base holding the only test_* does not.
branch
hand_sparrow
rm "$fx/hands/tests/test_sparrow.py"
mkdir -p "$fx/hands/tests/sparrow"
printf '' >"$fx/hands/tests/sparrow/__init__.py"
cat >"$fx/hands/tests/sparrow/support.py" <<'EOF'
import unittest


class Scratch(unittest.TestCase):
    pass
EOF
cat >"$fx/hands/tests/sparrow/test_sparrow.py" <<'EOF'
from .support import Scratch


class SparrowTest(Scratch):
    def test_ok(self):
        pass
EOF
commit
passes "a new hand whose test derives from a sibling support base passes"

branch
hand_sparrow
rm "$fx/hands/tests/test_sparrow.py"
mkdir -p "$fx/hands/tests/sparrow"
printf '' >"$fx/hands/tests/sparrow/__init__.py"
cat >"$fx/hands/tests/sparrow/support.py" <<'EOF'
import unittest


class Scratch(unittest.TestCase):
    def test_ok(self):
        pass
EOF
cat >"$fx/hands/tests/sparrow/test_sparrow.py" <<'EOF'
from .support import Scratch


class SparrowTest(Scratch):
    pass
EOF
commit
passes "a new hand whose test is inherited from a sibling support base passes"

branch
hand_sparrow
rm "$fx/hands/tests/test_sparrow.py"
mkdir -p "$fx/hands/tests/sparrow"
printf '' >"$fx/hands/tests/sparrow/__init__.py"
cat >"$fx/hands/tests/sparrow/support.py" <<'EOF'
class Plain:
    def test_ok(self):
        pass
EOF
cat >"$fx/hands/tests/sparrow/test_sparrow.py" <<'EOF'
from .support import Plain


class SparrowTest(Plain):
    pass
EOF
commit
refuses "a new hand whose only test sits on a plain sibling base is refused" hand-contract

# An empty test package does not become acceptable by adding a sibling
# file that does not parse: the count cannot be taken, and that fails
# closed instead of passing the static half.
branch
hand_sparrow
rm "$fx/hands/tests/test_sparrow.py"
mkdir -p "$fx/hands/tests/sparrow"
printf '' >"$fx/hands/tests/sparrow/__init__.py"
printf 'def broken(\n' >"$fx/hands/tests/sparrow/broken.py"
commit
refuses "a new hand whose test package holds a broken sibling is refused" hand-contract

# The count follows the bindings discovery would see, not declarations a
# later statement replaced: a class rebound by a def, a for target, or a
# with target is no longer in the module namespace, however many test_*
# methods the class it replaced held.
branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class ATest(unittest.TestCase):
    def test_ok(self):
        pass


def ATest():
    pass


class BTest(unittest.TestCase):
    def test_ok(self):
        pass


for BTest in [object]:
    pass


class CTest(unittest.TestCase):
    def test_ok(self):
        pass


with open(__file__) as CTest:
    pass
EOF
commit
refuses "a new hand whose test classes are rebound away is refused" hand-contract

# The same inside a class body: a test_* overwritten with a non-callable,
# deleted, suppressed over an inherited test, or aliased to an async method
# on a plain TestCase (never awaited) discovers no runnable case.
branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class ATest(unittest.TestCase):
    def test_ok(self):
        pass

    test_ok = None


class BTest(unittest.TestCase):
    def test_ok(self):
        pass

    del test_ok


class Mixin:
    def test_ok(self):
        pass


class CTest(Mixin, unittest.TestCase):
    test_ok = None


class DTest(unittest.TestCase):
    async def check(self):
        pass

    test_ok = check
EOF
commit
refuses "a new hand whose tests are overwritten in the class body is refused" hand-contract

# An import replaced before the subclass is defined is not the base the
# subclass derives from, however it is spelled.
branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
from unittest import TestCase

TestCase = object


class SparrowTest(TestCase):
    def test_ok(self):
        pass
EOF
commit
refuses "a new hand deriving from a replaced TestCase import is refused" hand-contract

# A load_tests beside a valid class replaces the default suite, so the
# class earns no credit the static count can vouch for: one returning an
# empty suite discovers zero cases and exits 0.
branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass


def load_tests(loader, tests, pattern):
    return unittest.TestSuite()
EOF
commit
refuses "a new hand whose load_tests replaces the suite is refused" hand-contract

# A support module's final binding is what an import brings in: a class
# replaced there before the import is not a TestCase base.
branch
hand_sparrow
rm "$fx/hands/tests/test_sparrow.py"
mkdir -p "$fx/hands/tests/sparrow"
printf '' >"$fx/hands/tests/sparrow/__init__.py"
cat >"$fx/hands/tests/sparrow/support.py" <<'EOF'
import unittest


class Cases(unittest.TestCase):
    def test_ok(self):
        pass


Cases = object
EOF
cat >"$fx/hands/tests/sparrow/test_sparrow.py" <<'EOF'
from .support import Cases


class SparrowTest(Cases):
    pass
EOF
commit
refuses "a new hand deriving from a replaced support class is refused" hand-contract

# Package discovery does not reach a nested directory without an
# __init__.py, so a test module there holds no discoverable test.
branch
hand_sparrow
rm "$fx/hands/tests/test_sparrow.py"
mkdir -p "$fx/hands/tests/sparrow/nested"
printf '' >"$fx/hands/tests/sparrow/__init__.py"
cat >"$fx/hands/tests/sparrow/nested/test_cases.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass
EOF
commit
refuses "a new hand whose test sits in a nested non-package is refused" hand-contract

# The discoverable shapes those refusals must not swallow: a class under
# if True, a base deleted after the subclass is defined (the subclass
# still inherits its test), unittest's default test prefix, the runTest
# fallback, a plain mixin supplying the test to a TestCase, an async
# alias on IsolatedAsyncioTestCase, a load_tests that returns the suite
# it was handed, and a nested package discovery does reach.
branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest

if True:
    class SparrowTest(unittest.TestCase):
        def test_ok(self):
            pass
EOF
commit
passes "a new hand whose TestCase sits under if True passes"

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class Base(unittest.TestCase):
    def test_ok(self):
        pass


class SparrowTest(Base):
    pass


del Base
EOF
commit
passes "a new hand whose base is deleted after the subclass passes"

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def testOK(self):
        pass
EOF
commit
passes "a new hand whose test uses the default test prefix passes"

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def runTest(self):
        pass
EOF
commit
passes "a new hand whose test is only runTest passes"

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class Mixin:
    def test_ok(self):
        pass


class SparrowTest(Mixin, unittest.TestCase):
    pass
EOF
commit
passes "a new hand whose test comes from a plain mixin passes"

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.IsolatedAsyncioTestCase):
    async def check(self):
        pass

    test_ok = check
EOF
commit
passes "a new hand whose async alias sits on IsolatedAsyncioTestCase passes"

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass


def load_tests(loader, tests, pattern):
    return tests
EOF
commit
passes "a new hand whose load_tests returns the suite passes"

branch
hand_sparrow
rm "$fx/hands/tests/test_sparrow.py"
mkdir -p "$fx/hands/tests/sparrow/nested"
printf '' >"$fx/hands/tests/sparrow/__init__.py"
printf '' >"$fx/hands/tests/sparrow/nested/__init__.py"
cat >"$fx/hands/tests/sparrow/nested/test_cases.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass
EOF
commit
passes "a new hand whose test sits in a nested package passes"

# A valid test file nested deeper than the recursion limit -- a sum of
# 1,200 operands parses and compiles -- must not abort the gate: the
# count walks it iteratively and still finds the test.
branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass
EOF
python3 -c 'print("x = " + " + ".join(["1"] * 1200))' \
  >>"$fx/hands/tests/test_sparrow.py"
commit
passes "a new hand whose test holds a deeply nested expression passes"

# The bindings discovery reads are the ones left after every statement
# that definitely runs: a del in a finally block removes the class, a
# del in a try body may remove it and cannot be vouched for, an alias
# keeps the class when the original name is deleted, and a walrus a
# constant short-circuit makes unreachable never binds -- while one
# that does run replaces the class.
branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass


try:
    pass
finally:
    del SparrowTest
EOF
commit
refuses "a new hand whose test class is deleted in a finally block is refused" hand-contract

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass


try:
    del SparrowTest
except Exception:
    pass
EOF
commit
refuses "a new hand whose test class may be deleted in a try body is refused" hand-contract

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class Cases(unittest.TestCase):
    def test_ok(self):
        pass


Alias = Cases
del Cases
EOF
commit
passes "a new hand whose test class survives under an alias passes"

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass


False and (SparrowTest := None)
EOF
commit
passes "a new hand whose test class a short-circuited walrus never replaces passes"

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass


True and (SparrowTest := None)
EOF
commit
refuses "a new hand whose test class a walrus replaces is refused" hand-contract

# Only a bare pass-through load_tests is proven: one that clears the
# suite in place and returns the same object discovers zero cases, so
# it earns no credit. load_tests = None is no hook at all.
branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass


def load_tests(loader, tests, pattern):
    tests._tests.clear()
    return tests
EOF
commit
refuses "a new hand whose load_tests clears the suite is refused" hand-contract

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass


load_tests = None
EOF
commit
passes "a new hand whose load_tests is None passes"

# A sibling support module may re-export unittest's own base under
# another name; deriving from it counts. Replacing that name in the
# support module afterwards exports the replacement, not the base.
branch
hand_sparrow
rm "$fx/hands/tests/test_sparrow.py"
mkdir -p "$fx/hands/tests/sparrow"
printf '' >"$fx/hands/tests/sparrow/__init__.py"
printf 'from unittest import TestCase as Base\n' \
  >"$fx/hands/tests/sparrow/support.py"
cat >"$fx/hands/tests/sparrow/test_sparrow.py" <<'EOF'
from .support import Base


class SparrowTest(Base):
    def test_ok(self):
        pass
EOF
commit
passes "a new hand deriving from a sibling re-export of TestCase passes"

branch
hand_sparrow
rm "$fx/hands/tests/test_sparrow.py"
mkdir -p "$fx/hands/tests/sparrow"
printf '' >"$fx/hands/tests/sparrow/__init__.py"
cat >"$fx/hands/tests/sparrow/support.py" <<'EOF'
from unittest import TestCase as Base

Base = object
EOF
cat >"$fx/hands/tests/sparrow/test_sparrow.py" <<'EOF'
from .support import Base


class SparrowTest(Base):
    def test_ok(self):
        pass
EOF
commit
refuses "a new hand deriving from a replaced re-export is refused" hand-contract

# Inside the class body, an alias takes the kind of the module name it
# names, and a property is not a callable the loader collects.
branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest

helper = None


class SparrowTest(unittest.TestCase):
    test_ok = helper
EOF
commit
refuses "a new hand whose test is aliased to a module None is refused" hand-contract

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    @property
    def test_ok(self):
        pass
EOF
commit
refuses "a new hand whose only test is a property is refused" hand-contract

# Bases are the objects they name, not their spelling: X and Y bound
# to one pair of plain classes before Left and another pair before
# Right are four classes, so Right's non-callable override precedes
# the test it suppresses and discovery finds no case.
branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class A(unittest.TestCase):
    def test_ok(self):
        pass


class P1:
    pass


class P2:
    pass


X = P1
Y = P2


class Left(A, X, Y):
    pass


class P3:
    pass


class P4:
    pass


X = P3
Y = P4


class Right(A, Y, X):
    test_ok = None


class Cases(Left, Right):
    pass


del A, Left, Right
EOF
commit
refuses "a new hand whose bases are rebound between subclasses is refused" hand-contract

# A hierarchy Python cannot build earns no credit: an inconsistent
# order, and TestCase before IsolatedAsyncioTestCase, which derives
# from it. The reversed order is a real class and passes.
branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class A(unittest.TestCase):
    def test_ok(self):
        pass


class X:
    pass


class Y:
    pass


class Left(A, X, Y):
    pass


class Right(A, Y, X):
    test_ok = None


class Cases(Left, Right):
    pass


del A, Left, Right
EOF
commit
refuses "a new hand whose test hierarchy is inconsistent is refused" hand-contract

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase, unittest.IsolatedAsyncioTestCase):
    def test_ok(self):
        pass
EOF
commit
refuses "a new hand with TestCase before IsolatedAsyncioTestCase is refused" hand-contract

branch
hand_sparrow
cat >"$fx/hands/tests/test_sparrow.py" <<'EOF'
import unittest


class SparrowTest(unittest.IsolatedAsyncioTestCase, unittest.TestCase):
    def test_ok(self):
        pass
EOF
commit
passes "a new hand with IsolatedAsyncioTestCase before TestCase passes"

# A package load_tests stops discovery descending: the hook is handed
# only the package __init__'s own tests, so a test in a descendant
# module earns nothing, one in the __init__ itself still counts, and
# a nested package's hook does not stop a reachable sibling counting.
branch
hand_sparrow
rm "$fx/hands/tests/test_sparrow.py"
mkdir -p "$fx/hands/tests/sparrow"
cat >"$fx/hands/tests/sparrow/__init__.py" <<'EOF'
def load_tests(loader, suite, pattern):
    return suite
EOF
cat >"$fx/hands/tests/sparrow/test_cases.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass
EOF
commit
refuses "a new hand whose package load_tests hides its only test is refused" hand-contract

branch
hand_sparrow
rm "$fx/hands/tests/test_sparrow.py"
mkdir -p "$fx/hands/tests/sparrow"
cat >"$fx/hands/tests/sparrow/__init__.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass


def load_tests(loader, suite, pattern):
    return suite
EOF
commit
passes "a new hand whose package load_tests returns its own test passes"

branch
hand_sparrow
rm "$fx/hands/tests/test_sparrow.py"
mkdir -p "$fx/hands/tests/sparrow/nested"
printf '' >"$fx/hands/tests/sparrow/__init__.py"
cat >"$fx/hands/tests/sparrow/nested/__init__.py" <<'EOF'
def load_tests(loader, suite, pattern):
    return suite
EOF
cat >"$fx/hands/tests/sparrow/nested/test_cases.py" <<'EOF'
import unittest


class NestedTest(unittest.TestCase):
    def test_ok(self):
        pass
EOF
cat >"$fx/hands/tests/sparrow/test_cases.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass
EOF
commit
passes "a new hand with a nested load_tests and a sibling test passes"

# The loader rejects a hyphenated module name before matching
# test*.py, so a test file spelled that way holds no discoverable
# test however many cases it defines.
branch
hand_sparrow
rm "$fx/hands/tests/test_sparrow.py"
mkdir -p "$fx/hands/tests/sparrow"
printf '' >"$fx/hands/tests/sparrow/__init__.py"
cat >"$fx/hands/tests/sparrow/test_cases-old.py" <<'EOF'
import unittest


class SparrowTest(unittest.TestCase):
    def test_ok(self):
        pass
EOF
commit
refuses "a new hand whose only test file is hyphenated is refused" hand-contract

# A test file that ast.parse accepts but py_compile rejects (a bare
# return) is refused once, for not parsing -- not again for holding
# no test.
branch
hand_sparrow
printf 'return\n' >"$fx/hands/tests/test_sparrow.py"
commit
code=0; run "$base" HEAD || code=$?
if [ "$code" = 1 ] && jq -e '[.refused[] | select(.rule == "hand-contract")] | length == 1' "$scratch/out" >/dev/null 2>&1; then
  pass "a new hand whose test fails py_compile is refused once"
else
  fail "a new hand whose test fails py_compile is refused once (exit $code: $(jq -c '.refused' "$scratch/out" 2>/dev/null))"
fi

# --- the gate leaves the candidate byte-for-byte unchanged ------------------------
branch
put brain/playbooks/morning.md "a change"
commit
before="$(cd "$fx" && git status --porcelain && git diff HEAD && find . -path ./.git -prune -o -type f -print0 | sort -z | xargs -0 sha256sum)"
run "$base" HEAD || true
after="$(cd "$fx" && git status --porcelain && git diff HEAD && find . -path ./.git -prune -o -type f -print0 | sort -z | xargs -0 sha256sum)"
check "the gate leaves the candidate byte-for-byte unchanged" test "$before" = "$after"

# --- before a commit: the working tree against the base ---------------------------
branch
put brain/playbooks/new.md
put bin/act "staged"
g add bin/act
code=0
run "$base" || code=$?
check "an uncommitted edit and an untracked file are refused" test "$code" = 1
check "the uncommitted edit names frozen-path" sh -c "jq -e '.refused[].rule == \"frozen-path\"' '$scratch/out' >/dev/null"
g reset -q --hard && g clean -qfd

# --- it fails closed ----------------------------------------------------------------
code=0
run no-such-ref HEAD || code=$?
check "an unknown ref is an error, not a pass" test "$code" = 2

check "the same ref twice passes" run "$base" "$base"

code=0
"$checker" --root "$scratch" "$base" >"$scratch/out" 2>"$scratch/err" || code=$?
check "a non-git root is an error, not a pass" test "$code" = 2

code=0
"$checker" >"$scratch/out" 2>"$scratch/err" || code=$?
check "no arguments is a usage error" test "$code" = 2

if [ "$failures" -gt 0 ]; then
  printf '%d failure(s)\n' "$failures" >&2
  exit 1
fi
echo "all passed"
