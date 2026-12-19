#!/usr/bin/env bash
# Tests for core_token in bin/lib/teeny.sh: the shell and the core
# (core/src/config/token.ts resolveToken) must read the same bearer from
# the same environment/file, whitespace included.
#
#   bin/test/core_token_test.sh
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
scratch="$(mktemp -d "${TMPDIR:-/tmp}/teeny-core-token.XXXXXX")"
trap 'rm -rf "$scratch"' EXIT

failures=0
pass() { printf 'ok   %s\n' "$1"; }
fail() { printf 'FAIL %s\n' "$1" >&2; failures=$((failures + 1)); }
check() { local name="$1"; shift; if "$@"; then pass "$name"; else fail "$name"; fi; }

mkdir -p "$scratch/secrets"
printf 'from-file\n' >"$scratch/secrets/core.token"

export TEENY_ROOT="$scratch" TEENY_SECRETS="$scratch/secrets"
unset OPENHUMAN_CORE_URL OPENHUMAN_WORKSPACE TEENY_BRAIN TEENY_STORAGE TEENY_STATE
# shellcheck source=bin/lib/teeny.sh
. "$here/../lib/teeny.sh"
log() { :; }

# core_token is a function in this shell; run it in a subshell with the
# environment value under test so a die() cannot end the test run.
token_with_env() { (OPENHUMAN_CORE_TOKEN="$1" core_token); }

check "a padded environment token reads as the core reads it" \
  bash -c '[ "$1" = "from-env" ]' _ "$(token_with_env ' from-env ')"
check "a whitespace-only environment token falls through to the file" \
  bash -c '[ "$1" = "from-file" ]' _ "$(token_with_env '   ')"
check "the file token is used when the environment is empty" \
  bash -c '[ "$1" = "from-file" ]' _ "$(token_with_env '')"

printf '  \n' >"$scratch/secrets/core.token"
if token_with_env '' >/dev/null 2>&1; then
  fail "a whitespace-only token file is no token, not an empty bearer"
else
  pass "a whitespace-only token file is no token, not an empty bearer"
fi
rm "$scratch/secrets/core.token"
if token_with_env '' >/dev/null 2>&1; then
  fail "no token anywhere still dies"
else
  pass "no token anywhere still dies"
fi

[ "$failures" = 0 ] || { printf '%s failed\n' "$failures" >&2; exit 1; }
printf 'all passed\n'
