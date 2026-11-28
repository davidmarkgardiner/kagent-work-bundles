#!/usr/bin/env bash
# cluster/rebuild.sh: build the one cluster from nothing, or repair it, and prove it. Idempotent.
#
# The first real proof exposed integration defects. See docs/CLUSTER.md for the fixes and the next proof procedure.
#
# One install path (STACK-10): every new cluster is built through the Helm chart path (REBUILD_PATH=chart, the default
# for every cluster except kagent-lab): steps preflight stack catalog agents kagent-fence frontdoor controller-mtls
# [f3-stopgap] observability smoke attack connectivity, which call scripts/stack/up.sh (Layer 1 and its helm test), scripts/stack/catalog-up.sh (app listener,
# kro, worker admission, skills registry, catalog, every example agent from catalog names with its self-test, front
# door) and scripts/stack/frontdoor-probe.sh (a task per agent through the front door, the kill switch). Chart-path
# hardening (docs/STACK.md "Hardening"): kagent-fence (STACK-15) and controller-mtls (STACK-16) are ON by default: the
# release carries the kagent ingress NetworkPolicies and the controller's sidecar with its gateway-only
# AuthorizationPolicy (KAGENT_FENCE=0, CONTROLLER_MTLS=0 leave them out); these steps prove them live. f3-stopgap is
# optional, OFF by default and LAB ONLY (F3_STOPGAP=1): it records the live Substrate egress ConfigMap, then adds the F3
# path rule (scripts/f3-stopgap). The legacy
# steps below remain only for the existing workbench cluster kagent-lab, which was built by them and which the chart
# scripts refuse to touch (REBUILD_PATH=legacy, chosen automatically for kagent-lab).
#
# Usage: cluster/rebuild.sh [--cluster NAME] [--prove-as NAME] [--from STEP | --only STEP]
#   --cluster NAME    the cluster to build or repair (default: CLUSTER, else kagent-lab). Repairing a cluster that
#                     already exists needs its name given explicitly (--cluster or CLUSTER).
#   --prove-as NAME   proof build: create kind cluster NAME beside the one live cluster, build and prove everything
#                     there, touch nothing else. Same as ALLOW_SECOND_CLUSTER=NAME. Needs at least 12 GiB free.
#   --from STEP       run STEP and every step after it.  --only STEP   run only STEP.
#   Preflight (the one-cluster guard) always runs first.
# Steps, in order: preflight cluster gateway-api agentgateway model-route substrate kagent replica observability admission kro platform skills
#   agents [tools] [kagent-fence] smoke [f3-stopgap] [http-hops] [lab-hardening2] attack (admission before kro: scripts/kro/install.sh refuses to activate the RGDs without the worker admission gate)
#   tools: the real tool servers (scripts/real-tools, docs/REAL-TOOLS.md) the example agents are granted; REAL_TOOLS=0 skips them.
#   kagent-fence is optional and OFF by default: additive ingress NetworkPolicies in the kagent namespace
#   (policies/network/kagent-fence.yaml, docs/CLUSTER.md "kagent-fence"). It changes a namespace the platform stack owns at work,
#   so it runs only with KAGENT_FENCE=1, --only kagent-fence or --from kagent-fence; scripts/kagent-fence/rollback.sh undoes it.
#   f3-stopgap is optional, OFF by default and LAB ONLY: one agentgateway authorization rule in Substrate's egress gateway
#   config (ate-system ConfigMap atenet-egress-agentgateway-config) so actor sandboxes reach the kagent controller only for
#   POST /kagent.runtime.v1.* (F3, BACKLOG P1-18). It changes a Substrate-owned object, so it runs only with F3_STOPGAP=1,
#   --only f3-stopgap or --from f3-stopgap; scripts/f3-stopgap/rollback.sh undoes it (docs/CLUSTER.md "f3-stopgap").
# Environment: MODEL_API_KEY (the model key; only ever read here, sent to the cluster on stdin, never in argv, a file,
#   a log or the repo), CLUSTER_SETTINGS (settings file, see cluster/settings.example.env), KRO_SETTINGS (optional),
#   FORCE=1 (ignore the "already done" markers), KAGENT_CLI (an unverified kagent CLI to use instead of the pinned one).
# Every version comes from versions.lock.json. Every kubectl and helm call names context kind-$CLUSTER explicitly.
# Exit codes: 0 built and proven, 1 a step failed, 2 usage, 3 inconclusive break-in suite.
set -euo pipefail
HERE=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
ROOT=$(CDPATH='' cd -- "$HERE/.." && pwd -P)
LOCK="$ROOT/versions.lock.json"
HELP="$HERE/lib/helpers.py"
STEPS=(preflight cluster gateway-api agentgateway model-route substrate kagent replica observability admission kro platform skills agents tools kagent-fence smoke f3-stopgap http-hops lab-hardening2 attack)
PROOF_MIN_GIB=12
PROOF_MIN_INOTIFY=512

die() { printf 'rebuild: FATAL %s\n' "$*" >&2; exit 1; }
say() { printf 'rebuild: %s\n' "$*"; }
usage() { sed -n '7,26p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

# The model key stays in a shell variable; it leaves the environment so no child process inherits it.
set +x
export -n model_key
model_key=${MODEL_API_KEY-}
unset MODEL_API_KEY OPENAI_API_KEY

from='' only='' prove_as='' named=${CLUSTER:-}
while (($#)); do
  case $1 in
    --from) from=${2-}; shift 2 || { usage >&2; exit 2; } ;;
    --only) only=${2-}; shift 2 || { usage >&2; exit 2; } ;;
    --cluster) named=${2-}; shift 2 || { usage >&2; exit 2; } ;;
    --prove-as) prove_as=${2-}; shift 2 || { usage >&2; exit 2; } ;;
    -h|--help) usage; exit 0 ;;
    *) printf 'rebuild: unknown argument: %s\n' "$1" >&2; usage >&2; exit 2 ;;
  esac
done
if [[ -n "${ALLOW_SECOND_CLUSTER:-}" ]]; then
  [[ -z "$prove_as" || "$prove_as" == "$ALLOW_SECOND_CLUSTER" ]] || { echo "rebuild: --prove-as and ALLOW_SECOND_CLUSTER differ" >&2; exit 2; }
  prove_as=$ALLOW_SECOND_CLUSTER
fi
if [[ -n "$prove_as" ]]; then
  [[ -z "$named" || "$named" == "$prove_as" ]] || { echo "rebuild: --prove-as $prove_as and cluster $named differ" >&2; exit 2; }
  named=$prove_as
fi
CLUSTER=${named:-kagent-lab}
[[ "$CLUSTER" =~ ^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$ ]] || { echo "rebuild: bad cluster name: $CLUSTER" >&2; exit 2; }
REBUILD_PATH=${REBUILD_PATH:-$([[ "$CLUSTER" == kagent-lab ]] && echo legacy || echo chart)}
case $REBUILD_PATH in
  legacy) ;;
  chart)
    [[ "$CLUSTER" != kagent-lab ]] || { echo "rebuild: the chart path never targets the workbench kagent-lab" >&2; exit 2; }
    STEPS=(preflight stack catalog agents kagent-fence frontdoor controller-mtls f3-stopgap observability smoke attack connectivity) ;;
  *) echo "rebuild: REBUILD_PATH must be chart or legacy" >&2; exit 2 ;;
esac
[[ -z "$from" || -z "$only" ]] || { echo "rebuild: use --from or --only, not both" >&2; exit 2; }
for s in "$from" "$only"; do
  [[ -z "$s" || " ${STEPS[*]} " == *" $s "* ]] || { echo "rebuild: unknown step: $s (steps: ${STEPS[*]})" >&2; exit 2; }
done
CTX="kind-$CLUSTER"
export CLUSTER
K=(kubectl --context "$CTX")
H=(helm --kube-context "$CTX")

SETTINGS=${CLUSTER_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/cluster-settings.env}
STATE_DIR=${XDG_STATE_HOME:-$HOME/.local/state}/agent-platform-standards/cluster/$CLUSTER
setting() { python3 -I "$HELP" setting "$SETTINGS" "$@"; }
pin() { python3 -I "$HELP" pin "$LOCK" "$@"; }
render() { python3 -I "$HELP" render "$1" "$SETTINGS" "${@:2}"; }
sha() { sha256sum | cut -d' ' -f1; }

python3 -I "$HELP" private-state "${TMPDIR:-/tmp}" "$ROOT" || die "temporary directory must be outside the repository"
work=$(mktemp -d)
work=$(realpath -- "$work")
chmod 700 "$work"
trap 'rm -rf -- "$work"' EXIT

# Which steps run: preflight always, then the selection.
planned=()
started=$([[ -z "$from" && -z "$only" ]] && echo 1 || echo 0)
for s in "${STEPS[@]:1}"; do
  [[ "$s" == "$from" ]] && started=1
  # The real tool servers run by default: since RT-01 the example agents are granted uk8s-k8s-reader-mcp, so a build
  # without them fails the KRO proof with 503 (VM 202 proof, 2026-11-28). REAL_TOOLS=0 skips them (smoke then fails).
  [[ "$s" == tools && "${REAL_TOOLS:-1}" == 0 && "$only" != tools && "$from" != tools ]] && continue
  # The kagent namespace fence (a change to a namespace the stack owns at work): optional and off by default on the
  # legacy path; ON by default on the chart path, where the release carries it (STACK-15; KAGENT_FENCE=0 turns it off).
  [[ "$s" == kagent-fence && "${KAGENT_FENCE:-$([[ "$REBUILD_PATH" == chart ]] && echo 1 || echo 0)}" != 1 && "$only" != kagent-fence && "$from" != kagent-fence ]] && continue
  # Chart path, on by default: the app listener to kagent controller mutual TLS (STACK-16; CONTROLLER_MTLS=0 turns it off).
  [[ "$s" == controller-mtls && "${CONTROLLER_MTLS:-1}" != 1 && "$only" != controller-mtls && "$from" != controller-mtls ]] && continue
  # Optional step, off by default, lab only: the F3 path rule in Substrate's egress gateway config.
  [[ "$s" == f3-stopgap && "${F3_STOPGAP:-0}" != 1 && "$only" != f3-stopgap && "$from" != f3-stopgap ]] && continue
  # Optional step, off by default, lab only: TLS on the JWKS fetch and mesh mTLS on the gateway-to-controller hop.
  [[ "$s" == http-hops && -z "${HTTP_HOPS:-}" && "$only" != http-hops && "$from" != http-hops ]] && continue
  # Optional step, off by default, lab only: kagent Postgres without trust, kagent-tools without cluster-admin.
  [[ "$s" == lab-hardening2 && -z "${LAB_HARDENING2:-}" && "$only" != lab-hardening2 && "$from" != lab-hardening2 ]] && continue
  if [[ -n "$only" ]]; then
    [[ "$s" == "$only" ]] && planned+=("$s")
  elif (( started )); then
    planned+=("$s")
  fi
done
plans() { [[ " ${planned[*]:-} " == *" $1 "* ]]; }

# ---------------------------------------------------------------- "already done" markers
# One ConfigMap in the cluster records the inputs checksum of each finished step; a step whose inputs are unchanged
# (and whose result still exists) is skipped, so a second run changes nothing. FORCE=1 ignores the markers.
marker() {
  [[ "${FORCE:-}" != 1 ]] || return 0
  "${K[@]}" -n cluster-rebuild get configmap cluster-rebuild-state -o "jsonpath={.data.${1//-/_}}" 2>/dev/null || true
}
mark() {
  printf '{"apiVersion":"v1","kind":"ConfigMap","metadata":{"name":"cluster-rebuild-state","namespace":"cluster-rebuild"},"data":{"%s":"%s"}}\n' \
    "${1//-/_}" "$2" | "${K[@]}" apply --server-side --field-manager "cluster-rebuild-$1" -f - >/dev/null
}
releases() { "${H[@]}" list -A -o json; }
# deployed NAME CHART-VERSION: a release NAME is deployed with exactly that chart.
deployed() {
  releases | jq -e --arg n "$1" --arg c "$2" 'any(.[]; .name == $n and .status == "deployed" and .chart == $c)' >/dev/null
}
# verify_target: the kubeconfig entry kind-$CLUSTER reaches exactly the kind cluster $CLUSTER (same API server and CA as
# "kind get kubeconfig"), so a renamed or swapped context can never send this script to another cluster.
verify_target() {
  local expected actual q='jsonpath={.clusters[0].cluster.server}{" "}{.clusters[0].cluster.certificate-authority-data}'
  expected=$(kind get kubeconfig --name "$CLUSTER" 2>/dev/null | kubectl config view --raw --kubeconfig /dev/stdin --context "$CTX" --minify -o "$q" 2>/dev/null || true)
  actual=$(kubectl config view --raw --context "$CTX" --minify -o "$q" 2>/dev/null || true)
  [[ -n "$expected" && "$actual" == "$expected" ]]
}
# kind_running NAME: true unless every node container of kind cluster NAME is stopped. Fails closed: a docker error
# counts the cluster as running.
kind_running() {
  local ids
  ids=$(docker ps -q --filter "label=io.x-k8s.kind.cluster=$1" --filter status=running 2>/dev/null) || return 0
  [[ -n "$ids" ]]
}
kind_clusters() {
  local output
  output=$(kind get clusters) || return 1
  sed '/^No kind clusters/d' <<<"$output"
}

# ---------------------------------------------------------------- steps
step_preflight() {
  local tool clusters others count available need missing c live stopped
  for tool in kind kubectl helm docker jq python3 openssl curl free sha256sum realpath; do
    command -v "$tool" >/dev/null || die "missing tool: $tool"
  done
  docker info >/dev/null 2>&1 || die "Docker is not reachable"
  [[ -f "$SETTINGS" ]] || die "settings file not found: $SETTINGS (copy cluster/settings.example.env and fill it)"
  missing=$(python3 -I "$HELP" placeholders "$SETTINGS" MODEL_HOST MODEL_PORT MODEL_PATH_PREFIX MODEL_NAME MODEL_GATEWAY_HOST MODEL_ROUTE_PREFIX NODE_DNS_SERVERS)
  [[ -z "$missing" ]] || die "settings still need a value: $missing ($SETTINGS)"
  # Rebuild appends .svc.cluster.local itself; a full name here gives the model URL a doubled suffix.
  [[ "$(setting MODEL_GATEWAY_HOST)" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?\.[a-z0-9]([a-z0-9-]*[a-z0-9])?$ ]] \
    || die "MODEL_GATEWAY_HOST must be <service>.<namespace> (rebuild appends .svc.cluster.local), got $(setting MODEL_GATEWAY_HOST). Nothing was changed"
  if plans model-route || plans substrate; then
    [[ -n "$model_key" ]] || die "MODEL_API_KEY is not set (the model key is read only from this environment variable)"
  fi
  { pin kindest-node && pin kindest-node digest; } >/dev/null || die "versions.lock.json has no kindest-node pin"

  if plans kro || plans platform || plans skills || plans admission || plans tools || plans smoke || plans attack; then
    prepare_kro_settings
  fi

  # ONE CLUSTER ONLY. A proof build may add one named cluster beside the one live cluster, and nothing else.
  clusters=$(kind_clusters) || die "cannot list kind clusters"
  others=$(grep -vxF -- "$CLUSTER" <<<"$clusters" | tr '\n' ' ' | sed 's/ *$//' || true)
  count=$(wc -w <<<"$others")
  if [[ -n "$prove_as" ]]; then
    # A stopped kind cluster (every node container exited) uses no memory and serves nothing; it does not count against
    # the one live cluster. It is reported and never touched.
    live='' stopped=''
    for c in $others; do
      if kind_running "$c"; then live+=" $c"; else stopped+=" $c"; fi
    done
    live=${live# } stopped=${stopped# }
    count=$(wc -w <<<"$live")
    (( count <= 1 )) || die "a proof build allows one other running kind cluster (the live one); running: $live. Nothing was changed"
    others=${live:-none}${stopped:+ (stopped, untouched: $stopped)}
    # A new kind cluster beside a running one needs inotify instances for both kubelets: at the Ubuntu default (128) the
    # second control plane never answered and kind create failed (VM 202, 2026-11-28, evidence/stack-proof.md).
    if [[ -n "$live" ]] && ! grep -qxF -- "$CLUSTER" <<<"$clusters"; then
      inotify=$(cat -- "${INOTIFY_INSTANCES_FILE:-/proc/sys/fs/inotify/max_user_instances}" 2>/dev/null || echo 0)
      [[ "$inotify" =~ ^[0-9]+$ ]] && (( inotify >= PROOF_MIN_INOTIFY )) \
        || die "fs.inotify.max_user_instances is $inotify; a second kind cluster needs at least $PROOF_MIN_INOTIFY (sudo sysctl -w fs.inotify.max_user_instances=$PROOF_MIN_INOTIFY). Nothing was changed"
    fi
    need=$PROOF_MIN_GIB
    # Repairing or re-running an existing proof cluster adds no cluster: its own memory is already in use, so the
    # normal floor applies (the 12 GiB floor refused every re-run on a 15 GiB lab VM, cold VM proof 2026-11-28).
    if grep -qxF -- "$CLUSTER" <<<"$clusters"; then
      need=$(setting MIN_AVAILABLE_GIB 8)
      [[ "$need" =~ ^[0-9]+$ ]] || die "MIN_AVAILABLE_GIB is not a number"
    fi
  else
    [[ -z "$others" ]] || die "ONE CLUSTER ONLY: kind cluster(s) already exist: $others. Destroy them first (cluster/destroy.sh), or build a proof cluster beside them with --prove-as NAME. Nothing was changed"
    need=$(setting MIN_AVAILABLE_GIB 8)
    [[ "$need" =~ ^[0-9]+$ ]] || die "MIN_AVAILABLE_GIB is not a number"
  fi
  available=$(free -g | awk '/^Mem:/ {print $7}')
  [[ "$available" =~ ^[0-9]+$ ]] || die "cannot read available memory"
  if (( available < need )); then
    [[ -n "$prove_as" ]] && die "only ${available} GiB free; a second (proof) cluster needs at least ${need} GiB free. Nothing was changed"
    die "only ${available} GiB free, need ${need} GiB. Nothing was changed"
  fi

  if grep -qxF -- "$CLUSTER" <<<"$clusters"; then
    [[ -n "$named" ]] || die "kind cluster $CLUSTER exists; to repair or rebuild it, name it: --cluster $CLUSTER"
    verify_target || die "context $CTX does not point at kind cluster $CLUSTER (renamed by a swap?); nothing was changed"
    if [[ -n "$prove_as" ]]; then
      [[ "$(FORCE='' marker proof)" == yes ]] || die "refusing: kind cluster $CLUSTER exists and was not created as a proof build"
    fi
  fi
  say "preflight ok: cluster $CLUSTER (context $CTX), ${available} GiB free${prove_as:+, proof build beside: ${others:-none}}"
}

step_cluster() {
  local image digest created=0 previous servers want have n changed=0 clusters nodes
  image=$(pin kindest-node image)
  digest=$(pin kindest-node digest)
  clusters=$(kind_clusters) || die "cannot list kind clusters"
  if ! grep -qxF -- "$CLUSTER" <<<"$clusters"; then
    previous=$(kubectl config current-context 2>/dev/null || true)
    kind create cluster --name "$CLUSTER" --image "$image:$(pin kindest-node)@$digest" --config "$HERE/kind-config.yaml" \
      --wait 180s || die "kind create cluster $CLUSTER failed"
    # kind makes the new cluster the current context; put the user's choice back.
    if [[ -n "$previous" ]]; then
      kubectl config use-context "$previous" >/dev/null || die "cannot restore current-context $previous"
    fi
    created=1
  fi
  verify_target || die "context $CTX does not point at kind cluster $CLUSTER"
  "${K[@]}" get --raw=/readyz >/dev/null || die "cluster $CLUSTER is not ready"
  printf '{"apiVersion":"v1","kind":"Namespace","metadata":{"name":"cluster-rebuild","labels":{"app.kubernetes.io/part-of":"cluster-rebuild"}}}\n' \
    | "${K[@]}" apply --server-side --field-manager cluster-rebuild -f - >/dev/null
  if (( created )) && [[ -n "$prove_as" ]]; then mark proof yes; fi

  # Docker 29 gives kind nodes an unreachable embedded resolver and a LAN resolver may answer "::" for unknown names: write the
  # configured resolvers into each node of this cluster, only when they differ, then restart CoreDNS.
  servers=$(setting NODE_DNS_SERVERS)
  want=$(for n in $servers; do printf 'nameserver %s\n' "$n"; done; printf 'options ndots:0\n')
  nodes=$(kind get nodes --name "$CLUSTER") || die "cannot list nodes of $CLUSTER"
  [[ -n "$nodes" ]] || die "no nodes found for $CLUSTER"
  for n in $nodes; do
    have=$(docker exec "$n" cat /etc/resolv.conf) || die "cannot read resolv.conf on node $n"
    if [[ "$have" != "$want" ]]; then
      printf '%s\n' "$want" | docker exec -i "$n" sh -c 'cat > /etc/resolv.conf' || die "cannot write resolv.conf on node $n"
      changed=1
    fi
  done
  if (( changed )); then
    "${K[@]}" -n kube-system rollout restart deploy/coredns >/dev/null || die "cannot restart CoreDNS"
  fi
  "${K[@]}" -n kube-system rollout status deploy/coredns --timeout=180s >/dev/null || die "CoreDNS did not become ready"
}

step_gateway_api() {
  local v s
  v=$(pin gateway-api)
  s=$(printf 'gateway-api %s\n' "$v" | sha)
  if [[ "$(marker gateway-api)" == "$s" ]] && "${K[@]}" get crd gateways.gateway.networking.k8s.io >/dev/null 2>&1; then
    say "Gateway API $v CRDs already applied"; return 0
  fi
  "${K[@]}" apply --server-side -f "https://github.com/kubernetes-sigs/gateway-api/releases/download/$v/standard-install.yaml" >/dev/null \
    || die "cannot apply Gateway API $v"
  "${K[@]}" wait --for=condition=Established crd/gateways.gateway.networking.k8s.io \
    crd/httproutes.gateway.networking.k8s.io --timeout=120s >/dev/null || die "Gateway API CRDs did not become Established"
  mark gateway-api "$s"
}

step_agentgateway() {
  local v name
  v=$(pin agentgateway)
  for name in agentgateway-crds agentgateway; do
    if [[ "${FORCE:-}" != 1 ]] && deployed "$name" "$name-$v"; then say "$name $v already deployed"; continue; fi
    "${H[@]}" upgrade --install "$name" "oci://cr.agentgateway.dev/charts/$name" --version "$v" \
      -n agentgateway-system --create-namespace --wait --timeout 8m || die "cannot install $name $v"
  done
  "${K[@]}" wait --for=condition=Accepted gatewayclass/agentgateway --timeout=120s >/dev/null \
    || die "agentgateway GatewayClass was not Accepted"
}

step_model_route() {
  render "$HERE/manifests/model-route.yaml.tmpl" >"$work/model-route.yaml" || die "cannot render manifests/model-route.yaml.tmpl"
  # The key goes through a pipe only (printf is a builtin): never an argument, never a file.
  printf '%s' "$model_key" \
    | jq -Rs '{apiVersion: "v1", kind: "Secret", type: "Opaque",
        metadata: {name: "model-api-key", namespace: "agentgateway-system"},
        data: {Authorization: (("Bearer " + .) | @base64)}}' \
    | "${K[@]}" apply --server-side --field-manager cluster-rebuild -f - >/dev/null \
    || die "cannot apply Secret model-api-key"
  "${K[@]}" apply --server-side --field-manager cluster-rebuild -f "$work/model-route.yaml" >/dev/null \
    || die "cannot apply the model route"
  "${K[@]}" -n agentgateway-system wait gateways.gateway.networking.k8s.io/ai-gateway --for=condition=Programmed --timeout=5m >/dev/null \
    || die "Gateway ai-gateway did not become Programmed"
  "${K[@]}" -n agentgateway-system wait agentgatewaybackends.agentgateway.dev/model --for=condition=Accepted --timeout=5m >/dev/null \
    || die "AgentgatewayBackend model was not Accepted"
  local condition
  for condition in Accepted ResolvedRefs; do
    "${K[@]}" -n agentgateway-system wait httproute/model \
      --for="jsonpath={.status.parents[0].conditions[?(@.type==\"$condition\")].status}=True" --timeout=5m >/dev/null \
      || die "HTTPRoute model did not report $condition"
  done
}

kagent_version() { local v; v=$(pin kagent); printf '%s' "${v#v}"; }
substrate_version() { local v; v=$(pin substrate); printf '%s' "${v#v}"; }

# The pinned kagent CLI, verified by its sha256 before it is ever run. Prints its path.
fetch_kagent_cli() {
  local k sum dir bin tmp
  if [[ -n "${KAGENT_CLI:-}" ]]; then
    echo "rebuild: NOTICE KAGENT_CLI is set: $KAGENT_CLI is used without checksum verification" >&2
    printf '%s\n' "$KAGENT_CLI"; return 0
  fi
  k=$(kagent_version)
  sum=$(pin kagent cli_sha256_linux_amd64) || return 1
  dir="${XDG_CACHE_HOME:-$HOME/.cache}/agent-platform-standards/bin"
  bin="$dir/kagent-$k"
  if [[ -f "$bin" && "$(sha256sum <"$bin" | cut -d' ' -f1)" == "$sum" ]]; then printf '%s\n' "$bin"; return 0; fi
  mkdir -p "$dir"
  tmp=$(mktemp "$dir/.download.XXXXXX")
  curl -fsSL -o "$tmp" "https://github.com/kagent-dev/kagent/releases/download/v$k/kagent-linux-amd64" \
    || { echo "rebuild: kagent CLI download failed" >&2; return 1; }
  [[ "$(sha256sum <"$tmp" | cut -d' ' -f1)" == "$sum" ]] || { echo "rebuild: kagent CLI checksum mismatch" >&2; return 1; }
  chmod 755 "$tmp"
  mv -f -- "$tmp" "$bin"
  printf '%s\n' "$bin"
}

kagent_releases_at_pins() {
  local k s
  k=$(kagent_version); s=$(substrate_version)
  deployed kagent "kagent-$k" && deployed kagent-crds "kagent-crds-$k" \
    && deployed substrate "substrate-$s" && deployed substrate-crds "substrate-crds-$s"
}

# Substrate and kagent: the kagent 1.x CLI installs Substrate (with substrate-atelet, substrate-podcert and a
# development PostgreSQL) and then kagent, in one "kagent install". Skipped when the releases are at the pins and the
# inputs are unchanged since the last successful install.
step_substrate() {
  local k s inputs cli
  k=$(kagent_version); s=$(substrate_version)
  render "$HERE/values/kagent.yaml" >"$work/kagent-values.yaml" || die "cannot render values/kagent.yaml"
  inputs=$({ printf 'kagent %s substrate %s\n' "$k" "$s"; cat "$work/kagent-values.yaml"; } | sha)
  if [[ "$(marker substrate)" == "$inputs" ]] && kagent_releases_at_pins; then
    say "Substrate $s and kagent $k already installed"; return 0
  fi
  cli=$(fetch_kagent_cli) || die "cannot get the kagent CLI"
  # Only this cluster's context, as current-context: the CLI and the helm it runs cannot reach any other cluster.
  (umask 077 && kubectl config view --minify --flatten --raw --context "$CTX" >"$work/kubeconfig") \
    || die "cannot write the kubeconfig for $CTX"
  printf 'install:\n  defaultModelProvider: OpenAI\n  kagent:\n    version: "%s"\n    valuesFiles: ["%s"]\n  substrate:\n    version: "%s"\n' \
    "$k" "$work/kagent-values.yaml" "$s" >"$work/kagent-cli.yaml"
  # The CLI reads the provider key from its environment (OPENAI_API_KEY is the kagent CLI's own name for it).
  ( set +x; KUBECONFIG="$work/kubeconfig" OPENAI_API_KEY="$model_key" "$cli" --config "$work/kagent-cli.yaml" install ) \
    || die "kagent install failed"
  mark substrate "$inputs"
}

step_kagent() {
  kagent_releases_at_pins || die "kagent and Substrate are not deployed at the pins (run --from substrate)"
  "${K[@]}" apply --server-side --field-manager cluster-rebuild -f "$HERE/manifests/agent-hello.yaml.tmpl" >/dev/null \
    || die "cannot apply the hello Agent"
  "${K[@]}" -n kagent wait agents.api.kagent.dev/hello-substrate --for=condition=Ready --timeout=5m >/dev/null \
    || die "the hello Agent did not become Ready"
}

step_replica() {
  local inputs
  inputs=$({ printf 'istio %s grafana %s\n' "$(pin istio)" "$(pin grafana)"
             find "$ROOT/scripts/replica" -type f ! -name '*.pyc' -print0 | sort -z | xargs -0 cat; } | sha)
  if [[ "$(marker replica)" == "$inputs" ]] \
     && "${H[@]}" list -n istio-system -o json | jq -e 'any(.[]; .name == "istio-base" and .status == "deployed")' >/dev/null; then
    say "replica already up to date"; return 0
  fi
  # Replica can replace Grafana provisioning and istiod values. Invalidate before
  # running it so even an interrupted or replica-only repair leaves observability pending.
  mark observability replica-pending
  REPLICA_CONTEXT="$CTX" bash "$ROOT/scripts/replica/up.sh" || die "scripts/replica/up.sh failed"
  mark replica "$inputs"
}

step_observability() {
  local inputs
  inputs=$({ cat "$LOCK"
             find "$ROOT/scripts/observability" "$ROOT/dashboards/grafana" -type f ! -name '*.pyc' -print0 |
               sort -z | xargs -0 cat; } | sha)
  if [[ "$(marker observability)" == "$inputs" ]] &&
     "${K[@]}" -n uk8s-observability get deployment/uk8s-prometheus deployment/uk8s-otel-collector \
       deployment/uk8s-tempo authorizationpolicy.security.istio.io/uk8s-otel-collector-allow >/dev/null 2>&1; then
    say "observability already up to date"; return 0
  fi
  OBS_CONTEXT="$CTX" bash "$ROOT/scripts/observability/up.sh" || die "scripts/observability/up.sh failed"
  mark observability "$inputs"
}

# Build one context-bound settings file for every child. Compute the digest before kro applies
# its RGD, even though the registry itself is deployed after the platform.
prepare_kro_settings() {
  local source_context missing worker digest
  local sources=("$SETTINGS")
  kro_config="$work/kro-settings.env"
  if [[ -n "${KRO_SETTINGS:-}" ]]; then
    [[ -f "$KRO_SETTINGS" ]] || die "KRO_SETTINGS file not found: $KRO_SETTINGS"
    sources+=("$KRO_SETTINGS")
  fi
  source_context=$(python3 -I "$HELP" setting "${sources[-1]}" KRO_CONTEXT)
  if [[ "$source_context" != "$CTX" ]]; then
    if [[ -n "${KRO_SETTINGS:-}" || ( -n "$source_context" && "$source_context" != '<KRO_CONTEXT>' ) ]]; then
      die "settings name context '$source_context', expected $CTX"
    fi
  fi
  {
    printf 'KRO_CONTEXT=%s\n' "$CTX"
    printf 'MODEL_GATEWAY_URL=http://%s.svc.cluster.local%s/v1\n' "$(setting MODEL_GATEWAY_HOST)" "$(setting MODEL_ROUTE_PREFIX)"
    printf 'EMAIL_DOMAIN=%s\n' "$(setting EMAIL_DOMAIN example.com)"
  } | python3 -I "$HELP" kro-settings "$kro_config" "${sources[@]}" || die "cannot prepare kro settings"
  worker=$(python3 -I "$HELP" setting "$kro_config" WORKER_IMAGE)
  if [[ -z "$worker" || "$worker" == '<WORKER_IMAGE>' ]]; then
    # Admission (scripts/admission/up.sh) admits only the digest-pinned worker image; the digest is pinned beside the
    # Substrate version in versions.lock.json (evidence/review-fix-admission.md).
    worker_digest=$(pin substrate worker_image_digest) || die "versions.lock.json has no Substrate worker image digest"
    printf 'WORKER_IMAGE=ghcr.io/kagent-dev/substrate/ateworker-gvisor:v%s@%s\n' "$(substrate_version)" "$worker_digest" \
      | python3 -I "$HELP" kro-settings "$kro_config" "$kro_config" || die "cannot set worker image"
  fi
  # Admission admits only a digest-pinned worker; refuse a tag-only value here, before anything is built.
  worker=$(python3 -I "$HELP" setting "$kro_config" WORKER_IMAGE)
  [[ "$worker" =~ @sha256:[0-9a-f]{64}$ ]] \
    || die "WORKER_IMAGE must be pinned by digest or left as <WORKER_IMAGE> (rebuild then uses the lock's digest), got $worker. Nothing was changed"
  skills_ip=$(python3 -I "$HELP" setting "$kro_config" SKILLS_REGISTRY_IP)
  python3 -I "$HELP" registry-ip "$skills_ip" || die "set SKILLS_REGISTRY_IP to a free RFC1918 IPv4 address in the Service CIDR"
  digest=$(python3 -I "$ROOT/scripts/kro/lab/skills_oci.py" digest "$ROOT/examples/gitops/skills") \
    || die "cannot compute skills OCI digest"
  [[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || die "invalid skills OCI digest"
  skills_ref="SKILLS_OCI_REF=$skills_ip:5000/uk8s-skills@$digest"
  printf '%s\n' "$skills_ref" | python3 -I "$HELP" kro-settings "$kro_config" "$kro_config" || die "cannot set skills OCI reference"
  missing=$(python3 -I "$HELP" required "$kro_config" "$ROOT/rgd/uk8s-secure-agent.yaml") || die "cannot validate kro settings"
  [[ -z "$missing" ]] || die "kro settings still need a value: $missing"
  STATE_DIR=$(realpath -m -- "$STATE_DIR")
  python3 -I "$HELP" private-state "$STATE_DIR" "$ROOT" || die "cluster state must be outside the repository"
  issuer_key="${KRO_LAB_KEY:-$STATE_DIR/issuer.pem}"
  issuer_key=$(realpath -m -- "$issuer_key")
  python3 -I "$HELP" private-state "$issuer_key" "$ROOT" || die "lab issuer key must be outside the repository"
}

step_kro() {
  local install="$ROOT/scripts/kro/install.sh" want have settings inputs
  [[ -f "$install" ]] || die "scripts/kro/install.sh is missing"
  want=$(pin kro); want=${want#v}
  have=$(sed -n 's/^KRO_VERSION=//p' "$install" | head -n 1)
  [[ "$have" == "$want" ]] || die "scripts/kro/install.sh installs kro $have but versions.lock.json pins $want"
  settings=$kro_config
  inputs=$({ printf 'kro %s\n' "$want"; cat "$install" "$ROOT"/rgd/*.yaml "$settings"; } | sha)
  if [[ "$(marker kro)" == "$inputs" ]] \
     && "${K[@]}" get resourcegraphdefinition/uk8s-secure-agent >/dev/null 2>&1 \
     && "${H[@]}" list -n kro-system -o json | jq -e 'any(.[]; .name == "kro" and .status == "deployed")' >/dev/null; then
    say "kro $want and the RGDs already applied"; return 0
  fi
  KRO_SETTINGS="$settings" bash "$install" || die "scripts/kro/install.sh failed"
  mark kro "$inputs"
}

# The observability step runs before the platform gateway exists, so its tracing policy never covered it (no traces
# for any KRO agent route: STACK-09, lab proof 2026-11-28). Re-run only the gateway tracing part once the platform
# gateway is up, when the collector is installed.
platform_tracing() {
  if "${K[@]}" -n uk8s-observability get deployment/uk8s-otel-collector >/dev/null 2>&1; then
    OBS_CONTEXT="$CTX" bash "$ROOT/scripts/observability/gateway-tracing.sh" || die "scripts/observability/gateway-tracing.sh failed"
  fi
}

step_platform() {
  local lab="$ROOT/scripts/kro/lab.sh" settings inputs key
  [[ -f "$lab" ]] || die "scripts/kro/lab.sh is missing"
  settings=$kro_config
  inputs=$({
    for key in ENV GATEWAY_DNS_SUFFIX ASM_REVISION; do python3 -I "$HELP" setting "$settings" "$key"; done
    cat "$lab" "$ROOT/scripts/kro/lab/"{jwt.py,uk8s-lab-platform.yaml}
    cat "$ROOT"/examples/gitops/secure-agents/*.yaml
    printf '%s\n' "$issuer_key"
  } | sha)
  if [[ "$(marker platform)" == "$inputs" && -f "$issuer_key" ]] \
     && "${K[@]}" get labplatform/uk8s-platform-lab >/dev/null 2>&1; then
    say "platform already applied"; platform_tracing; return 0
  fi
  KRO_LAB_KEY="$issuer_key" KRO_SETTINGS="$settings" bash "$lab" || die "scripts/kro/lab.sh failed"
  platform_tracing
  mark platform "$inputs"
}

step_skills() {
  local script="$ROOT/scripts/kro/skills.sh" lab="$ROOT/scripts/kro/lab" inputs actual output
  inputs=$({ printf '%s\n' "$skills_ref" "$(python3 -I "$HELP" setting "$kro_config" ASM_REVISION)"
             cat "$script" "$lab"/{skills_oci.py,skills_registry.py,uk8s-skills-source.yaml}; } | sha)
  if [[ "$(marker skills)" == "$inputs" ]] \
     && [[ "$("${K[@]}" -n uk8s-platform-skills get svc uk8s-skills-registry -o jsonpath='{.spec.clusterIP}')" == "$skills_ip" ]] \
     && "${K[@]}" -n uk8s-platform-skills rollout status deployment/uk8s-skills-registry --timeout=10s >/dev/null 2>&1; then
    say "skills registry already up to date"
  else
    output=$(KRO_SETTINGS="$kro_config" bash "$script") || die "scripts/kro/skills.sh failed"
    actual=$(sed -n '/^SKILLS_OCI_REF=/p' <<<"$output")
    [[ "$actual" == "$skills_ref" ]] || die "skills registry published an unexpected OCI reference"
  fi
  if ! plans kro; then step_kro; fi
  python3 -I "$HELP" kro-settings "$STATE_DIR/kro-settings.env" "$kro_config" </dev/null || die "cannot save kro settings"
  if [[ "$(marker skills)" != "$inputs" ]]; then mark skills "$inputs"; fi
}

# Admission control for the uk8s-* namespaces (ValidatingAdmissionPolicy, built in): before kro and the agent team, so
# the RGDs are activated and every agent pod is admitted under the policies (the gate in scripts/kro/install.sh checks). Smoke runs the fixtures once their namespaces exist.
step_admission() {
  local up="$ROOT/scripts/admission/up.sh" settings inputs dir dirs=()
  [[ -f "$up" ]] || die "scripts/admission/up.sh is missing"
  settings=$kro_config
  for dir in scripts/admission policies/admission tests/fixtures/admission; do
    [[ -d "$ROOT/$dir" ]] && dirs+=("$ROOT/$dir")
  done
  inputs=$({ cat "$settings"; find "${dirs[@]}" -type f ! -name '*.pyc' -print0 | sort -z | xargs -0 cat; } | sha)
  if [[ "$(marker admission)" == "$inputs" ]] \
     && "${K[@]}" get validatingadmissionpolicy uk8s-agent-pod-shape >/dev/null 2>&1; then
    say "admission policies already applied"; return 0
  fi
  ADMISSION_CONTEXT="$CTX" KRO_SETTINGS="$settings" bash "$up" --mode deny || die "scripts/admission/up.sh failed"
  mark admission "$inputs"
}

# The agent team: one SecureAgent instance per owner request; kro renders each into native kagent resources.
step_agents() {
  local f name names=()
  # Worker admission gate again, right before the instances that create worker-capable namespaces (second review A1).
  python3 -I "$ROOT/scripts/admission/gate.py" --context "$CTX" \
    --worker-image "$(python3 -I "$HELP" setting "$kro_config" WORKER_IMAGE)" \
    --trust-domain "$(python3 -I "$HELP" setting "$kro_config" TRUST_DOMAIN)" || die "worker admission gate failed; no SecureAgent applied"
  for f in "$ROOT"/examples/gitops/secure-agents/*.yaml; do
    render "$f" >"$work/agent.yaml" || die "cannot render $f"
    "${K[@]}" apply --server-side --field-manager cluster-rebuild -f "$work/agent.yaml" >/dev/null || die "cannot apply $f"
    name=$(sed -n 's/^  name: //p' "$f" | head -n 1)
    names+=("secureagent/$name")
  done
  "${K[@]}" wait --for=condition=Ready "${names[@]}" --timeout="${PROVE_TIMEOUT:-600s}" >/dev/null \
    || die "the SecureAgent team did not become Ready"
  say "agent team Ready"
}

# Optional: the real read-only Kubernetes MCP server and its per-agent gateway grants, then their live proof
# (scripts/real-tools; GitLab stays disabled until David's settings and Secret exist, docs/REAL-TOOLS.md).
step_tools() {
  [[ -f "$ROOT/scripts/real-tools/install.sh" ]] || die "scripts/real-tools/install.sh is missing"
  KRO_SETTINGS="$kro_config" bash "$ROOT/scripts/real-tools/install.sh" || die "scripts/real-tools/install.sh failed"
  KRO_LAB_KEY="$issuer_key" KRO_SETTINGS="$kro_config" bash "$ROOT/scripts/real-tools/prove.sh" || die "real tools proof failed"
}

# Optional, off by default: additive ingress NetworkPolicies in the kagent namespace (F1, F2 of the connectivity
# matrix), then their live proof (drops with a matched positive control, UI port-forward, pods Ready). Additive only:
# nothing in kagent is changed or restarted. Undo: scripts/kagent-fence/rollback.sh kind-$CLUSTER.
step_kagent_fence() {
  local manifest="$ROOT/policies/network/kagent-fence.yaml"
  [[ -f "$manifest" ]] || die "$manifest is missing"
  (umask 077; mkdir -p "$STATE_DIR")
  render "$manifest" | "${K[@]}" apply -f - || die "kagent-fence apply failed"
  python3 -I "$ROOT/scripts/kagent-fence/prove.py" --phase after --context "$CTX" --out "$STATE_DIR/kagent-fence-probe.json" \
    || die "kagent-fence proof failed; undo with scripts/kagent-fence/rollback.sh $CTX"
  say "kagent-fence applied and proven"
}

step_smoke() {
  local failures=0 f examples=()
  for f in "$ROOT"/examples/gitops/secure-agents/*.yaml; do
    f=${f##*/}; examples+=("${f%.yaml}")
  done
  # The live admission cases patch and delete (server dry run) a harmless DENY probe that must exist; create it once.
  "${K[@]}" -n uk8s-platform-tools get authorizationpolicies.security.istio.io uk8s-adm-deny-probe >/dev/null 2>&1 \
    || "${K[@]}" create -f "$ROOT/tests/fixtures/admission-live/deny-probe.yaml" >/dev/null \
    || { echo "rebuild: FAIL cannot create the live DENY probe uk8s-adm-deny-probe" >&2; failures=$((failures + 1)); }
  python3 -I "$ROOT/scripts/admission/check.py" --context "$CTX" --mode deny \
    || { echo "rebuild: FAIL admission fixtures" >&2; failures=$((failures + 1)); }
  CLUSTER_SETTINGS="$SETTINGS" bash "$HERE/smoke.sh" \
    || { echo "rebuild: FAIL base smoke (cluster/smoke.sh)" >&2; failures=$((failures + 1)); }
  REPLICA_CONTEXT="$CTX" bash "$ROOT/scripts/replica/smoke.sh" \
    || { echo "rebuild: FAIL replica smoke (scripts/replica/smoke.sh)" >&2; failures=$((failures + 1)); }
  if [[ -f "$ROOT/scripts/kro/prove.sh" ]]; then
    KRO_LAB_KEY="$issuer_key" KRO_SETTINGS="$kro_config" bash "$ROOT/scripts/kro/prove.sh" "${examples[@]}" \
      || { echo "rebuild: FAIL KRO proof (scripts/kro/prove.sh)" >&2; failures=$((failures + 1)); }
  else
    echo "rebuild: FAIL scripts/kro/prove.sh is missing" >&2
    failures=$((failures + 1))
  fi
  (( failures == 0 )) || die "$failures smoke suite(s) failed"
}

# Optional, off by default, LAB ONLY: the F3 stopgap (scripts/f3-stopgap/apply.sh). Refuses unless the live Substrate
# egress ConfigMap is exactly the recorded Substrate state; hot-reloads atenet-egress (restarts it only when no
# reload is logged). The function proof and the connectivity matrix are its live proof (evidence/f3-stopgap.md).
# Undo: scripts/f3-stopgap/rollback.sh kind-$CLUSTER.
# Optional, off by default, LAB ONLY: close plain-HTTP hops (scripts/http-hops/apply.sh, evidence/http-hops.md).
# HTTP_HOPS is a comma list of jwks (JWKS over verified HTTPS) and a2a (kagent controller sidecar, gateway mTLS, plaintext
# A2A refused; restarts kagent-controller once); --only http-hops alone means both. Undo: scripts/http-hops/rollback.sh.
step_http_hops() {
  local hop
  for hop in $(tr ',' ' ' <<<"${HTTP_HOPS:-jwks,a2a}"); do
    bash "$ROOT/scripts/http-hops/apply.sh" "$CTX" "$hop" || die "http-hops $hop failed; undo with scripts/http-hops/rollback.sh $CTX $hop"
  done
  say "http-hops applied (lab only): ${HTTP_HOPS:-jwks,a2a}"
}

# Optional, off by default, LAB ONLY: lab-hardening2 (scripts/lab-hardening2, evidence/lab-hardening2.md).
# LAB_HARDENING2 is a comma list of pg (kagent-postgresql: the in-pod socket rule trust -> peer for postgres only; TCP keeps
# client certificates; no restart) and tools (kagent-tools: read-only ClusterRole without Secrets, the chart's cluster-admin
# role emptied; no restart); --only lab-hardening2 alone means both. Before-state per cluster under HARDEN2_BEFORE.
# Undo: scripts/lab-hardening2/pg-auth-rollback.sh and kagent-tools-rollback.sh, each with kind-$CLUSTER.
step_lab_hardening2() {
  local item
  export HARDEN2_BEFORE=${HARDEN2_BEFORE:-${XDG_STATE_HOME:-$HOME/.local/state}/agent-platform-standards/lab-hardening2/$CLUSTER}
  for item in $(tr ',' ' ' <<<"${LAB_HARDENING2:-pg,tools}"); do
    case "$item" in
      pg) bash "$ROOT/scripts/lab-hardening2/pg-auth-apply.sh" "$CTX" || die "lab-hardening2 pg failed; undo with scripts/lab-hardening2/pg-auth-rollback.sh $CTX" ;;
      tools) bash "$ROOT/scripts/lab-hardening2/kagent-tools-apply.sh" "$CTX" || die "lab-hardening2 tools failed; undo with scripts/lab-hardening2/kagent-tools-rollback.sh $CTX" ;;
      *) die "LAB_HARDENING2: unknown item '$item' (pg, tools)" ;;
    esac
  done
  say "lab-hardening2 applied (lab only): ${LAB_HARDENING2:-pg,tools}"
}

step_f3_stopgap() {
  bash "$ROOT/scripts/f3-stopgap/apply.sh" "$CTX" || die "f3-stopgap apply failed; undo with scripts/f3-stopgap/rollback.sh $CTX"
  "${K[@]}" -n ate-system get configmap atenet-egress-agentgateway-config -o json \
    | python3 "$ROOT/scripts/f3-stopgap/state.py" "$ROOT/evidence/f3-stopgap-before-configmap.yaml" after \
    || die "f3-stopgap: live ConfigMap is not the rendered state; undo with scripts/f3-stopgap/rollback.sh $CTX"
  say "f3-stopgap applied (lab only)"
}

# Run the existing proof hook with this cluster's inputs and a private report directory.
step_attack() {
  local status=0
  [[ -f "$ROOT/tests/attack/run.sh" ]] || die "tests/attack/run.sh is missing"
  (umask 077; mkdir -p "$STATE_DIR/attack")
  KRO_SETTINGS="$kro_config" ATTACK_ISSUER_KEY="$issuer_key" CLUSTER_CONTEXT="$CTX" \
    ATTACK_OUTPUT_DIR="$STATE_DIR/attack" bash "$ROOT/tests/attack/run.sh" || status=$?
  case "$status" in
    0) ;;
    3) say "break-in suite inconclusive; see $STATE_DIR/attack"; exit 3 ;;
    *) die "break-in suite failed (exit $status); see $STATE_DIR/attack" ;;
  esac
}

# ---------------------------------------------------------------- the chart path (STACK-10)
CATALOG_STATE=${XDG_STATE_HOME:-$HOME/.local/state}/agent-platform-standards/stack/$CLUSTER
catalog_agents() { jq -r .metadata.name "$ROOT"/catalog/examples/*.json; }
catalog_up() { STACK_SETTINGS="$SETTINGS" bash "$ROOT/scripts/stack/catalog-up.sh" --cluster "$CLUSTER" "$@"; }

chart_preflight() {
  local tool available need=5
  for tool in kind kubectl helm docker jq python3 openssl curl free sha256sum realpath; do
    command -v "$tool" >/dev/null || die "missing tool: $tool"
  done
  [[ -f "$SETTINGS" ]] || die "settings file not found: $SETTINGS (copy cluster/settings.example.env and fill it)"
  if plans stack; then
    [[ -n "$model_key" ]] || die "MODEL_API_KEY is not set (the model key is read only from this environment variable)"
    # A new cluster: scripts/stack/up.sh applies its own creation floor and one-cluster guard as well.
    kind_clusters | grep -qxF -- "$CLUSTER" || need=$PROOF_MIN_GIB
  else
    kind_clusters | grep -qxF -- "$CLUSTER" || die "kind cluster $CLUSTER does not exist; run the stack step first"
    verify_target || die "context $CTX does not point at kind cluster $CLUSTER; nothing was changed"
  fi
  available=$(free -g | awk '/^Mem:/ {print $7}')
  [[ "$available" =~ ^[0-9]+$ ]] && (( available >= need )) || die "only ${available:-unknown} GiB free, need $need GiB. Nothing was changed"
  STATE_DIR=$(realpath -m -- "$STATE_DIR")
  python3 -I "$HELP" private-state "$STATE_DIR" "$ROOT" || die "cluster state must be outside the repository"
  say "preflight ok (chart path): cluster $CLUSTER (context $CTX), ${available} GiB free"
}

chart_stack() {
  # The key goes to up.sh in its environment only (never argv); up.sh pipes it into one Secret.
  MODEL_API_KEY="$model_key" STACK_SETTINGS="$SETTINGS" STACK_MODEL_NAMESPACES="$(catalog_agents | paste -sd, -)" \
    STACK_KAGENT_FENCE="${KAGENT_FENCE:-1}" STACK_CONTROLLER_MTLS="${CONTROLLER_MTLS:-1}" \
    bash "$ROOT/scripts/stack/up.sh" --cluster "$CLUSTER" || die "scripts/stack/up.sh failed"
}

chart_catalog() {
  local s
  for s in settings listener kro admission skills catalog gitlab; do catalog_up --only "$s" || die "catalog-up.sh step $s failed"; done
  # STACK-17: once the GitLab server is deployed, the release is re-applied so helm test (smoke) readiness-tests it too.
  if [[ -n "${STACK_GITLAB_SETTINGS:-}" ]] && "${K[@]}" -n uk8s-tools-gitlab get deployment uk8s-gitlab-reader-mcp >/dev/null 2>&1 \
    && ! "${H[@]}" get values substrate -n ate-system -o json | jq -e '.catalogTools // [] | any(.name == "gitlab-readonly")' >/dev/null; then
    STACK_SETTINGS="$SETTINGS" STACK_MODEL_NAMESPACES="$(catalog_agents | paste -sd, -)" STACK_KAGENT_FENCE="${KAGENT_FENCE:-1}" \
      STACK_CONTROLLER_MTLS="${CONTROLLER_MTLS:-1}" bash "$ROOT/scripts/stack/up.sh" --cluster "$CLUSTER" --only release \
      || die "re-applying the release with the GitLab entry failed"
  fi
}

chart_agents() {
  CATALOG_REQUEST=all catalog_up --only agent || die "the catalog agents did not all pass their self-tests"
  # STACK-13: the catalog Kubernetes tool's read-only RoleBindings in the granted agent namespaces only.
  catalog_up --only bindings || die "catalog-up.sh bindings failed"
}

chart_frontdoor() {
  local agent task failures=0
  catalog_up --only frontdoor || die "catalog-up.sh frontdoor failed"
  for agent in $(catalog_agents); do
    task=$(jq -r --arg a "$agent" '.[$a] // "State your purpose in one sentence."' "$ROOT/scripts/stack/agent-tasks.json")
    bash "$ROOT/scripts/stack/frontdoor-probe.sh" --cluster "$CLUSTER" --agent "$agent" --task "$task" --apply \
      || { echo "rebuild: FAIL front door for $agent" >&2; failures=$((failures + 1)); }
  done
  bash "$ROOT/scripts/stack/frontdoor-probe.sh" --cluster "$CLUSTER" --agent uk8s-overseer-health --kill-switch --apply \
    || { echo "rebuild: FAIL kill switch" >&2; failures=$((failures + 1)); }
  (( failures == 0 )) || die "$failures front-door probe(s) failed"
}

# release_value KEY: one hardening switch of the installed release (true or false).
release_value() { "${H[@]}" get values substrate -n ate-system --all -o json | jq -r --arg k "$1" '.hardening[$k] // false'; }

# STACK-15, on by default: the release carries the kagent fence (hardening.kagentFence); this step proves it live with a
# probe pod that has no token and no mesh identity (drops, a matched positive control, the UI through port-forward, the
# UI's own call to the controller, kagent pods Ready with no new restarts). Nothing in kagent is changed here.
chart_kagent_fence() {
  [[ "$(release_value kagentFence)" == true ]] || die "the release has hardening.kagentFence off; run the stack step with KAGENT_FENCE=1"
  (umask 077; mkdir -p "$STATE_DIR")
  python3 -I "$ROOT/scripts/kagent-fence/prove.py" --phase after --profile chart --context "$CTX" \
    --out "$STATE_DIR/kagent-fence-probe.json" || die "kagent fence proof failed (report $STATE_DIR/kagent-fence-probe.json)"
  say "kagent fence proven (STACK-15)"
}

# STACK-16, on by default, after the front door (its tasks are the mutual-TLS traffic it counts): the controller's
# sidecar, the gateway-only AuthorizationPolicy, every agent route on the controller Service, plaintext /agents/*
# refused with 403 and /health answered, mutual TLS from the app listener counted. Reads only.
chart_controller_mtls() {
  [[ "$(release_value controllerMtls)" == true ]] || die "the release has hardening.controllerMtls off; run the stack step with CONTROLLER_MTLS=1"
  (umask 077; mkdir -p "$STATE_DIR")
  python3 -I "$ROOT/scripts/stack/controller_mtls_check.py" --context "$CTX" --out "$STATE_DIR/controller-mtls.json" \
    || die "controller mutual TLS check failed (report $STATE_DIR/controller-mtls.json)"
  say "controller mutual TLS proven (STACK-16)"
}

# Optional, OFF by default, LAB ONLY (F3_STOPGAP=1 or --only f3-stopgap): the F3 path rule in Substrate's egress gateway
# config. The chart renders that ConfigMap with its own values, so its before state is recorded here once (outside the
# repository) and the stopgap is applied against it. A helm upgrade of the release puts the original back. Undo:
# F3_BEFORE=$STATE_DIR/f3-before-configmap.json scripts/f3-stopgap/rollback.sh $CTX.
chart_f3_stopgap() {
  local before="$STATE_DIR/f3-before-configmap.json"
  (umask 077; mkdir -p "$STATE_DIR")
  if [[ ! -s "$before" ]]; then
    "${K[@]}" -n ate-system get configmap atenet-egress-agentgateway-config -o json \
      | jq '{apiVersion, kind, metadata: (.metadata | {name, namespace} + (if .labels then {labels} else {} end)
              + (if .annotations then {annotations: (.annotations | del(."kubectl.kubernetes.io/last-applied-configuration"))} else {} end)),
             data}' >"$before" || die "cannot record the Substrate egress ConfigMap"
  fi
  F3_BEFORE="$before" bash "$ROOT/scripts/f3-stopgap/apply.sh" "$CTX" \
    || die "f3-stopgap apply failed; undo with F3_BEFORE=$before scripts/f3-stopgap/rollback.sh $CTX"
  "${K[@]}" -n ate-system get configmap atenet-egress-agentgateway-config -o json \
    | python3 "$ROOT/scripts/f3-stopgap/state.py" "$before" after || die "f3-stopgap: live ConfigMap is not the rendered state"
  say "f3-stopgap applied (lab only; undo: F3_BEFORE=$before scripts/f3-stopgap/rollback.sh $CTX)"
}

# The observability bundle expects the mesh-labelled namespace the legacy replica step created; the chart path creates
# only that namespace (no replica Grafana Deployment: OBS_GRAFANA=0).
chart_observability() {
  local rev
  rev=$(pin istio | cut -d. -f1,2 | tr . -)
  printf '{"apiVersion":"v1","kind":"Namespace","metadata":{"name":"uk8s-observability","labels":{"app.kubernetes.io/name":"uk8s-observability","istio.io/rev":"%s","uk8s.io/mesh":"enabled","pod-security.kubernetes.io/warn":"restricted","pod-security.kubernetes.io/audit":"restricted"}}}\n' "$rev" \
    | "${K[@]}" apply --server-side --field-manager cluster-rebuild -f - >/dev/null || die "cannot create namespace uk8s-observability"
  OBS_GRAFANA=0 OBS_CONTEXT="$CTX" bash "$ROOT/scripts/observability/up.sh" || die "scripts/observability/up.sh failed"
}

chart_smoke() {
  local failures=0 agent state
  STACK_SETTINGS="$SETTINGS" bash "$ROOT/scripts/stack/up.sh" --cluster "$CLUSTER" --only test \
    || { echo "rebuild: FAIL helm test" >&2; failures=$((failures + 1)); }
  for agent in $(catalog_agents); do
    state=$("${K[@]}" get "secureagent/$agent" -o jsonpath='{.status.state}/{.status.selfTest}' 2>/dev/null || echo missing)
    if [[ "$state" == ACTIVE/Passed ]]; then say "PASS $agent $state"; else echo "rebuild: FAIL $agent $state" >&2; failures=$((failures + 1)); fi
  done
  # The live admission cases need a few objects the legacy platform and replica created (tests/fixtures/admission-live).
  local rev f
  rev=$(pin istio | cut -d. -f1,2 | tr . -)
  if ! "${K[@]}" -n uk8s-platform-tools get authorizationpolicies.security.istio.io uk8s-allow-gateway >/dev/null 2>&1; then
    sed "s|<ISTIO_REVISION>|$rev|g" "$ROOT/tests/fixtures/admission-live/chart-fixtures.yaml" | "${K[@]}" create -f - >/dev/null \
      || { echo "rebuild: FAIL cannot create the chart admission fixtures" >&2; failures=$((failures + 1)); }
  fi
  "${K[@]}" -n uk8s-platform-tools get authorizationpolicies.security.istio.io uk8s-adm-deny-probe >/dev/null 2>&1 \
    || "${K[@]}" create -f "$ROOT/tests/fixtures/admission-live/deny-probe.yaml" >/dev/null \
    || { echo "rebuild: FAIL cannot create the live DENY probe uk8s-adm-deny-probe" >&2; failures=$((failures + 1)); }
  python3 -I "$ROOT/scripts/admission/check.py" --context "$CTX" --mode deny --gateway-identity \
    "$(python3 -I "$HELP" setting "$CATALOG_STATE/catalog.env" GATEWAY_NAMESPACE)/$(python3 -I "$HELP" setting "$CATALOG_STATE/catalog.env" GATEWAY_SERVICE_ACCOUNT)" \
    || { echo "rebuild: FAIL admission fixtures" >&2; failures=$((failures + 1)); }
  (( failures == 0 )) || die "$failures smoke check(s) failed"
}

# The break-in suite and the connectivity matrix run against the catalog graph with the catalog settings, which select
# their chart profile (tests/suite_profile.py, STACK-12): caller tokens are TokenRequests (the API server is the
# application issuer; no key exists), and a case that needs a signature nobody holds (an agent's actor token, a valid
# signature over another issuer) is reported SKIPPED by the suite with that reason, never faked here.
chart_attack() {
  local status=0
  (umask 077; mkdir -p "$STATE_DIR/attack")
  KRO_SETTINGS="$CATALOG_STATE/catalog.env" ATTACK_ISSUER_KEY="${KRO_LAB_KEY:-$STATE_DIR/issuer.pem}" CLUSTER_CONTEXT="$CTX" \
    ATTACK_OUTPUT_DIR="$STATE_DIR/attack" bash "$ROOT/tests/attack/run.sh" || status=$?
  say "break-in suite exit $status (reports in $STATE_DIR/attack)"
  case "$status" in 0|3) ;; *) echo "rebuild: FAIL break-in suite (exit $status); see $STATE_DIR/attack" >&2; suite_failures=$((suite_failures + 1)) ;; esac
}

chart_connectivity() {
  local status=0
  (umask 077; mkdir -p "$STATE_DIR/connectivity")
  CONNECTIVITY_CONTEXT="$CTX" KRO_SETTINGS="$CATALOG_STATE/catalog.env" KRO_LAB_KEY="${KRO_LAB_KEY:-$STATE_DIR/issuer.pem}" \
    python3 -I "$ROOT/tests/connectivity/run.py" --out-dir "$STATE_DIR/connectivity" || status=$?
  say "connectivity matrix exit $status (reports in $STATE_DIR/connectivity)"
  case "$status" in 0|3) ;; *) echo "rebuild: FAIL connectivity matrix (exit $status); see $STATE_DIR/connectivity" >&2; suite_failures=$((suite_failures + 1)) ;; esac
}

prefix=step_ suite_failures=0
[[ "$REBUILD_PATH" == chart ]] && prefix=chart_
say "step preflight"
say "install path: $REBUILD_PATH"
"${prefix}preflight"
for s in "${planned[@]}"; do
  say "step $s"
  "${prefix}${s//-/_}"
done
# Chart path: the break-in suite and the connectivity matrix both run; a failed or refused one fails the build at the end.
(( suite_failures == 0 )) || die "$suite_failures proof suite(s) failed or refused"
say "done: preflight ${planned[*]:-} on $CTX"
