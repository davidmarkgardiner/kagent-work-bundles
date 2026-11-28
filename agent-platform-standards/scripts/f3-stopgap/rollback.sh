#!/usr/bin/env bash
# Roll back the F3 lab-only stopgap: replace Substrate's egress gateway ConfigMap with exactly the recorded before state
# (evidence/f3-stopgap-before-configmap.yaml), wait for atenet-egress to reload it (restart deploy/atenet-egress only if
# no reload is logged within 150 s), then confirm the live data equals the before state. Safe to run twice.
# Usage: scripts/f3-stopgap/rollback.sh [CONTEXT]   (default kind-kagent-lab)
set -euo pipefail
ctx=${1:-kind-kagent-lab}
[[ "$ctx" == kind-* ]] || { echo "f3-stopgap rollback: refusing context '$ctx' (lab kind clusters only)" >&2; exit 2; }
ROOT=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
# F3_BEFORE: another recorded before state (the chart path records its own live ConfigMap; cluster/rebuild.sh).
BEFORE=${F3_BEFORE:-$ROOT/evidence/f3-stopgap-before-configmap.yaml}
K=(kubectl --context "$ctx" -n ate-system)
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}
if "${K[@]}" get configmap atenet-egress-agentgateway-config -o json | python3 "$ROOT/scripts/f3-stopgap/state.py" "$BEFORE" before; then
  echo "f3-stopgap rollback: already the before state; nothing to do"
  exit 0
fi
t0=$(date -u +%FT%TZ)
"${K[@]}" replace -f "$BEFORE"
echo "f3-stopgap rollback: ConfigMap restored at $t0; waiting for atenet-egress to reload it"
reloaded=0
for _ in $(seq 30); do
  if "${K[@]}" logs deploy/atenet-egress --since-time="$t0" | grep -q 'loaded config from File'; then reloaded=1; break; fi
  sleep 5
done
if (( ! reloaded )); then
  echo "f3-stopgap rollback: no reload within 150 s; restarting deploy/atenet-egress at $(date -u +%FT%TZ)"
  "${K[@]}" rollout restart deploy/atenet-egress
  "${K[@]}" rollout status deploy/atenet-egress --timeout="$ROLLOUT_TIMEOUT"
fi
"${K[@]}" get configmap atenet-egress-agentgateway-config -o json | python3 "$ROOT/scripts/f3-stopgap/state.py" "$BEFORE" before
echo "f3-stopgap rollback: live ConfigMap equals the before state"
