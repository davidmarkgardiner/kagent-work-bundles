#!/usr/bin/env bash
# Review gate for a change that adds or edits agents (rules/review.md; docs/REVIEW-GATE.md).
#   scripts/review-agent-change.sh BASE HEAD [--out DIR] [--matrix PATH] [--denylist FILE]
# Writes DIR/review.md and DIR/review.json (default build/review). Exit 0: nothing blocks; 1: blocking findings; 2: error.
set -euo pipefail
[ $# -ge 2 ] || { echo "usage: scripts/review-agent-change.sh BASE HEAD [--out DIR] [--matrix PATH] [--denylist FILE]" >&2; exit 2; }
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
exec python3 -B "$here/tools/review/review.py" "$1" "$2" --repo "$(pwd)" "${@:3}"
