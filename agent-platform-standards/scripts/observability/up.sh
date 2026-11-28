#!/usr/bin/env bash
# Adds an observability backend to the lab cluster, additively: Prometheus, an OpenTelemetry collector and Tempo in
# uk8s-observability, Grafana datasources and dashboards, per-namespace scrape and OTLP NetworkPolicies and Istio
# Telemetry in each uk8s-* namespace, a tracing AgentgatewayPolicy on each uk8s-* agentgateway Gateway, and an
# OpenTelemetry extension provider in istiod's mesh config. Never touches a protected namespace. Idempotent.
# Restarts the replica's Grafana pod once (the provisioning volumes are added to its Deployment). Run it after
# scripts/replica/up.sh: re-applying the replica's grafana.yaml with server-side apply can drop the provisioning
# volumes, and running this again puts them back.
# Usage: OBS_CONTEXT=<KIND_CONTEXT> bash scripts/observability/up.sh
# Set OBS_GRAFANA=0 for a fresh stack without the replica Grafana Deployment.
set -euo pipefail
# Pod readiness waits include image pulls: a cold cache on a slow disk needs minutes (docs/CLUSTER.md, cold proof).
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"

preflight
memory_guard
"${K[@]}" get namespace "$OBS_NAMESPACE" >/dev/null 2>&1 || die "namespace $OBS_NAMESPACE is missing: run scripts/replica/up.sh first"
"${K[@]}" get crd telemetries.telemetry.istio.io >/dev/null 2>&1 || die "Istio CRDs are missing: run scripts/replica/up.sh first"

say "Prometheus, OpenTelemetry collector, Tempo"
collector_policy | "${K[@]}" apply -f -
for file in networkpolicy.yaml prometheus.yaml otel-collector.yaml tempo.yaml grafana-provisioning.yaml; do
  render "$file" | "${K[@]}" apply -f -
done
"${K[@]}" -n "$OBS_NAMESPACE" create configmap uk8s-grafana-dashboards \
  --from-file="$repo_root/dashboards/grafana/agent-gateway.json" \
  --from-file="$repo_root/dashboards/grafana/mesh-agents.json" --dry-run=client -o yaml \
  | "${K[@]}" label --local -f - "$OWNER_LABEL" app.kubernetes.io/name=uk8s-grafana-dashboards -o yaml \
  | "${K[@]}" apply -f -

say "Istio Telemetry in each uk8s-* namespace; scrape and OTLP allow policies where the namespace is already isolated"
while read -r ns; do
  if [[ "$ns" == "$OBS_NAMESPACE" ]]; then telemetry=namespace-telemetry-logs.yaml; else telemetry=namespace-telemetry.yaml; fi
  render "$telemetry" "NAMESPACE=$ns" | "${K[@]}" apply -f -
  types=" $(isolated_types "$ns") "
  if [[ "$types" == *" Ingress "* ]]; then render namespace-scrape.yaml "NAMESPACE=$ns" | "${K[@]}" apply -f -; fi
  if [[ "$types" == *" Egress "* ]]; then render namespace-otlp.yaml "NAMESPACE=$ns" | "${K[@]}" apply -f -; fi
done < <(uk8s_namespaces)

say "tracing on each uk8s-* agentgateway Gateway"
mapfile -t gateways < <(uk8s_gateways)
if (( ${#gateways[@]} )); then
  entries=$(for ns in $(printf '%s\n' "${gateways[@]%% *}" | sort -u); do
    printf '    - group: agentgateway.dev\n      kind: AgentgatewayPolicy\n      namespace: %s\n' "$ns"
  done)
  render referencegrant.yaml | awk -v entries="$entries" '/# FROM_ENTRIES/ {print entries; next} {print}' | "${K[@]}" apply -f -
  for row in "${gateways[@]}"; do
    render gateway-tracing.yaml "NAMESPACE=${row%% *}" "GATEWAY=${row#* }" | "${K[@]}" apply -f -
  done
fi

if "${H[@]}" status "istiod-$ISTIO_REVISION" --namespace istio-system >/dev/null 2>&1; then
  say "OpenTelemetry extension provider $MESH_PROVIDER in istiod-$ISTIO_REVISION's mesh config (other values kept)"
  # The release's own values with the provider added, passed whole on stdin (--reset-values -f -): the other values stay.
  "${H[@]}" get values "istiod-$ISTIO_REVISION" --namespace istio-system -o json | jq --arg p "$MESH_PROVIDER" '
    .meshConfig.extensionProviders = ([(.meshConfig.extensionProviders // [])[] | select(.name != $p)]
    + [{name: $p, opentelemetry: {service: "uk8s-otel-collector.uk8s-observability.svc.cluster.local", port: 4317}}])' \
    | "${H[@]}" upgrade "istiod-$ISTIO_REVISION" istiod --repo https://blob.istio.io/istio-release/charts \
      --version "$(jq -er '.components.istio.version' "$repo_root/versions.lock.json")" \
      --namespace istio-system --reset-values -f - --wait --timeout 5m
else
  say "no istiod-$ISTIO_REVISION release: Telemetry tracing has no provider (access logs still work)"
fi

deployments=(uk8s-prometheus uk8s-otel-collector uk8s-tempo)
if [[ "${OBS_GRAFANA:-1}" != 0 ]]; then
  say "Grafana: provisioning volumes on the replica's Deployment (its pod restarts once)"
  patch=$(jq -cn '{spec: {template: {spec: {
    volumes: [{name: "uk8s-obs-datasources", configMap: {name: "uk8s-grafana-datasources"}},
              {name: "uk8s-obs-dashboard-provider", configMap: {name: "uk8s-grafana-dashboard-provider"}},
              {name: "uk8s-obs-dashboards", configMap: {name: "uk8s-grafana-dashboards"}}],
    containers: [{name: "grafana", volumeMounts: [
              {name: "uk8s-obs-datasources", mountPath: "/etc/grafana/provisioning/datasources"},
              {name: "uk8s-obs-dashboard-provider", mountPath: "/etc/grafana/provisioning/dashboards"},
              {name: "uk8s-obs-dashboards", mountPath: "/etc/grafana/dashboards/uk8s"}]}]}}}}')
  "${K[@]}" -n "$OBS_NAMESPACE" patch deployment uk8s-grafana --type strategic -p "$patch"
  deployments+=(uk8s-grafana)
fi

say "waiting for readiness"
for deploy in "${deployments[@]}"; do
  "${K[@]}" -n "$OBS_NAMESPACE" rollout status "deployment/$deploy" --timeout="$ROLLOUT_TIMEOUT"
done
say "ready"
