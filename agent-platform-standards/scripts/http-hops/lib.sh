#!/usr/bin/env bash
# Shared helpers for the optional lab step http-hops (scripts/http-hops). Lab only: a kind-* context, passed explicitly.
set -euo pipefail
ROOT=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
HOPS="$ROOT/scripts/http-hops"
BEFORE="$ROOT/evidence/http-hops"   # public before-state (kagent controller pod template, namespace labels)
# The live RGDs carry private lab settings (issuer, JWKS URL, gateway host), so their before-state stays outside the
# repository, like the lab issuer key; evidence/http-hops.md records their node lists and digests.
STATE=${HTTP_HOPS_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/agent-platform-standards/http-hops}
# Pod readiness waits include image pulls: a cold cache on a slow disk needs minutes (docs/CLUSTER.md, cold proof).
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}
GATEWAY_NS=uk8s-platform-gateway
JWKS_HOST=uk8s-platform-jwks.uk8s-platform-gateway.svc.cluster.local
GATEWAY_PRINCIPAL=cluster.local/ns/uk8s-platform-gateway/sa/uk8s-platform-gateway
ISTIO_REVISION=${ISTIO_REVISION:-1-31}

say() { echo "http-hops: $*"; }
die() { echo "http-hops: $*" >&2; exit 1; }

need_context() {
  CONTEXT=${1:-}
  [[ "$CONTEXT" == kind-* ]] || { echo "http-hops: usage: $(basename -- "$0") <kind-context> <jwks|a2a>" >&2; exit 2; }
  K=(kubectl --context "$CONTEXT")
}

# Refuse to start when the host is short of memory (the lab cluster is shared).
need_memory() {
  local available
  available=$(free -g | awk '/^Mem:/ {print $7}')
  [[ "$available" =~ ^[0-9]+$ ]] && (( available >= 5 )) || die "only ${available:-unknown} GiB of memory available, need 5 GiB"
}

# Print an RGD as apply-ready JSON (status and server fields dropped).
rgd_json() {
  "${K[@]}" get rgd "$1" -o json | python3 -I -c 'import json,sys; r=json.load(sys.stdin); m=r["metadata"]
print(json.dumps({"apiVersion": r["apiVersion"], "kind": r["kind"], "metadata": {k: m[k] for k in ("name","labels","annotations") if k in m}, "spec": r["spec"]}, indent=1, sort_keys=True))'
}

has_node() { "${K[@]}" get rgd "$1" -o json | python3 -I -c 'import json,sys; sys.exit(0 if any(n.get("id")==sys.argv[1] for n in json.load(sys.stdin)["spec"]["resources"]) else 1)' "$2"; }

apply_rgd() {  # JSON on stdin
  "${K[@]}" apply --server-side --force-conflicts --field-manager uk8s-kro -f - >/dev/null
  "${K[@]}" wait --for=condition=Ready "resourcegraphdefinition/$1" --timeout=120s >/dev/null
}

# The kagent controller's pod-template labels and annotations and the kagent namespace labels (what a2a changes).
kagent_state() {
  { "${K[@]}" -n kagent get deployment kagent-controller -o json; echo; "${K[@]}" get namespace kagent -o json; } \
    | python3 -I -c 'import json,sys
dec=json.JSONDecoder(); text=sys.stdin.read().strip(); d,i=dec.raw_decode(text); n,_=dec.raw_decode(text[i:].strip())
t=d["spec"]["template"]["metadata"]
print(json.dumps({"templateLabels": t.get("labels",{}), "templateAnnotations": t.get("annotations",{}), "namespaceLabels": n["metadata"].get("labels",{})}, indent=1, sort_keys=True))'
}
