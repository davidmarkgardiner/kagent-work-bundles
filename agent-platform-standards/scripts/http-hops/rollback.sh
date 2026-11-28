#!/usr/bin/env bash
# Undo the optional lab step http-hops for one hop, back to the before-state recorded by apply.sh.
#
#   rollback.sh <kind-context> jwks   SecureAgent RGD back to plain-URL JWKS (keeping a2a if it is applied), LabPlatform RGD
#                                     back to the recorded state (JWKS on 8080, PERMISSIVE exception); restarts the JWKS pods.
#                                     The serving Secret and the CA ConfigMap stay (unused, public CA only in the ConfigMap).
#   rollback.sh <kind-context> a2a    AuthorizationPolicy kagent/uk8s-a2a-gateway-only removed, agent routes back to the
#                                     static backend (keeping jwks if it is applied), controller pod template and kagent
#                                     namespace labels back to the recorded state. RESTARTS kagent-controller once.
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}   # also set in lib.sh; cold-cache image pulls need minutes
need_context "${1:-}"
hop=${2:-}
sa_before="$STATE/before-rgd-uk8s-secure-agent.json"
[[ -s "$sa_before" ]] || die "no recorded before-state ($sa_before)"

case "$hop" in
  jwks)
    lp_before="$STATE/before-rgd-uk8s-lab-platform.json"
    [[ -s "$lp_before" ]] || die "no recorded before-state ($lp_before)"
    if has_node uk8s-secure-agent a2aGrant; then
      python3 -I "$HOPS/render.py" secure-agent --a2a < "$sa_before" | apply_rgd uk8s-secure-agent
    else
      apply_rgd uk8s-secure-agent < "$sa_before"
    fi
    apply_rgd uk8s-lab-platform < "$lp_before"
    sleep 5
    "${K[@]}" -n "$GATEWAY_NS" rollout status deployment/uk8s-platform-jwks --timeout="$ROLLOUT_TIMEOUT"
    ;;
  a2a)
    state="$BEFORE/before-kagent-controller.json"
    [[ -s "$state" ]] || die "no recorded before-state ($state)"
    "${K[@]}" -n kagent delete authorizationpolicy uk8s-a2a-gateway-only --ignore-not-found >/dev/null
    if has_node uk8s-secure-agent jwksGrant; then
      python3 -I "$HOPS/render.py" secure-agent --jwks < "$sa_before" | apply_rgd uk8s-secure-agent
    else
      apply_rgd uk8s-secure-agent < "$sa_before"
    fi
    # Pod template: drop only what apply.sh added (JSON patch, so an unrelated later change stays).
    patch=$(python3 -I - "$state" <<'PY'
import json, sys
state = json.load(open(sys.argv[1]))
ops = []
for key in ("istio.io/rev",):
    if key not in state["templateLabels"]:
        ops.append({"op": "remove", "path": "/spec/template/metadata/labels/" + key.replace("/", "~1")})
for key in ("traffic.sidecar.istio.io/includeInboundPorts", "traffic.sidecar.istio.io/includeOutboundIPRanges",
            "proxy.istio.io/config", "uk8s.io/http-hops"):
    if key not in state["templateAnnotations"]:
        ops.append({"op": "remove", "path": "/spec/template/metadata/annotations/" + key.replace("/", "~1")})
print(json.dumps(ops))
PY
)
    "${K[@]}" -n kagent patch deployment kagent-controller --type json -p "$patch" >/dev/null || say "pod template already back"
    "${K[@]}" -n kagent rollout status deployment/kagent-controller --timeout="$ROLLOUT_TIMEOUT"
    python3 -I -c 'import json,sys; sys.exit(0 if "uk8s.io/mesh" in json.load(open(sys.argv[1]))["namespaceLabels"] else 1)' "$state" \
      || "${K[@]}" label namespace kagent uk8s.io/mesh- >/dev/null
    ;;
  *) echo "http-hops: usage: rollback.sh <kind-context> <jwks|a2a>" >&2; exit 2 ;;
esac
say "rolled back $hop on $CONTEXT"
