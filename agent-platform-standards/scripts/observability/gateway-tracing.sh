#!/usr/bin/env bash
# Gateway tracing only: the ReferenceGrant and a tracing AgentgatewayPolicy (with per-agent attributes) on every uk8s-*
# agentgateway Gateway that exists now. scripts/observability/up.sh does the same as part of the full backend; this
# re-runs just that part for Gateways created after it, such as the KRO platform gateway (cluster/rebuild.sh runs
# observability before the platform step, so the platform gateway had no tracing: STACK-09, lab proof 28 Nov 2026).
# Usage: OBS_CONTEXT=<KIND_CONTEXT> bash scripts/observability/gateway-tracing.sh
set -euo pipefail
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"

preflight
"${K[@]}" -n "$OBS_NAMESPACE" get deployment uk8s-otel-collector >/dev/null 2>&1 \
  || die "no collector in $OBS_NAMESPACE: run scripts/observability/up.sh first"
mapfile -t gateways < <(uk8s_gateways)
(( ${#gateways[@]} )) || { say "no uk8s-* agentgateway Gateway"; exit 0; }
entries=$(for ns in $(printf '%s\n' "${gateways[@]%% *}" | sort -u); do
  printf '    - group: agentgateway.dev\n      kind: AgentgatewayPolicy\n      namespace: %s\n' "$ns"
done)
render referencegrant.yaml | awk -v entries="$entries" '/# FROM_ENTRIES/ {print entries; next} {print}' | "${K[@]}" apply -f -
for ns in $(printf '%s\n' "${gateways[@]%% *}" | sort -u); do
  # The gateway pods export OTLP to the collector: where the namespace already isolates every pod for egress (a
  # default deny), add the same OTLP egress allow scripts/observability/up.sh adds (the platform namespace did not
  # exist when it ran, so the export timed out).
  if "${K[@]}" -n "$ns" get networkpolicy -o json \
     | jq -e 'any(.items[]; (.spec.podSelector | length == 0) and (.spec.policyTypes // [] | index("Egress")))' >/dev/null; then
    render namespace-otlp.yaml "NAMESPACE=$ns" | "${K[@]}" apply -f -
  fi
done
for row in "${gateways[@]}"; do
  render gateway-tracing.yaml "NAMESPACE=${row%% *}" "GATEWAY=${row#* }" | "${K[@]}" apply -f -
done
say "tracing on: ${gateways[*]}"
