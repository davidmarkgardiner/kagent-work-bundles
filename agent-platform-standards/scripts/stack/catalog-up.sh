#!/usr/bin/env bash
# scripts/stack/catalog-up.sh: Layers 2 and 3 on a stack built by scripts/stack/up.sh (STACK-07): the app listener with
# its TLS certificate and private DNS name, kro, worker admission, the reviewed catalog and its SecureAgent graph, then
# one agent requested from the catalog by name, its self-test (status.selfTest=Passed) and one A2A task.
#
# Usage: scripts/stack/catalog-up.sh --cluster NAME [--from STEP | --only STEP]
# Steps: settings listener kro admission skills catalog gitlab agent bindings frontdoor
#   gitlab (STACK-14): the reviewed read-only GitLab tool server of catalog entry gitlab-readonly, only when
#   STACK_GITLAB_SETTINGS configures GitLab (scripts/real-tools/render.py gitlab-ready) and its token Secret exists in
#   uk8s-tools-gitlab (created over stdin, never printed); otherwise it is skipped cleanly. The agent step drops a grant
#   on an entry that requires settings when its server is not deployed, and says so (the agent keeps its other grants).
#   bindings (STACK-13): the catalog Kubernetes tool's read-only RoleBinding in every agent namespace whose SecureAgent is
#   granted a catalog entry served by that tool server, and none elsewhere; run it again after requesting a new agent.
# Environment: STACK_SETTINGS (as for up.sh), CATALOG_REQUEST (one or more owner request JSON files, space-separated,
#   or "all" for every catalog/examples/*.json; default catalog/examples/overseer-health.json), CATALOG_SKILLS (set to 0
#   to request the agents without skills), SKILLS_REGISTRY_IP (the skills registry's fixed Service IP; default: the
#   kubernetes Service IP plus 64009, inside kind's Service range, the address the rebuild path's settings use: the OCI
#   client pulls a private address over plain HTTP, STACK-11).
# Writes its private catalog settings under ~/.local/state/agent-platform-standards/stack/NAME (no secrets).
set -euo pipefail
HERE=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
ROOT=$(CDPATH='' cd -- "$HERE/../.." && pwd -P)
LOCK="$ROOT/versions.lock.json"
HELP="$ROOT/cluster/lib/helpers.py"
STEPS=(settings listener kro admission skills catalog gitlab agent bindings frontdoor)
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
  local issuer api_cidrs rev worker snapshot svc skills_ip mtls
  rev=$(pin istio | cut -d. -f1,2 | tr . -)
  issuer=$("${K[@]}" get --raw /.well-known/openid-configuration | jq -er .issuer)
  svc=$("${K[@]}" -n default get service kubernetes -o jsonpath='{.spec.clusterIP}')
  skills_ip=${SKILLS_REGISTRY_IP:-$(python3 -I -c 'import ipaddress, sys; print(ipaddress.ip_address(sys.argv[1]) + 64009)' "$svc")}
  python3 -I "$HELP" registry-ip "$skills_ip" || die "SKILLS_REGISTRY_IP must be an RFC1918 IPv4 address in the Service CIDR"
  # Free, or already the registry's own address on a re-run.
  [[ -z "$("${K[@]}" get services -A -o jsonpath="{range .items[?(@.spec.clusterIP=='$skills_ip')]}{.metadata.namespace}/{.metadata.name}{end}" | grep -v '^uk8s-platform-skills/uk8s-skills-registry$')" ]] \
    || die "SKILLS_REGISTRY_IP $skills_ip is used by another Service"
  api_cidrs=$("${K[@]}" -n default get endpointslices -l kubernetes.io/service-name=kubernetes -o json |
    jq -er --arg svc "$svc" '[.items[].endpoints[].addresses[], $svc | . + "/32"] | unique | join(",")')
  worker="ghcr.io/kagent-dev/substrate/ateworker-gvisor:$(pin substrate)@$(pin substrate worker_image_digest)"
  snapshot=$("${K[@]}" -n ate-system get configmap ate-api-server-envvars -o jsonpath='{.data.ATE_API_SNAPSHOT_LOCATION}')
  # STACK-16: the agent routes name the controller Service (mutual TLS) when the release meshes the controller.
  mtls=$("${H[@]}" get values substrate -n ate-system --all -o json | jq -r '.hardening.controllerMtls // false') \
    || die "cannot read the release values"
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
SKILLS_REGISTRY_IP=$skills_ip
SKILLS_OCI_REPOSITORY=$skills_ip:5000/uk8s-skills
SELF_TEST_JWT_ISSUER=$issuer
SELF_TEST_JWKS_URL=https://kubernetes.default.svc.cluster.local/openid/v1/jwks
SELF_TEST_AGENT_ORIGIN=https://$APP_HOST:$APP_PORT
SELF_TEST_IMAGE=$PYTHON_IMAGE
SELF_TEST_API_CIDRS=$api_cidrs
SELF_TEST_CA_CONFIGMAP=uk8s-stack-app-ca
CONTROLLER_MTLS=$mtls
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
  printf 'APP_GATEWAY_NAMESPACE=uk8s-stack-app\nISTIOD_SERVICE=istiod-%s\nPUBLIC_AGENT_HOST=%s\nAGENT_LISTENER_PORT=%s\nAPP_GATEWAY_TLS_SECRET_NAME=uk8s-stack-app-tls\n' \
    "$rev" "$APP_HOST" "$APP_PORT" >"$work/listener.env"
  python3 -I "$HELP" render "$ROOT/templates/stack/app-listener.yaml.tmpl" "$work/listener.env" | "${K[@]}" apply -f - >/dev/null \
    || die "cannot apply the app listener"
  "${K[@]}" -n uk8s-stack-app wait --for=condition=Programmed gateway/uk8s-stack-app --timeout=5m >/dev/null || die "app listener not Programmed"
  # Private DNS for the application host inside the cluster: the app listener's ClusterIP (CoreDNS hosts entry on this
  # proof cluster only). The external view goes to Istio.
  ip=$("${K[@]}" -n uk8s-stack-app get service uk8s-stack-app -o jsonpath='{.spec.clusterIP}')
  "${K[@]}" -n kube-system get configmap coredns -o json \
    | python3 -I "$HERE/coredns.py" "$APP_HOST" "$ip" $(jq -r --arg h "$APP_HOST" '[.[] | .server + "." + $h] | unique | .[]' "$ROOT/catalog/tools.json") \
    | "${K[@]}" apply -f - >/dev/null || die "cannot add the CoreDNS hosts"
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

# STACK-11: the reviewed skills artifact on the chart path. scripts/kro/skills.sh (the rebuild path's registry) serves the
# OCI image built reproducibly from examples/gitops/skills at a fixed Service IP; every catalog skill entry must resolve
# to exactly the reference it publishes (same digest), or the catalog is refused before it is installed.
step_skills() {
  local output published want
  output=$(KRO_SETTINGS="$SETTINGS_FILE" bash "$ROOT/scripts/kro/skills.sh") || die "scripts/kro/skills.sh failed"
  published=$(sed -n 's/^SKILLS_OCI_REF=//p' <<<"$output" | tail -n 1)
  [[ -n "$published" ]] || die "the skills registry printed no reference"
  want=$(jq -r --arg repo "$(setting SKILLS_OCI_REPOSITORY)" '[.[] | .source.oci | sub("<SKILLS_OCI_REPOSITORY>"; $repo)] | unique | .[]' \
    "$ROOT/catalog/skills.json")
  [[ "$want" == "$published" ]] || die "catalog skills ($want) do not resolve to the published artifact ($published)"
  # The registry answers the pinned manifest from inside the cluster (what the worker's skill pull asks for).
  "${K[@]}" -n uk8s-platform-skills get endpointslices -l kubernetes.io/service-name=uk8s-skills-registry \
    -o jsonpath='{.items[*].endpoints[?(@.conditions.ready==true)].addresses[0]}' | grep -q . \
    || die "the skills registry has no ready endpoint"
  say "skills published: $published"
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

step_gitlab() {
  local real=${STACK_GITLAB_SETTINGS:-} secret
  if [[ -z "$real" ]] || ! python3 -I "$ROOT/scripts/real-tools/render.py" gitlab-ready "$real"; then
    say "SKIP gitlab: no GitLab settings (STACK_GITLAB_SETTINGS); catalog entry gitlab-readonly is not deployed"
    return 0
  fi
  secret=$(python3 -I "$HELP" setting "$real" GITLAB_TOKEN_SECRET_NAME)
  [[ -n "$secret" ]] || secret=$(python3 -I "$HELP" setting "$real" GITLAB_TOKEN_SECRET)
  # STACK-17 (live 2026-11-29): helm test admits only the reviewed catalog image digest, so a locally rebuilt image (a
  # different digest on another host) deployed fine and then failed the tools hook after its 5-minute deadline. Refuse
  # it here: copy the reviewed image to the proof host (docker save | docker load) instead of rebuilding it.
  local image reviewed
  image=$(python3 -I "$HELP" setting "$real" GITLAB_MCP_IMAGE)
  reviewed=$(jq -r '."gitlab-readonly".image' "$ROOT/catalog/tools.json")
  [[ "$image" == "$reviewed" ]] || die "GITLAB_MCP_IMAGE is not the reviewed catalog image of gitlab-readonly (catalog/tools.json); load that image, do not rebuild it"
  # The release's readiness gateway (helm test tools hook) is admitted beside the app listener (defect C9, live
  # 2026-11-29), as up.sh step tools does for the Kubernetes tool.
  local account
  account=$("${K[@]}" -n ate-system get deploy uk8s-stack-gateway -o jsonpath='{.spec.template.spec.serviceAccountName}') \
    || die "cannot read the stack gateway service account"
  printf 'GATEWAY_NAMESPACE=ate-system\nGATEWAY_SERVICE_ACCOUNT=%s\nGATEWAY_POD_LABEL=uk8s-stack-gateway\nTRUST_DOMAIN=cluster.local\nTOOLS_HOST=uk8s-stack-tools.ate-system.svc.cluster.local\n' \
    "$account" >"$work/stack-gateway.env"
  # The namespace first, so the token Secret can be created in it over stdin; nothing else until it exists.
  python3 -I "$ROOT/scripts/real-tools/render.py" gitlab-stack "$SETTINGS_FILE" "$real" "$work/stack-gateway.env" \
    | jq '.items |= map(select(.kind == "Namespace"))' | "${K[@]}" apply -f - >/dev/null || die "cannot create uk8s-tools-gitlab"
  if ! "${K[@]}" -n uk8s-tools-gitlab get secret "$secret" >/dev/null 2>&1; then
    say "SKIP gitlab: Secret uk8s-tools-gitlab/$secret is missing (create it over stdin, docs/REAL-TOOLS.md)"
    return 0
  fi
  # The bearer only the gateway holds (scripts/real-tools/install.sh): 32 random bytes, generated once, over stdin.
  local bearer_name=uk8s-gitlab-reader-mcp-bearer
  if ! "${K[@]}" -n uk8s-tools-gitlab get secret "$bearer_name" >/dev/null 2>&1; then
    head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' \
      | "${K[@]}" -n uk8s-tools-gitlab create secret generic "$bearer_name" --from-file=bearer=/dev/stdin >/dev/null \
      || die "cannot create the gateway bearer Secret"
  fi
  # The release's readiness backend for gitlab-readonly (ate-system) sends the same bearer (chart readiness-routes.tpl,
  # backendAuthSecret; live 2026-11-29: without it the helm test tools hook got 401 from the server).
  "${K[@]}" -n uk8s-tools-gitlab get secret "$bearer_name" -o jsonpath='{.data.bearer}' | base64 -d \
    | "${K[@]}" -n ate-system create secret generic uk8s-gitlab-reader-mcp-backend-auth --from-file=Authorization=/dev/stdin \
      --dry-run=client -o json | "${K[@]}" apply -f - >/dev/null || die "cannot write the readiness backend credential"
  python3 -I "$ROOT/scripts/real-tools/render.py" gitlab-stack "$SETTINGS_FILE" "$real" "$work/stack-gateway.env" \
    | "${K[@]}" apply --server-side --field-manager uk8s-stack -f - >/dev/null || die "cannot apply the GitLab tool server"
  "${K[@]}" -n uk8s-tools-gitlab rollout status deployment/uk8s-gitlab-reader-mcp --timeout="$ROLLOUT_TIMEOUT" >/dev/null \
    || die "the GitLab tool server is not ready"
  # STACK-17 (live 2026-11-29): an earlier catalog-up rendered an egress allow for the app listener, which isolated it
  # (every agent route 503). gitlab-stack no longer renders it; remove one left on this cluster, by name.
  "${K[@]}" -n "$(setting GATEWAY_NAMESPACE)" delete networkpolicy uk8s-gateway-real-tools-gitlab --ignore-not-found >/dev/null \
    || die "cannot remove the stale gateway egress policy uk8s-gateway-real-tools-gitlab"
  say "gitlab-readonly deployed"
}

# Grants on entries that require private settings (catalog/tools.json requiresSettings) are dropped from a request
# when their server is not deployed on this cluster, with a note; every other grant is kept as requested.
drop_undeployed() {
  local file=$1 entry server ns
  for entry in $(jq -r '[to_entries[] | select(.value.requiresSettings) | .key] | .[]' "$ROOT/catalog/tools.json"); do
    jq -e --arg e "$entry" 'any(.spec.tools[]?; .entry == $e)' "$file" >/dev/null || continue
    server=$(jq -r --arg e "$entry" '.[$e].server' "$ROOT/catalog/tools.json")
    ns=$(jq -r --arg e "$entry" '.[$e].namespace' "$ROOT/catalog/tools.json")
    "${K[@]}" -n "$ns" get deployment "$server" >/dev/null 2>&1 && continue
    jq --arg e "$entry" '.spec.tools |= map(select(.entry != $e))' "$file" >"$file.d" && mv "$file.d" "$file"
    say "SKIP grant $entry for $(jq -r .metadata.name "$file"): $server is not deployed (its settings are absent)"
  done
}

step_agent() {
  local requests=() request agent agents=() t0 failed=0
  case ${CATALOG_REQUEST:-} in
    '') requests=("$ROOT/catalog/examples/overseer-health.json") ;;
    all) requests=("$ROOT"/catalog/examples/*.json) ;;
    *) read -r -a requests <<<"$CATALOG_REQUEST" ;;
  esac
  # Everything offline and through a server dry run first: one refused request applies nothing.
  for request in "${requests[@]}"; do
    python3 -B "$ROOT/tools/catalog/render.py" request "$request" --settings "$SETTINGS_FILE" >"$work/agent.json" || die "$request refused offline"
    drop_undeployed "$work/agent.json"
    if [[ "${CATALOG_SKILLS:-1}" == 0 ]]; then jq '.spec.skills = []' "$work/agent.json" >"$work/a" && mv "$work/a" "$work/agent.json"; fi
    agent=$(jq -er .metadata.name "$work/agent.json")
    "${K[@]}" apply --dry-run=server -f "$work/agent.json" >/dev/null || die "server dry run refused $agent"
    mv "$work/agent.json" "$work/$agent.json"
    agents+=("$agent")
  done
  for agent in "${agents[@]}"; do
    t0=$(date -u +%FT%TZ)
    "${K[@]}" apply -f "$work/$agent.json" >/dev/null
    say "requested $agent at $t0"
  done
  for agent in "${agents[@]}"; do
    if "${K[@]}" wait --for=jsonpath='{.status.selfTest}'=Passed "secureagent/$agent" --timeout=12m >/dev/null; then
      say "$agent self-test Passed at $(date -u +%FT%TZ) (skills: $("${K[@]}" get "secureagent/$agent" -o jsonpath='{.spec.skills}'))"
    else
      say "FAIL $agent self-test: $("${K[@]}" get "secureagent/$agent" -o jsonpath='{.status.selfTest}')"; failed=$((failed + 1))
    fi
  done
  (( failed == 0 )) || die "$failed of ${#agents[@]} self-tests did not pass"
}

# STACK-13: the catalog Kubernetes tool server (scripts/stack/up.sh step tools: ClusterRole uk8s-k8s-reader as a rule
# template, bound only to uk8s-stack-proof) reads pods, logs, events, services, configmaps, deployments and replicasets
# in a namespace only through a RoleBinding there. Bind it in exactly the namespaces of SecureAgents granted a catalog
# entry that this server serves (catalog/tools.json), from the live SecureAgents; unbind it from any other agent
# namespace (an agent whose grant was removed). No secrets, no writes, nothing cluster-wide.
step_bindings() {
  local entries granted stale ns name uid version bindings namespaces
  entries=$(jq -c '[to_entries[] | select(.value.server == "uk8s-k8s-reader-mcp") | .key]' "$ROOT/catalog/tools.json")
  granted=$("${K[@]}" get secureagents.kro.run -o json \
    | jq -r --argjson e "$entries" '[.items[] | select(any(.spec.tools[]?; .entry as $x | $e | any(. == $x))) | .metadata.name] | join(",")')
  if [[ -n "$granted" ]]; then
    python3 -I "$ROOT/scripts/real-tools/render.py" k8s-bindings "$granted" \
      | "${K[@]}" apply --server-side --field-manager uk8s-stack -f - >/dev/null || die "cannot apply the tool RoleBindings"
  fi
  # Check every catalog-labeled binding and delete only the exact version that passed the ownership checks.
  bindings=$("${K[@]}" get rolebindings -A -l uk8s.io/catalog-managed=true -o json) || die "cannot list catalog RoleBindings"
  namespaces=$("${K[@]}" get namespaces -o json) || die "cannot list agent namespaces"
  stale=$(printf '%s\n' "$bindings" "$namespaces" | jq -s '{bindings: .[0].items, namespaces: .[1].items}' \
    | python3 -I "$ROOT/scripts/real-tools/render.py" k8s-stale "$granted") || die "cannot check the tool RoleBindings"
  while IFS=$'\t' read -r ns name uid version; do
    [[ -n "$ns" ]] || continue
    jq -n --arg uid "$uid" --arg version "$version" \
      '{apiVersion: "v1", kind: "DeleteOptions", preconditions: {uid: $uid, resourceVersion: $version}}' \
      | "${K[@]}" delete --raw "/apis/rbac.authorization.k8s.io/v1/namespaces/$ns/rolebindings/$name" -f - >/dev/null \
      || die "cannot remove the stale binding $ns/$name"
    say "removed the tool RoleBinding from $ns (no catalog grant)"
  done <<<"$stale"
  say "tool RoleBindings: ${granted:-none}"
  # STACK-14: the gateway's backend credential for the GitLab server, in each granted agent namespace that exists,
  # only when the server is deployed (step gitlab).
  if "${K[@]}" -n uk8s-tools-gitlab get deployment uk8s-gitlab-reader-mcp >/dev/null 2>&1; then
    for ns in $(jq -r '.grants[] | select(.server == "uk8s-gitlab-reader-mcp") | .namespace' "$ROOT/examples/grant-matrix.json"); do
      "${K[@]}" get namespace "$ns" >/dev/null 2>&1 || continue
      "${K[@]}" -n uk8s-tools-gitlab get secret uk8s-gitlab-reader-mcp-bearer -o jsonpath='{.data.bearer}' | base64 -d \
        | "${K[@]}" -n "$ns" create secret generic uk8s-gitlab-reader-mcp-backend-auth --from-file=Authorization=/dev/stdin \
          --dry-run=client -o json | "${K[@]}" apply -f - >/dev/null || die "cannot write the GitLab backend credential in $ns"
    done
    python3 -I "$ROOT/scripts/real-tools/render.py" gitlab-backend-auth "$ROOT/examples/grant-matrix.json" \
      | "${K[@]}" apply -f - >/dev/null || die "cannot apply the GitLab backend credential policies"
  fi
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
PUBLIC_AGENT_TLS_SECRET_NAME=uk8s-stack-public-tls
APPLICATION_ISSUER=%s
APPLICATION_JWKS_URI=%s
AGENT_LISTENER_SERVICE=uk8s-stack-app.uk8s-stack-app.svc.cluster.local
AGENT_LISTENER_PORT=%s
AGENT_LISTENER_CA_SECRET_NAME=uk8s-stack-app-ca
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