#!/usr/bin/env bash
# Lab: install the real tool servers behind the platform gateway (docs/REAL-TOOLS.md). Run after scripts/kro/lab.sh
# and the agent team (cluster/rebuild.sh step 'tools'). Everything it creates is labelled
# app.kubernetes.io/part-of=uk8s-real-tools; it changes nothing that existed before, except one additive NetworkPolicy
# in the platform gateway namespace (uk8s-gateway-real-tools) so the gateway may reach the tool namespaces.
#   1. The read-only Kubernetes MCP server (kagent-tools 0.3.0, k8s tools, --read-only) in uk8s-tools-k8s with its own
#      ServiceAccount, a ClusterRole of get/list/watch rules bound per uk8s-* namespace by RoleBindings (no secrets, no
#      exec, no write verbs), mesh sidecar, STRICT mTLS, allow-only-the-gateway, default-deny NetworkPolicies.
#   2. Per-agent gateway route, JWT authentication and MCP tool authorization for every grant row of
#      examples/grant-matrix.json that names a real server.
#   3. GitLab (uk8s-gitlab-reader-mcp): skipped until GITLAB_URL, GITLAB_TOKEN_SECRET_NAME, GITLAB_EGRESS_CIDR and
#      GITLAB_MCP_IMAGE are set in $REAL_TOOLS_SETTINGS and the token Secret exists (created by David, or here over stdin
#      from GITLAB_TOKEN in that mode-600 file or from the GITLAB_TOKEN line of the mode-600 file GITLAB_TOKEN_FROM
#      names). Then: the gateway bearer Secrets (generated once, never printed), the server, and per granted agent
#      namespace the backend credential policy. The grant itself is the SecureAgent's spec.tools (RT-01).
# Exit codes: 0 installed, 1 a command failed or too little memory, 2 missing settings.
set -euo pipefail
# Pod readiness waits include image pulls: a cold cache on a slow disk needs minutes (docs/CLUSTER.md, cold proof).
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

SETTINGS=${KRO_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/kro-settings.env}
REAL=${REAL_TOOLS_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/real-tools.env}
[ -f "$SETTINGS" ] || { echo "real-tools install: settings file not found: $SETTINGS" >&2; exit 2; }
setting() { sed -n "s/^$1=//p" "$SETTINGS" | tail -n 1; }
context=$(setting KRO_CONTEXT)
[[ "$context" == kind-* ]] || { echo "real-tools install: refusing context '$context': lab only" >&2; exit 2; }
available=$(free -g | awk '/^Mem:/ {print $7}')
(( available >= 5 )) || { echo "real-tools install: only $available GiB of memory available, need 5 GiB" >&2; exit 1; }
k() { kubectl --context "$context" "$@"; }
render() { python3 -I scripts/real-tools/render.py "$@"; }
apply() { k apply --server-side --field-manager uk8s-real-tools -f -; }

# RoleBindings in every uk8s-* namespace except the lab CA (uk8s-pki) and the tool namespaces themselves. A namespace
# created later is not readable until this runs again.
# Active namespaces only: a terminating one (the break-in suite's uk8s-attack-probe right after a run) refuses new
# RoleBindings and failed a rebuild re-run (proof 2026-11-28).
namespaces=$(k get namespaces -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.status.phase}{"\n"}{end}' \
  | awk '$2 == "Active" {print $1}' | grep -E '^uk8s-' | grep -vxE 'uk8s-pki|uk8s-tools-k8s|uk8s-tools-gitlab' | paste -sd, -)
[ -n "$namespaces" ] || { echo "real-tools install: no uk8s-* namespaces found" >&2; exit 1; }
# The API server endpoints (the NetworkPolicy egress rule for the tool's Kubernetes reads).
api=$(k get endpointslices -n default -l kubernetes.io/service-name=kubernetes \
  -o jsonpath='{range .items[*].endpoints[*]}{.addresses[0]}{"\n"}{end}' | sed 's|$|/32|' | paste -sd, -)
[ -n "$api" ] || { echo "real-tools install: cannot read the API server endpoints" >&2; exit 1; }

echo "real-tools install: $(date -u +%FT%TZ) context=$context available_gib=$available"
render k8s "$SETTINGS" "$namespaces" "$api" | apply
k -n uk8s-tools-k8s rollout status deployment/uk8s-k8s-reader-mcp --timeout="$ROLLOUT_TIMEOUT"
servers=uk8s-k8s-reader-mcp

if render gitlab-ready "$REAL"; then
  secret=$(sed -n 's/^GITLAB_TOKEN_SECRET_NAME=//p' "$REAL" | tail -n 1)
  if [ -z "$secret" ]; then  # one release of backward compatibility for the old key (a Secret NAME, not a secret)
    secret=$(sed -n 's/^GITLAB_TOKEN_SECRET=//p' "$REAL" | tail -n 1)
    [ -z "$secret" ] || echo "real-tools install: deprecated key GITLAB_TOKEN_SECRET; rename it to GITLAB_TOKEN_SECRET_NAME" >&2
  fi
  if ! k -n uk8s-tools-gitlab get secret "$secret" >/dev/null 2>&1; then
    # The namespace first, so David can create the Secret in it (docs/REAL-TOOLS.md); nothing else until it exists.
    render gitlab "$SETTINGS" "$REAL" | jq '.items |= map(select(.kind == "Namespace"))' | apply
    # Optional: the token from a private file. Only from a mode-600 file, over stdin, never printed, never in argv:
    # GITLAB_TOKEN in the settings file itself, or the GITLAB_TOKEN line (an optional "export " and quotes allowed) of
    # the env file GITLAB_TOKEN_FROM names (for example the factory's secrets file).
    source_file=$REAL
    from=$(sed -n 's/^GITLAB_TOKEN_FROM=//p' "$REAL" | tail -n 1)
    [ -n "$from" ] && source_file=${from/#\~/$HOME}
    if [ -f "$source_file" ] && grep -qE '^(export[[:space:]]+)?GITLAB_TOKEN=.' "$source_file" && [ "$(stat -c %a "$source_file")" = 600 ]; then
      entry=token   # the Secret key the Deployment reads
      sed -n -E 's/^(export[[:space:]]+)?GITLAB_TOKEN=//p' "$source_file" | tail -n 1 | sed -E "s/^['\"]//; s/['\"]$//" | tr -d '\n' \
        | k -n uk8s-tools-gitlab create secret generic "$secret" --from-file="$entry=/dev/stdin" >/dev/null
      echo "real-tools install: created Secret uk8s-tools-gitlab/$secret from a private mode-600 file (value not shown)"
    fi
  fi
  if ! k -n uk8s-tools-gitlab get secret "$secret" >/dev/null 2>&1; then
    echo "real-tools install: GitLab configured but Secret uk8s-tools-gitlab/$secret is missing: create it (docs/REAL-TOOLS.md), then run again"
  else
    # The bearer only the gateway holds (the server refuses any request without it): 32 random bytes, generated once
    # into the server's Secret, copied over stdin into each granted agent namespace for the gateway's backend credential.
    bearer=uk8s-gitlab-reader-mcp-bearer; backend_auth=uk8s-gitlab-reader-mcp-backend-auth
    if ! k -n uk8s-tools-gitlab get secret "$bearer" >/dev/null 2>&1; then
      head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' \
        | k -n uk8s-tools-gitlab create secret generic "$bearer" --from-file=bearer=/dev/stdin >/dev/null
      echo "real-tools install: generated Secret uk8s-tools-gitlab/$bearer (value not shown)"
    fi
    for gns in $(jq -r '.grants[] | select(.server == "uk8s-gitlab-reader-mcp") | .namespace' examples/grant-matrix.json); do
      k get namespace "$gns" >/dev/null 2>&1 || { echo "real-tools install: GitLab grant namespace $gns not found, skipped"; continue; }
      k -n uk8s-tools-gitlab get secret "$bearer" -o jsonpath='{.data.bearer}' | base64 -d \
        | k -n "$gns" create secret generic "$backend_auth" --from-file=Authorization=/dev/stdin --dry-run=client -o json \
        | jq '.metadata.labels = {"app.kubernetes.io/name": "uk8s-gitlab-reader-mcp-backend-auth", "app.kubernetes.io/part-of": "uk8s-real-tools"}' \
        | apply >/dev/null
    done
    render gitlab "$SETTINGS" "$REAL" | apply
    k -n uk8s-tools-gitlab rollout status deployment/uk8s-gitlab-reader-mcp --timeout="$ROLLOUT_TIMEOUT"
    render gitlab-backend-auth examples/grant-matrix.json | apply
    servers=$servers,uk8s-gitlab-reader-mcp
  fi
else
  echo "real-tools install: GitLab disabled (no complete settings in $REAL; see docs/REAL-TOOLS.md)"
fi

# Since RT-01 every grant row of a SecureAgent is generated by its RGD, so this list can be empty; kubectl apply refuses an
# empty list ("no objects passed to apply"), which failed the rebuild tools step (VM 202 proof, 2026-11-28).
grants=$(render grants "$SETTINGS" examples/grant-matrix.json "$servers")
if [ "$(jq '.items | length' <<<"$grants")" -gt 0 ]; then
  apply <<<"$grants"
else
  echo "real-tools install: no route grants to apply (every grant row belongs to a SecureAgent; its RGD generates them, RT-01)"
fi
for route in $(k get httproute -A -l app.kubernetes.io/part-of=uk8s-real-tools -o jsonpath='{range .items[*]}{.metadata.namespace}/{.metadata.name}{" "}{end}'); do
  state=unknown
  for _ in $(seq 30); do
    state=$(k -n "${route%/*}" get httproute "${route#*/}" -o jsonpath='{.status.parents[0].conditions[?(@.type=="Accepted")].status} {.status.parents[0].conditions[?(@.type=="ResolvedRefs")].status}')
    [ "$state" = "True True" ] && break
    sleep 2
  done
  echo "real-tools install: route $route Accepted/ResolvedRefs: $state"
done
echo "real-tools install: done (servers: $servers)"
