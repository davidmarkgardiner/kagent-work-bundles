#!/usr/bin/env bash
# Adds the replica to an existing kind cluster: Istio, the uk8s-* namespaces, a
# Gateway on the existing agentgateway controller, a JWT test issuer, the
# uk8s-hello test agent and Grafana. Idempotent and additive: it refuses to touch
# a namespace it did not create. Usage: REPLICA_CONTEXT=<KIND_CONTEXT> bash scripts/replica/up.sh
set -euo pipefail
# Pod readiness waits include image pulls: a cold cache on a slow disk needs minutes (docs/CLUSTER.md, cold proof).
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}
source "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)/lib.sh"

preflight
memory_guard
for ns in istio-system "${REPLICA_NAMESPACES[@]}"; do
  owned_or_absent "$ns" || die "namespace $ns exists and was not created by the replica"
done
[[ -z "$(foreign_istio_crds)" ]] || die "the cluster has Istio CRDs from another install"
"${K[@]}" get gatewayclass agentgateway >/dev/null || die "the cluster has no agentgateway GatewayClass to reuse"

istio_version=$(pin istio)
grafana_version=$(pin grafana)
GRAFANA_IMAGE="docker.io/grafana/grafana:${grafana_version#v}@$GRAFANA_DIGEST"

work=$(mktemp -d)
chmod 700 "$work"
trap 'rm -rf "$work"' EXIT

render() {
  sed -e "s|<ISTIO_REVISION>|$ISTIO_REVISION|g" -e "s|<PYTHON_IMAGE>|$PYTHON_IMAGE|g" \
      -e "s|<GRAFANA_IMAGE>|$GRAFANA_IMAGE|g" -e "s|<JWT_ISSUER>|$JWT_ISSUER|g" \
      -e "s|<JWKS_JSON>|${jwks:-}|g" "$replica_dir/manifests/$1"
}
apply() { render "$1" | "${K[@]}" apply -f -; }

owned_namespace() { # a namespace outside the manifests, carrying the replica label
  "${K[@]}" create namespace "$1" --dry-run=client -o yaml \
    | "${K[@]}" label --local -f - "$OWNER_LABEL" "app.kubernetes.io/name=$1" -o yaml | "${K[@]}" apply -f -
}

say "namespaces"
owned_namespace istio-system
apply namespaces.yaml

say "Istio $istio_version, revision $ISTIO_REVISION"
"${H[@]}" upgrade --install istio-base base --repo "$ISTIO_CHARTS" --version "$istio_version" \
  --namespace istio-system --set defaultRevision="" --wait
sed "s|<ISTIO_REVISION>|$ISTIO_REVISION|g" "$replica_dir/istiod-values.yaml" > "$work/istiod-values.yaml"
"${H[@]}" upgrade --install "istiod-$ISTIO_REVISION" istiod --repo "$ISTIO_CHARTS" --version "$istio_version" \
  --namespace istio-system --values "$work/istiod-values.yaml" --wait --timeout 5m

say "JWT test issuer"
if ! "${K[@]}" -n uk8s-gateway get secret uk8s-jwt-issuer-signing >/dev/null 2>&1; then
  (umask 077 && openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$work/key.pem" 2>/dev/null)
  "${K[@]}" -n uk8s-gateway create secret generic uk8s-jwt-issuer-signing --from-file=key.pem="$work/key.pem" >/dev/null
fi
(umask 077 && "${K[@]}" -n uk8s-gateway get secret uk8s-jwt-issuer-signing -o jsonpath='{.data.key\.pem}' | base64 -d > "$work/key.pem")
jwks=$(python3 -I "$replica_dir/jwt.py" jwks "$work/key.pem")
rm -f "$work/key.pem"
"${K[@]}" -n uk8s-gateway create configmap uk8s-jwt-issuer-jwks --from-literal=jwks.json="$jwks" \
  --dry-run=client -o yaml | "${K[@]}" label --local -f - "$OWNER_LABEL" app.kubernetes.io/name=uk8s-jwt-issuer-jwks -o yaml \
  | "${K[@]}" apply -f -

say "Grafana admin Secret"
if ! "${K[@]}" -n uk8s-observability get secret uk8s-grafana-admin >/dev/null 2>&1; then
  (umask 077 && openssl rand -hex 24 | tr -d '\n' > "$work/password")
  "${K[@]}" -n uk8s-observability create secret generic uk8s-grafana-admin --from-file="$work/password" >/dev/null
  rm -f "$work/password"
fi

say "mesh and network policy, gateway, agent, Grafana"
apply mesh.yaml
apply networkpolicy.yaml
say "gateway TLS: lab CA and serving certificate"
bash "$replica_dir/tls.sh" serve uk8s-gateway uk8s-replica-gateway-tls "$GATEWAY_HOST" uk8s-replica-gateway.uk8s-gateway.svc
apply gateway.yaml
"${K[@]}" -n uk8s-agents create configmap uk8s-hello-code --from-file=hello_agent.py="$replica_dir/hello_agent.py" \
  --dry-run=client -o yaml | "${K[@]}" label --local -f - "$OWNER_LABEL" app.kubernetes.io/name=uk8s-hello-code -o yaml \
  | "${K[@]}" apply -f -
apply agent.yaml
apply grafana.yaml

say "waiting for readiness"
"${K[@]}" -n uk8s-gateway wait --for=condition=Programmed gateway/uk8s-replica-gateway --timeout=180s
"${K[@]}" -n uk8s-gateway rollout status deployment/uk8s-replica-gateway --timeout="$ROLLOUT_TIMEOUT"
"${K[@]}" -n uk8s-agents rollout status deployment/uk8s-hello --timeout="$ROLLOUT_TIMEOUT"
"${K[@]}" -n uk8s-observability rollout status deployment/uk8s-grafana --timeout="$ROLLOUT_TIMEOUT"
for _ in $(seq 1 30); do
  if "${K[@]}" -n uk8s-agents get agentgatewaypolicy uk8s-hello-auth -o json | jq -e '
      .metadata.generation as $g | [.status.ancestors[]?.conditions[]? | select(.status == "True" and .observedGeneration == $g) | .type]
      | index("Accepted") != null and index("Attached") != null' >/dev/null; then
    say "ready"
    exit 0
  fi
  sleep 2
done
die "AgentgatewayPolicy uk8s-hello-auth was not accepted and attached"
