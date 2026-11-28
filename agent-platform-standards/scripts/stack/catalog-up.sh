#!/usr/bin/env bash
# scripts/stack/catalog-up.sh: Layers 2 and 3 on a stack built by scripts/stack/up.sh (STACK-07): the app listener with
# its TLS certificate and private DNS name, kro, worker admission, the reviewed catalog and its SecureAgent graph, then
# one agent requested from the catalog by name, its self-test (status.selfTest=Passed) and one A2A task.
#
# Usage: scripts/stack/catalog-up.sh --cluster NAME [--from STEP | --only STEP]
# Steps: settings listener kro admission catalog agent frontdoor
# Environment: STACK_SETTINGS (as for up.sh), CATALOG_REQUEST (owner request JSON, default
#   catalog/examples/overseer-health.json), CATALOG_SKILLS (set to 0 to request the agent without skills when no
#   skills registry is published on this cluster).
# Writes its private catalog settings under ~/.local/state/agent-platform-standards/stack/NAME (no secrets).
set -euo pipefail
HERE=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
ROOT=$(CDPATH='' cd -- "$HERE/../.." && pwd -P)
LOCK="$ROOT/versions.lock.json"
HELP="$ROOT/cluster/lib/helpers.py"
STEPS=(settings listener kro admission catalog agent frontdoor)
PYTHON_IMAGE=docker.io/library/python:3.14.10-alpine3.23@sha256:f6a7dec95e6205059dccfcb07faca3ca38729ea35df01231caf1d127bacedec8
ENV_LABEL=lab
DNS_SUFFIX=stack.example.test
APP_HOST="uk8s-$ENV_LABEL.$DNS_SUFFIX"
APP_PORT=8443
MIN_STEP_GIB=5
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}

die() { printf 'catalog-up: FATAL %s\n' "$*" >&2; exit 1; }
say() { printf 'catalog-up: %s\n' "$*"; }
cluster='' from='' only=''
while (($#)); do
  case $1 in
    --cluster) cluster=${2-}; shift 2 || exit 2 ;;
    --from) from=${2-}; shift 2 || exit 2 ;;
    --only) only=${2-}; shift 2 || exit 2 ;;
    *) sed -n '6,11p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2; exit 2 ;;
  esac
done
[[ "$cluster" =~ ^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$ && "$cluster" != kagent-lab ]] || die "--cluster NAME (a cluster built by scripts/stack/up.sh)"
CTX="kind-$cluster"
K=(kubectl --context "$CTX")
H=(helm --kube-context "$CTX")
[[ "$("${K[@]}" -n uk8s-stack-system get configmap uk8s-stack-owner -o jsonpath='{.data.createdBy}' 2>/dev/null)" == scripts/stack/up.sh ]] \
  || die "$CTX was not built by scripts/stack/up.sh; nothing was changed"
pin() { python3 -I "$HELP" pin "$LOCK" "$@"; }
STATE=${XDG_STATE_HOME:-$HOME/.local/state}/agent-platform-standards/stack/$cluster
python3 -I "$HELP" private-state "$STATE" "$ROOT" || die "state must be outside the repository"
(umask 077; mkdir -p "$STATE")
SETTINGS_FILE="$STATE/catalog.env"
setting() { python3 -I "$HELP" setting "$SETTINGS_FILE" "$@"; }
work=$(mktemp -d); chmod 700 "$work"; trap 'rm -rf -- "$work"' EXIT

planned=() started=$([[ -z "$from" && -z "$only" ]] && echo 1 || echo 0)
for s in "${STEPS[@]}"; do
  [[ "$s" == "$from" ]] && started=1
  if [[ -n "$only" ]]; then [[ "$s" == "$only" ]] && planned+=("$s"); elif (( started )); then planned+=("$s"); fi
done

step_settings() {
  local issuer api_cidrs rev worker snapshot svc
  rev=$(pin istio | cut -d. -f1,2 | tr . -)
  issuer=$("${K[@]}" get --raw /.well-known/openid-configuration | jq -er .issuer)
  svc=$("${K[@]}" -n default get service kubernetes -o jsonpath='{.spec.clusterIP}')
  api_cidrs=$("${K[@]}" -n default get endpointslices -l kubernetes.io/service-name=kubernetes -o json |
    jq -er --arg svc "$svc" '[.items[].endpoints[].addresses[], $svc | . + "/32"] | unique | join(",")')
  worker="ghcr.io/kagent-dev/substrate/ateworker-gvisor:$(pin substrate)@$(pin substrate worker_image_digest)"
  snapshot=$("${K[@]}" -n ate-system get configmap ate-api-server-envvars -o jsonpath='{.data.ATE_API_SNAPSHOT_LOCATION}')
  (umask 077; cat >"$SETTINGS_FILE" <<EOF
KRO_CONTEXT=$CTX
ASM_REVISION=$rev
TRUST_DOMAIN=cluster.local
WORKER_IMAGE=$worker
KAGENT_NAMESPACE=kagent
KAGENT_CONTROLLER_SERVICE=kagent-controller
KAGENT_CONTROLLER_SERVICE_ACCOUNT=kagent-controller
CONTROLLER_POD_LABEL=kagent
SUBSTRATE_NAMESPACE=ate-system
SUBSTRATE_GATEWAY_POD_LABEL=atenet-router
SUBSTRATE_EGRESS_POD_LABEL=atenet-egress
SNAPSHOT_LOCATION=$snapshot
EMAIL_DOMAIN=example.com
ENV=$ENV_LABEL
GATEWAY_DNS_SUFFIX=$DNS_SUFFIX
GATEWAY_NAME=uk8s-stack-app
GATEWAY_NAMESPACE=uk8s-stack-app
GATEWAY_POD_LABEL=uk8s-stack-app
GATEWAY_SERVICE_ACCOUNT=uk8s-stack-app
TOOL_NAMESPACE=uk8s-tools-k8s
JWT_ISSUER=$issuer
JWKS_URL=https://kubernetes.default.svc.cluster.local/openid/v1/jwks
JWKS_CA_CONFIGMAP=kube-root-ca.crt
AGENT_JWT_ISSUER=https://idp.ate-system.svc
AGENT_JWKS_URL=https://idp.ate-system.svc/openid/v1/jwks
AGENT_JWKS_BACKEND=ate-system/uk8s-stack-actor-jwks
AGENT_SUBJECT_PREFIX=actor/
AGENT_SUBJECT_FORM=atespace
MODEL_NAME=$(python3 -I "$HELP" setting "${STACK_SETTINGS:?set STACK_SETTINGS}" MODEL_NAME)
MODEL_GATEWAY_URL=https://uk8s-stack-gateway.ate-system.svc.cluster.local/model/v1
MODEL_ROUTE_AUDIENCE=uk8s-stack-model
SKILLS_OCI_REPOSITORY=uk8s-skills-registry.uk8s-platform-skills.svc.cluster.local:5000/uk8s-skills
SELF_TEST_JWT_ISSUER=$issuer
SELF_TEST_JWKS_URL=https://kubernetes.default.svc.cluster.local/openid/v1/jwks
SELF_TEST_AGENT_ORIGIN=https://$APP_HOST:$APP_PORT
SELF_TEST_IMAGE=$PYTHON_IMAGE
SELF_TEST_API_CIDRS=$api_cidrs
SELF_TEST_CA_CONFIGMAP=uk8s-stack-app-ca
EOF
  )
  python3 -B "$ROOT/tools/catalog/render.py" check --settings "$SETTINGS_FILE" || die "catalog check failed with these settings"
}

step_listener() {
  local rev ip
  rev=$(setting ASM_REVISION)
  for ns in uk8s-stack-checks uk8s-ingress; do
    "${K[@]}" create namespace "$ns" --dry-run=client -o yaml | "${K[@]}" apply -f - >/dev/null
  done
  "${K[@]}" label namespace uk8s-stack-checks pod-security.kubernetes.io/enforce=restricted --overwrite >/dev/null
  if ! "${K[@]}" -n uk8s-stack-app get secret uk8s-stack-app-tls >/dev/null 2>&1; then
    python3 -I "$HERE/prereqs.py" app-tls "$APP_HOST" | "${K[@]}" create -f - >/dev/null || die "cannot create the app listener TLS"
  fi
  # Substrate egress verifies the worker's HTTPS destinations with one bundle: the stack gateway CA (model) and the app
  # listener CA (the agent's own tool calls).
  { "${K[@]}" -n ate-system get secret uk8s-stack-gateway-ca -o jsonpath='{.data.ca\.crt}' | base64 -d
    "${K[@]}" -n uk8s-stack-checks get configmap uk8s-stack-app-ca -o jsonpath='{.data.ca\.crt}'; } >"$work/egress-ca.pem" \
    || die "cannot read the gateway CAs"
  jq -Rs '{apiVersion: "v1", kind: "Secret", type: "Opaque", metadata: {name: "uk8s-stack-egress-upstream-ca", namespace: "ate-system"},
           data: {"ca.crt": @base64}}' "$work/egress-ca.pem" \
    | "${K[@]}" apply --server-side --force-conflicts --field-manager uk8s-stack -f - >/dev/null || die "cannot update the egress CA bundle"
  "${K[@]}" -n ate-system rollout restart deploy/atenet-egress >/dev/null
  "${K[@]}" -n ate-system rollout status deploy/atenet-egress --timeout="$ROLLOUT_TIMEOUT" >/dev/null || die "atenet-egress not ready"
  printf 'APP_GATEWAY_NAMESPACE=uk8s-stack-app\nISTIOD_SERVICE=istiod-%s\nPUBLIC_AGENT_HOST=%s\nAGENT_LISTENER_PORT=%s\nAPP_GATEWAY_TLS_SECRET=uk8s-stack-app-tls\n' \
    "$rev" "$APP_HOST" "$APP_PORT" >"$work/listener.env"
  python3 -I "$HELP" render "$ROOT/templates/stack/app-listener.yaml.tmpl" "$work/listener.env" | "${K[@]}" apply -f - >/dev/null \
    || die "cannot apply the app listener"
  "${K[@]}" -n uk8s-stack-app wait --for=condition=Programmed gateway/uk8s-stack-app --timeout=5m >/dev/null || die "app listener not Programmed"
  # Private DNS for the application host inside the cluster: the app listener's ClusterIP (CoreDNS hosts entry on this
  # proof cluster only). The external view goes to Istio.
  ip=$("${K[@]}" -n uk8s-stack-app get service uk8s-stack-app -o jsonpath='{.spec.clusterIP}')
  "${K[@]}" -n kube-system get configmap coredns -o json \
    | python3 -I "$HERE/coredns.py" "$APP_HOST" "$ip" | "${K[@]}" apply -f - >/dev/null || die "cannot add the CoreDNS host"
  "${K[@]}" -n kube-system rollout restart deploy/coredns >/dev/null
  "${K[@]}" -n kube-system rollout status deploy/coredns --timeout=3m >/dev/null || die "CoreDNS not ready"
}

step_kro() {
  local v; v=$(pin kro); v=${v#v}
  "${H[@]}" upgrade --install kro oci://registry.k8s.io/kro/charts/kro --version "$v" -n kro-system --create-namespace \
    --wait --timeout 5m >/dev/null || die "cannot install kro $v"
}

step_admission() {
  local i
  ADMISSION_CONTEXT="$CTX" KRO_SETTINGS="$SETTINGS_FILE" bash "$ROOT/scripts/admission/up.sh" --mode deny || die "admission up failed"
  # New ValidatingAdmissionPolicies take a few seconds to load: the catalog installer's worker gate failed once right
  # after this step (namespace guard probe not yet refused, uk8s-stack-final). Wait until the gate passes.
  for i in $(seq 1 24); do
    python3 -I "$ROOT/scripts/admission/gate.py" --context "$CTX" --worker-image "$(setting WORKER_IMAGE)" \
      --trust-domain "$(setting TRUST_DOMAIN)" >/dev/null 2>&1 && return 0
    sleep 5
  done
  die "worker admission gate still failing after 2 minutes"
}

step_catalog() {
  local replace=()
  # A new catalog revision may replace the installed one only while no SecureAgent exists (install.sh enforces it).
  if "${K[@]}" get crd secureagents.kro.run >/dev/null 2>&1 && [[ -z "$("${K[@]}" get secureagents.kro.run -o name)" ]]; then
    replace=(--replace-empty-catalog)
  fi
  KRO_SETTINGS="$SETTINGS_FILE" bash "$ROOT/scripts/catalog/install.sh" "${replace[@]}" || die "catalog install failed"
  "${K[@]}" get validatingadmissionpolicy uk8s-grant-matrix -o json \
    | jq -e '(.status.typeChecking.expressionWarnings // []) | length == 0' >/dev/null || die "grant matrix has type warnings"
}

step_agent() {
  local request=${CATALOG_REQUEST:-$ROOT/catalog/examples/overseer-health.json} agent t0
  python3 -B "$ROOT/tools/catalog/render.py" request "$request" --settings "$SETTINGS_FILE" >"$work/agent.json" || die "request refused offline"
  if [[ "${CATALOG_SKILLS:-1}" == 0 ]]; then jq '.spec.skills = []' "$work/agent.json" >"$work/a" && mv "$work/a" "$work/agent.json"; fi
  agent=$(jq -er .metadata.name "$work/agent.json")
  "${K[@]}" apply --dry-run=server -f "$work/agent.json" >/dev/null || die "server dry run refused the request"
  t0=$(date -u +%FT%TZ)
  "${K[@]}" apply -f "$work/agent.json" >/dev/null
  say "requested $agent at $t0"
  "${K[@]}" wait --for=jsonpath='{.status.selfTest}'=Passed "secureagent/$agent" --timeout=12m || die "self-test did not pass"
  say "self-test Passed at $(date -u +%FT%TZ)"
}

step_frontdoor() {
  local rev v issuer
  rev=$(setting ASM_REVISION); v=$(pin istio)
  issuer=$(setting JWT_ISSUER)
  # Worker admission's namespace guard: every uk8s-* namespace carries the mesh and restricted warn/audit labels.
  "${K[@]}" label namespace uk8s-ingress "istio.io/rev=$rev" uk8s.io/mesh=enabled pod-security.kubernetes.io/warn=restricted \
    pod-security.kubernetes.io/audit=restricted --overwrite >/dev/null || die "cannot label uk8s-ingress"
  "${H[@]}" upgrade --install uk8s-ingress gateway --repo https://blob.istio.io/istio-release/charts --version "$v" \
    -n uk8s-ingress --set revision="$rev" --set service.type=ClusterIP --wait --timeout 5m >/dev/null || die "cannot install the ingress"
  # The public listener presents the application host certificate (same private CA as the app listener in this proof).
  "${K[@]}" -n uk8s-stack-app get secret uk8s-stack-app-tls -o json \
    | jq '{apiVersion, kind, type, data, metadata: {name: "uk8s-stack-public-tls", namespace: "uk8s-ingress"}}' \
    | "${K[@]}" apply --server-side --field-manager uk8s-stack -f - >/dev/null || die "cannot write the public TLS Secret"
  # Istio verifies the application JWT with keys it fetches itself (jwksUri, no inline keys): the API server's
  # service-account keys stand in for the application's IdP in this proof (STACK-09).
  printf 'INGRESS_NAMESPACE=uk8s-ingress
INGRESS_APP=uk8s-ingress
PUBLIC_AGENT_HOST=%s
PUBLIC_AGENT_TLS_SECRET=uk8s-stack-public-tls
APPLICATION_ISSUER=%s
APPLICATION_JWKS_URI=%s
AGENT_LISTENER_SERVICE=uk8s-stack-app.uk8s-stack-app.svc.cluster.local
AGENT_LISTENER_PORT=%s
AGENT_LISTENER_CA_SECRET=uk8s-stack-app-ca
' \
    "$APP_HOST" "$issuer" "$(setting JWKS_URL)" "$APP_PORT" >"$work/frontdoor.env"
  python3 -I "$HELP" render "$ROOT/templates/stack/frontdoor.yaml.tmpl" "$work/frontdoor.env" >"$work/frontdoor.yaml" || die "cannot render the front door"
  "${K[@]}" apply --dry-run=server -f "$work/frontdoor.yaml" >/dev/null || die "the front door is refused"
  "${K[@]}" apply -f "$work/frontdoor.yaml" >/dev/null
  say "front door applied for $APP_HOST"
}

for s in "${planned[@]}"; do
  avail=$(free -g | awk '/^Mem:/ {print $7}')
  (( avail >= MIN_STEP_GIB )) || die "only ${avail} GiB free before step $s"
  say "step $s"
  "step_$s"
done
say "done: ${planned[*]:-}"