#!/usr/bin/env bash
# Optional lab step http-hops: close a plain-HTTP hop on the lab cluster (BACKLOG P1-01, P1-02; evidence/http-hops.md).
#
#   apply.sh <kind-context> jwks   JWKS over HTTPS: serving certificate from the lab CA (scripts/replica/tls.sh), the
#                                   lab CA public certificate as ConfigMap uk8s-lab-ca, LabPlatform RGD transformed
#                                   (render.py lab-platform), then every SecureAgent JWKS reference moved to the TLS
#                                   backend (render.py secure-agent --jwks). Restarts the JWKS pods (uk8s-platform-gateway).
#   apply.sh <kind-context> a2a    Gateway to kagent controller over Istio mTLS: discovery label uk8s.io/mesh=enabled on
#                                   namespace kagent, a sidecar on the controller only (pod-template label istio.io/rev,
#                                   inbound capture of 8083 only, no outbound capture), agent routes moved to the controller
#                                   Service (render.py secure-agent --a2a), then AuthorizationPolicy uk8s-a2a-gateway-only
#                                   (DENY /agents/uk8s-* unless the caller is the platform gateway's mesh identity).
#                                   RESTARTS kagent-controller once (protected namespace kagent; David's approval 28 Nov).
#
# Before-state is written once: RGDs to $STATE (outside the repository: they carry private lab settings), the kagent
# controller pod template and namespace labels to evidence/http-hops/before-kagent-controller.json. Undo: rollback.sh <context> <hop>.
# Off by default; rebuild: HTTP_HOPS=jwks,a2a cluster/rebuild.sh ... --only http-hops.
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}   # also set in lib.sh; cold-cache image pulls need minutes
need_context "${1:-}"
hop=${2:-}
need_memory
mkdir -p "$BEFORE"
(umask 077 && mkdir -p "$STATE")

save_once() {  # directory, file, command...
  local dir=$1 file=$2; shift 2
  [[ -s "$dir/$file" ]] || "$@" > "$dir/$file"
}

case "$hop" in
  jwks)
    save_once "$STATE" before-rgd-uk8s-lab-platform.json rgd_json uk8s-lab-platform
    save_once "$STATE" before-rgd-uk8s-secure-agent.json rgd_json uk8s-secure-agent
    REPLICA_CONTEXT=$CONTEXT bash "$ROOT/scripts/replica/tls.sh" serve "$GATEWAY_NS" uk8s-platform-jwks-tls \
      "$JWKS_HOST" uk8s-platform-jwks.uk8s-platform-gateway.svc
    ca=$(mktemp)   # the lab CA's public certificate only
    REPLICA_CONTEXT=$CONTEXT bash "$ROOT/scripts/replica/tls.sh" ca-cert "$ca"
    "${K[@]}" -n "$GATEWAY_NS" create configmap uk8s-lab-ca --from-file=ca.crt="$ca" --dry-run=client -o yaml \
      | "${K[@]}" label --local -f - app.kubernetes.io/name=uk8s-lab-ca app.kubernetes.io/part-of=uk8s-pki -o yaml \
      | "${K[@]}" apply -f - >/dev/null
    rgd_json uk8s-lab-platform | python3 -I "$HOPS/render.py" lab-platform | apply_rgd uk8s-lab-platform
    say "LabPlatform RGD: JWKS over HTTPS"
    sleep 5
    "${K[@]}" -n "$GATEWAY_NS" rollout status deployment/uk8s-platform-jwks --timeout="$ROLLOUT_TIMEOUT"
    rgd_json uk8s-secure-agent | python3 -I "$HOPS/render.py" secure-agent --jwks | apply_rgd uk8s-secure-agent
    say "SecureAgent RGD: JWKS through backend $GATEWAY_NS/uk8s-platform-jwks (TLS, lab CA)"
    ;;
  a2a)
    save_once "$STATE" before-rgd-uk8s-secure-agent.json rgd_json uk8s-secure-agent
    save_once "$BEFORE" before-kagent-controller.json kagent_state
    "${K[@]}" label namespace kagent uk8s.io/mesh=enabled --overwrite >/dev/null
    "${K[@]}" -n kagent patch deployment kagent-controller --type merge -p "$(python3 -I -c 'import json,sys; print(json.dumps({"spec":{"template":{"metadata":{
      "labels":{"istio.io/rev":sys.argv[1]},
      "annotations":{"traffic.sidecar.istio.io/includeInboundPorts":"8083","traffic.sidecar.istio.io/includeOutboundIPRanges":"",
                     "proxy.istio.io/config":"{\"holdApplicationUntilProxyStarts\": true}","uk8s.io/http-hops":"a2a-mesh"}}}}}))' "$ISTIO_REVISION")" >/dev/null
    "${K[@]}" -n kagent rollout status deployment/kagent-controller --timeout="$ROLLOUT_TIMEOUT"
    "${K[@]}" -n kagent get pods -l app.kubernetes.io/component=controller -o jsonpath='{.items[*].spec.containers[*].name} {.items[*].spec.initContainers[*].name}' | grep -qw istio-proxy \
      || die "the controller has no sidecar (run rollback.sh $CONTEXT a2a)"
    rgd_json uk8s-secure-agent | python3 -I "$HOPS/render.py" secure-agent --a2a | apply_rgd uk8s-secure-agent
    say "SecureAgent RGD: agent routes to Service kagent/kagent-controller"
    sed 's/<KAGENT_NAMESPACE>/kagent/' "$HOPS/a2a-authorization.yaml" | "${K[@]}" apply -f - >/dev/null
    say "AuthorizationPolicy kagent/uk8s-a2a-gateway-only applied"
    ;;
  *) echo "http-hops: usage: apply.sh <kind-context> <jwks|a2a>" >&2; exit 2 ;;
esac
say "applied $hop on $CONTEXT; now run tests/function/run.py, scripts/real-tools/prove.sh and tests/connectivity/run.py"
