#!/usr/bin/env bash
# The cluster/rebuild.sh "attack" hook: the break-in suite against CLUSTER_CONTEXT, which must be a kind context.
# Exit 1 when any break-in worked, 3 when a refusal could not be attributed, 2 when refused to start.
set -euo pipefail
: "${CLUSTER_CONTEXT:?set CLUSTER_CONTEXT to the kind context}"
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
output=()
if [[ -n "${ATTACK_OUTPUT_DIR:-}" ]]; then
  output=(--output-dir "$ATTACK_OUTPUT_DIR")
fi
exec python3 tests/attack/run.py --context "$CLUSTER_CONTEXT" --proof-context "$CLUSTER_CONTEXT" "${output[@]}"
