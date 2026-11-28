#!/usr/bin/env bash
# scripts/stack/bindings-check.sh: read-only check of the catalog Kubernetes tool's data permissions (STACK-13) on a
# stack built by scripts/stack/up.sh and catalog-up.sh. For every SecureAgent: the tool server's identity may read pods
# and events in the agent's namespace exactly when the agent is granted a catalog entry served by that server, and may
# never read Secrets, write, exec or act cluster-wide. SubjectAccessReviews only (kubectl auth can-i --as); changes nothing.
# Usage: scripts/stack/bindings-check.sh --cluster NAME      Exit 0 every check PASS, 1 any FAIL, 2 usage.
set -euo pipefail
cluster=''
while (($#)); do
  case $1 in
    --cluster) cluster=${2-}; shift 2 || exit 2 ;;
    *) echo "usage: bindings-check.sh --cluster NAME" >&2; exit 2 ;;
  esac
done
[[ "$cluster" =~ ^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$ && "$cluster" != kagent-lab ]] || { echo "bindings-check: --cluster NAME" >&2; exit 2; }
ROOT=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
K=(kubectl --context "kind-$cluster")
SA=system:serviceaccount:uk8s-tools-k8s:uk8s-k8s-reader
entries=$(jq -c '[to_entries[] | select(.value.server == "uk8s-k8s-reader-mcp") | .key]' "$ROOT/catalog/tools.json")
fails=0
check() { # check WANT LABEL VERB RESOURCE [SCOPE...]
  local want=$1 label=$2 got; shift 2
  got=$("${K[@]}" auth can-i "$@" --as "$SA" 2>/dev/null || true)
  if [[ "$got" == "$want" ]]; then echo "PASS $label: $got"; else echo "FAIL $label: $got (want $want)"; fails=$((fails + 1)); fi
}
# The inventory is read first and must succeed and list every catalog example agent: a failed or empty read can never
# leave only the global checks to pass.
inventory=$("${K[@]}" get secureagents.kro.run -o json | jq -er --argjson e "$entries" \
  '[.items[] | "\(.metadata.name) \(any(.spec.tools[]?; .entry as $x | $e | any(. == $x)))"] | if length == 0 then error("no SecureAgents") else .[] end') \
  || { echo "bindings-check: FAIL cannot read a nonempty SecureAgent inventory"; exit 1; }
expected=$(jq -r .metadata.name "$ROOT"/catalog/examples/*.json | sort -u)
missing=$(comm -23 <(printf '%s\n' "$expected") <(cut -d' ' -f1 <<<"$inventory" | sort -u))
[[ -z "$missing" ]] || { echo "bindings-check: FAIL expected agents missing: $(paste -sd, - <<<"$missing")"; exit 1; }
checked=0
while read -r agent granted; do
  [[ -n "$agent" ]] || continue
  want=no; [[ "$granted" == true ]] && want=yes
  check "$want" "$agent (granted=$granted) list pods" list pods -n "$agent"
  check "$want" "$agent (granted=$granted) list events" list events -n "$agent"
  check no "$agent get secrets" get secrets -n "$agent"
  check no "$agent create pods" create pods -n "$agent"
  check no "$agent delete pods" delete pods -n "$agent"
  check no "$agent create pods/exec" create pods/exec -n "$agent"
  checked=$((checked + 1))
done <<<"$inventory"
(( checked > 0 )) || { echo "bindings-check: FAIL no agent was checked"; exit 1; }
check no "cluster-wide list pods" list pods --all-namespaces
check no "cluster-wide list secrets" list secrets --all-namespaces
check no "kube-system list pods" list pods -n kube-system
echo "bindings-check: $fails failed"
(( fails == 0 ))
