#!/usr/bin/env bash
# F3 lab-only stopgap, OFF by default (BACKLOG P1-18, evidence/f3-stopgap.md). Adds one agentgateway authorization rule
# to Substrate's egress gateway config (ConfigMap atenet-egress-agentgateway-config in ate-system, see render.py): the
# kagent controller port 8083 admits only POST /kagent.runtime.v1.* from actor sandboxes; /agents/* and /api/* get 403.
# It changes a Substrate-owned (Helm) object: a helm upgrade of the substrate release puts the original back.
# agentgateway watches its config file and hot-reloads it; when no reload is logged within 150 s this script restarts
# deploy/atenet-egress (the only workload it may touch) and records the window.
# Refuses: a context that is not kind-*, less than 5 GiB available memory, or a live ConfigMap that differs from the
# recorded before state (evidence/f3-stopgap-before-configmap.yaml). Undo: scripts/f3-stopgap/rollback.sh CONTEXT.
# Usage: scripts/f3-stopgap/apply.sh [CONTEXT]   (default kind-kagent-lab)
set -euo pipefail
ctx=${1:-kind-kagent-lab}
[[ "$ctx" == kind-* ]] || { echo "f3-stopgap: refusing context '$ctx' (lab kind clusters only)" >&2; exit 2; }
ROOT=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
# F3_BEFORE: another recorded before state (the chart path records its own live ConfigMap; cluster/rebuild.sh).
BEFORE=${F3_BEFORE:-$ROOT/evidence/f3-stopgap-before-configmap.yaml}
avail_kib=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
(( avail_kib >= 5 * 1024 * 1024 )) || { echo "f3-stopgap: refused: less than 5 GiB memory available" >&2; exit 2; }
K=(kubectl --context "$ctx" -n ate-system)
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}
"${K[@]}" get configmap atenet-egress-agentgateway-config -o json \
  | python3 "$ROOT/scripts/f3-stopgap/state.py" "$BEFORE" before \
  || { echo "f3-stopgap: refused: the live ConfigMap is not the recorded before state" >&2; exit 1; }
t0=$(date -u +%FT%TZ)
python3 "$ROOT/scripts/f3-stopgap/render.py" "$BEFORE" | "${K[@]}" replace -f -
echo "f3-stopgap: ConfigMap replaced at $t0; waiting for atenet-egress to reload it"
for _ in $(seq 30); do
  if "${K[@]}" logs deploy/atenet-egress --since-time="$t0" | grep -q 'loaded config from File'; then
    echo "f3-stopgap: hot reload logged: $("${K[@]}" logs deploy/atenet-egress --since-time="$t0" | grep -m1 'loaded config from File' | cut -f1)"
    "${K[@]}" logs deploy/atenet-egress --since-time="$t0" | grep -i 'failed to reload' && exit 1
    exit 0
  fi
  sleep 5
done
echo "f3-stopgap: no reload within 150 s; restarting deploy/atenet-egress at $(date -u +%FT%TZ)"
"${K[@]}" rollout restart deploy/atenet-egress
"${K[@]}" rollout status deploy/atenet-egress --timeout="$ROLLOUT_TIMEOUT"
echo "f3-stopgap: restart done at $(date -u +%FT%TZ)"
