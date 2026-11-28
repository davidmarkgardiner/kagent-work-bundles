#!/usr/bin/env bash
# Removes only what scripts/observability/up.sh added: objects carrying its owner label in uk8s-* namespaces and the
# two cluster-scoped Prometheus RBAC objects, the Grafana provisioning volumes, and the uk8s-otel extension provider
# in istiod's mesh config. Never touches a protected namespace. Restarts the replica's Grafana pod once.
# Usage: OBS_CONTEXT=<KIND_CONTEXT> bash scripts/observability/down.sh
set -euo pipefail
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"

preflight

if "${K[@]}" -n "$OBS_NAMESPACE" get deployment uk8s-grafana >/dev/null 2>&1; then
  ops=$("${K[@]}" -n "$OBS_NAMESPACE" get deployment uk8s-grafana -o json | jq -c '
    .spec.template.spec as $s
    | ([$s.volumes // [] | to_entries[] | select(.value.name | startswith("uk8s-obs-")) | .key] | sort | reverse
        | map({op: "remove", path: "/spec/template/spec/volumes/\(.)"}))
    + ([$s.containers | to_entries[] | select(.value.name == "grafana") | .key as $c
        | (.value.volumeMounts // []) | to_entries[] | select(.value.name | startswith("uk8s-obs-")) | {c: $c, m: .key}]
        | sort_by(.m) | reverse | map({op: "remove", path: "/spec/template/spec/containers/\(.c)/volumeMounts/\(.m)"}))')
  if [[ "$ops" != "[]" ]]; then
    say "Grafana: removing the provisioning volumes (its pod restarts once)"
    "${K[@]}" -n "$OBS_NAMESPACE" patch deployment uk8s-grafana --type json -p "$ops"
  fi
fi

if "${H[@]}" status "istiod-$ISTIO_REVISION" --namespace istio-system >/dev/null 2>&1; then
  values=$("${H[@]}" get values "istiod-$ISTIO_REVISION" --namespace istio-system -o json)
  # Detect on the computed values (--all): the rendered mesh config is what counts.
  if "${H[@]}" get values "istiod-$ISTIO_REVISION" --namespace istio-system --all -o json \
      | jq -e --arg p "$MESH_PROVIDER" '[(.meshConfig.extensionProviders // [])[] | select(.name == $p)] | length > 0' >/dev/null; then
    say "removing extension provider $MESH_PROVIDER from istiod-$ISTIO_REVISION (other values kept)"
    # --set key=null does not remove a list under --reuse-values (seen on the lab, helm 3): pass the release's own
    # values without the provider, whole, on stdin.
    jq --arg p "$MESH_PROVIDER" '.meshConfig.extensionProviders = [(.meshConfig.extensionProviders // [])[] | select(.name != $p)]
        | if .meshConfig.extensionProviders == [] then del(.meshConfig.extensionProviders) else . end' <<<"$values" \
      | "${H[@]}" upgrade "istiod-$ISTIO_REVISION" istiod --repo https://blob.istio.io/istio-release/charts \
        --version "$(jq -er '.components.istio.version' "$repo_root/versions.lock.json")" \
        --namespace istio-system --reset-values -f - --wait --timeout 5m
  fi
fi

while read -r ns; do
  say "removing labelled objects in $ns"
  "${K[@]}" -n "$ns" delete deployments,services,configmaps,serviceaccounts,networkpolicies,authorizationpolicies.security.istio.io,peerauthentications.security.istio.io,referencegrants.gateway.networking.k8s.io,telemetries.telemetry.istio.io,agentgatewaypolicies.agentgateway.dev \
    -l "$OWNER_LABEL" --ignore-not-found --wait=true
done < <(uk8s_namespaces)
"${K[@]}" delete clusterrolebindings,clusterroles -l "$OWNER_LABEL" --ignore-not-found
say "removed"
