#!/usr/bin/env bash
# scripts/catalog/migrate.sh: move a cluster from the legacy SecureAgent graph to the catalog graph without deleting the
# CRD, the RGD or any agent (STACK-08). kro v0.10 supports both halves: kro.run/reconcile=suspended stops an instance's
# reconciliation while its generated resources keep serving, and kro.run/allow-breaking-changes=true lets the RGD's
# schema change in place (the CRD is updated, not recreated).
#
# Usage: KRO_SETTINGS=<catalog settings> bash scripts/catalog/migrate.sh [--apply] NAME=REQUEST.json [NAME=REQUEST.json ...]
#   --apply       make the changes; without it (or with --dry-run) the script checks everything and prints the plan only
#   NAME          an existing legacy SecureAgent
#   REQUEST.json  its owner request in catalog form (catalog/examples/*.json); rendered and checked offline first
# KRO_CONTEXT must reach a disposable kind cluster on this machine (scripts/stack/guard.sh kind_target: kind's own API
# server and CA, loopback or the node container, never the workbench or a protected context); anything else is refused
# before the first cluster read. With --apply, every legacy SecureAgent is suspended first. Mapped agents are rewritten to the catalog request and resumed under the
# catalog graph; their generated resources keep their names, so kro updates them in place. Unmapped agents stay
# suspended and keep serving with their last generated resources until an owner maps or retires them (listed at the end).
# Exit codes: 0 migrated (mapped agents resolved and their agents Ready), 1 failed, 2 usage.
set -euo pipefail
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
: "${KRO_SETTINGS:?set KRO_SETTINGS to the private catalog settings file}"
apply=false
maps=()
for arg in "$@"; do
  case $arg in
    --apply) apply=true ;;
    --dry-run) apply=false ;;
    *=*.json) maps+=("$arg") ;;
    *) echo "usage: KRO_SETTINGS=<FILE> bash scripts/catalog/migrate.sh [--apply] NAME=REQUEST.json ..." >&2; exit 2 ;;
  esac
done
(( ${#maps[@]} )) || { echo "migrate: map at least one legacy agent to a catalog request" >&2; exit 2; }
settings=$KRO_SETTINGS
context=$(sed -n 's/^KRO_CONTEXT=//p' "$settings" | tail -n 1)
[[ "$context" == kind-* && "$context" != kind-kagent-lab ]] || { echo "migrate: KRO_CONTEXT must name a kind proof context, not the workbench" >&2; exit 2; }
# shellcheck source=scripts/stack/guard.sh
. scripts/stack/guard.sh
kind_target "${context#kind-}" "$context" || { echo "migrate: $context is not a verified disposable kind cluster; nothing was read or changed" >&2; exit 1; }
k() { kubectl --context "$context" "$@"; }
die() { printf 'migrate: FATAL %s\n' "$*" >&2; exit 1; }
say() { printf 'migrate: %s\n' "$*"; }
work=$(mktemp -d); chmod 700 "$work"; trap 'rm -rf -- "$work"' EXIT

# 1. Everything offline first: the catalog graph, its objects and every mapped request.
graph=$(python3 -B tools/catalog/render.py graph --settings "$settings") || die "catalog graph does not render"
objects=$(python3 -B tools/catalog/render.py objects --settings "$settings") || die "catalog objects do not render"
existing=$(k get resourcegraphdefinition uk8s-secure-agent -o json) || die "no SecureAgent graph on $context"
installed=$(jq -r '.metadata.annotations["uk8s.dev/rollout-revision"] // ""' <<<"$existing")
wanted=$(jq -r '.metadata.annotations["uk8s.dev/rollout-revision"]' <<<"$graph")
resume=false
if [[ -n "$installed" ]]; then
  # Re-running an interrupted migration: a catalog graph is installed while legacy instances are still suspended.
  k get secureagents.kro.run -o json | jq -e 'any(.items[]; .metadata.annotations["kro.run/reconcile"] == "suspended")' >/dev/null \
    || die "a catalog graph is installed and no migration is in progress; use scripts/catalog/install.sh"
  resume=true
fi
declare -A request=()
for pair in "${maps[@]}"; do
  name=${pair%%=*} file=${pair#*=}
  k get "secureagent/$name" >/dev/null || die "no legacy SecureAgent $name"
  python3 -B tools/catalog/render.py request "$file" --settings "$settings" >"$work/$name.json" || die "$file is refused offline"
  [[ "$(jq -r .metadata.name "$work/$name.json")" == "$name" ]] || die "$file is not a request for $name"
  request[$name]="$work/$name.json"
done
legacy=$(k get secureagents.kro.run -o json | jq -r '.items[].metadata.name')
say "legacy agents: $(tr '\n' ' ' <<<"$legacy")"
say "mapped: ${!request[*]}"
if ! $apply; then
  say "plan for $context (verified disposable kind cluster):"
  $resume || say "  suspend every legacy SecureAgent (kro.run/reconcile=suspended)"
  [[ "$installed" == "$wanted" ]] || say "  apply the catalog admission objects and graph revision $wanted in place (installed: ${installed:-legacy})"
  say "  rewrite and resume: ${!request[*]}"
  say "dry run: nothing changed; re-run with --apply"
  exit 0
fi

if ! $resume; then
# 2. Freeze every legacy instance: kro stops reconciling it; its agent, route, policies and workers keep serving.
for name in $legacy; do
  k annotate "secureagent/$name" kro.run/reconcile=suspended --overwrite >/dev/null || die "cannot suspend $name"
done
say "all legacy instances suspended"
fi
if [[ "$installed" != "$wanted" ]]; then

# 3. Catalog admission objects (taking over the legacy policy fields), then the graph, changed in place.
printf '%s\n' "$objects" | k apply --server-side --force-conflicts --field-manager uk8s-catalog -f - >/dev/null \
  || die "cannot apply the catalog objects"
jq '.metadata.annotations["kro.run/allow-breaking-changes"] = "true"' <<<"$graph" \
  | k apply --server-side --force-conflicts --field-manager uk8s-catalog -f - >/dev/null || die "cannot apply the catalog graph"
k wait --for=condition=Ready resourcegraphdefinition/uk8s-secure-agent --timeout=180s >/dev/null || die "catalog graph not Ready"
# Ready can still describe the previous revision for a moment: wait until the CRD carries the catalog fields.
for _ in $(seq 1 60); do
  k get crd secureagents.kro.run -o json | jq -e '.spec.versions[0].schema.openAPIV3Schema.properties.spec.properties | has("modelConfig") and has("purposeText")' >/dev/null && break
  sleep 3
done
k get crd secureagents.kro.run -o json | jq -e '.spec.versions[0].schema.openAPIV3Schema.properties.spec.properties | has("modelConfig")' >/dev/null \
  || die "the SecureAgent CRD did not gain the catalog fields"
# The breaking-change opt-in is for this one migration only.
k annotate resourcegraphdefinition/uk8s-secure-agent kro.run/allow-breaking-changes- >/dev/null
# kro v0.10 keeps the CRD schema it compiled instances against: after the in-place change every rewritten instance failed
# "parse patch payload: error getting field schema for path status.selfTest" although the CRD already had the field
# (one-path proof, 28 Nov 2026). Restarting the kro controller (kro-system only; no agent, worker or route is touched)
# makes it read the updated CRD once the status schema carries the catalog fields.
for _ in $(seq 1 60); do
  k get crd secureagents.kro.run -o json | jq -e '.spec.versions[0].schema.openAPIV3Schema.properties.status.properties | has("selfTest")' >/dev/null && break
  sleep 3
done
k -n kro-system rollout restart deployment/kro >/dev/null || die "cannot restart the kro controller"
k -n kro-system rollout status deployment/kro --timeout="$ROLLOUT_TIMEOUT" >/dev/null || die "the kro controller did not come back"
say "catalog graph Ready (CRD updated in place: $(k get crd secureagents.kro.run -o jsonpath='{.metadata.uid}'))"
fi
if $resume; then
  say "resuming the migration under catalog revision $wanted"
  for name in $legacy; do
    # Under the union schema an unmapped legacy instance can no longer be written (it lacks the catalog fields), so a
    # missing suspension is reported, not forced.
    [[ "$(k get "secureagent/$name" -o jsonpath='{.metadata.annotations.kro\.run/reconcile}')" == suspended ]] \
      || say "WARNING $name is not suspended"
  done
fi

# 4. Rewrite each mapped instance to its catalog request (replace, so no legacy field survives), then resume it.
for name in "${!request[@]}"; do
  # kro v0.10 keeps the previous schema's fields in the updated CRD (live, 28 Nov: the required list became the union of
  # both graphs), so the rewritten instance keeps its legacy fields and gains the catalog ones; each catalog tool grant
  # also names its reviewed server. The catalog graph reads only the catalog fields.
  k get "secureagent/$name" -o json \
    | jq --slurpfile want "${request[$name]}" --slurpfile tools catalog/tools.json \
        '($tools[0].entries // $tools[0]) as $entries
         | .spec = (.spec + ($want[0].spec | del(.tools)))
         | .spec.tools = [$want[0].spec.tools[] | . + {server: ($entries[.entry].server // error("unknown entry " + .entry))}]
         | .spec.skills = ($want[0].spec.skills // [])
         | .metadata.annotations["kro.run/reconcile"] = "suspended"' \
    | k replace -f - >/dev/null || die "cannot rewrite $name (admission refused it?)"
  k annotate "secureagent/$name" kro.run/reconcile- >/dev/null
  # Resolved under the new graph revision and its generated agent Ready; the self-test result is reported, not awaited
  # (it needs the stack's HTTPS model route and app listener: STACK-07).
  k wait --for=condition=GraphResolved "secureagent/$name" --timeout=5m >/dev/null || die "$name did not resolve under the catalog graph"
  k -n "$name" wait --for=condition=Ready "agents.api.kagent.dev/$name-agent" --timeout=10m >/dev/null \
    || die "$name's agent is not Ready under the catalog graph"
  say "$name migrated: agent Ready, selfTest=$(k get "secureagent/$name" -o jsonpath='{.status.selfTest}')"
done
left=$(for name in $legacy; do [[ -n "${request[$name]:-}" ]] || printf '%s ' "$name"; done)
[[ -z "$left" ]] || say "still suspended (serving, not reconciled; map or retire each): $left"