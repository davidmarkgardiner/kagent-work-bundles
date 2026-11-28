#!/usr/bin/env bash
# Install the catalog-mode SecureAgent on an explicitly targeted fresh-stack context.
# Prerequisites: the Helm stack and kro controller are running and worker admission is in Deny mode.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
: "${KRO_SETTINGS:?set KRO_SETTINGS to the private platform settings file}"
replace_empty=false
if [[ "${1:-}" == "--replace-empty-catalog" && $# == 1 ]]; then
  replace_empty=true
elif (( $# )); then
  echo "usage: KRO_SETTINGS=<FILE> bash scripts/catalog/install.sh [--replace-empty-catalog]" >&2
  exit 2
fi
settings=$KRO_SETTINGS
setting() { sed -n "s/^$1=//p" "$settings" | tail -n 1; }
context=$(setting KRO_CONTEXT)
[[ -n "$context" && "$context" != '<KRO_CONTEXT>' ]] || { echo "catalog: KRO_CONTEXT is required" >&2; exit 2; }
k() { kubectl --context "$context" "$@"; }

# Finish both renders before changing admission or the RGD.
graph=$(python3 -B tools/catalog/render.py graph --settings "$settings")
objects=$(python3 -B tools/catalog/render.py objects --settings "$settings")
revision=$(jq -er '.metadata.annotations["uk8s.dev/rollout-revision"]' <<<"$graph")
existing=$(k get resourcegraphdefinition uk8s-secure-agent --ignore-not-found -o json)
if [[ -n "$existing" ]]; then
  installed=$(jq -r '.metadata.annotations["uk8s.dev/rollout-revision"] // ""' <<<"$existing")
  if [[ -z "$installed" ]]; then
    echo "catalog: legacy SecureAgent graph present; use a fresh proof context" >&2
    exit 1
  fi
  if [[ "$installed" != "$revision" ]]; then
    existing_agents=$(k get secureagents.kro.run -o name)
    if ! $replace_empty || [[ -n "$existing_agents" ]]; then
      echo "catalog: changed revision requires a fresh proof context or --replace-empty-catalog with zero agents" >&2
      exit 1
    fi
  fi
fi

python3 -I scripts/admission/gate.py --context "$context" \
  --worker-image "$(setting WORKER_IMAGE)" --trust-domain "$(setting TRUST_DOMAIN)"
printf '%s\n' "$objects" | k apply --server-side --field-manager uk8s-catalog -f -
printf '%s\n' "$graph" | k apply --server-side --field-manager uk8s-catalog -f -
k wait --for=condition=Ready resourcegraphdefinition/uk8s-secure-agent --timeout=120s
