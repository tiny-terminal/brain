#!/usr/bin/env bash
# Tests the broker's frozen-draft gate (MIND_FROZEN_GATE, issue #4308).
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
python3 -m unittest discover -s "$repo/hands/tests" -t "$repo/hands/tests" -p "test_broker_frozen_gate.py"
