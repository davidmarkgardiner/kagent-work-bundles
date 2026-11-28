#!/usr/bin/env bash
# Lab only: add the platform pieces a SecureAgent expects (a shared Gateway, a JWKS endpoint for a local test issuer
# and stub MCP tool servers) through one kro LabPlatform instance, uk8s-platform-lab. Run after install.sh.
# The issuer's private key is generated once into $KRO_LAB_KEY (default ~/.local/state/agent-platform-standards/
# kro-lab/issuer.pem, mode 600, outside the repository); only the public JWKS goes to the cluster.
# Exit codes: 0 ready, 1 a command failed, 2 missing settings.
set -euo pipefail
# Pod readiness waits include image pulls: a cold cache on a slow disk needs minutes (docs/CLUSTER.md, cold proof).
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

SETTINGS=${KRO_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/kro-settings.env}
[ -f "$SETTINGS" ] || { echo "lab.sh: settings file not found: $SETTINGS" >&2; exit 2; }
setting() { sed -n "s/^$1=//p" "$SETTINGS" | tail -n 1; }
context=$(setting KRO_CONTEXT)
revision=$(setting ASM_REVISION)
[ -n "$context" ] || { echo "lab.sh: KRO_CONTEXT is required" >&2; exit 2; }
[[ "$context" == kind-* ]] || { echo "lab.sh: refusing context $context: the lab platform is for a local kind cluster" >&2; exit 2; }
k() { kubectl --context "$context" "$@"; }

KEY=${KRO_LAB_KEY:-${XDG_STATE_HOME:-$HOME/.local/state}/agent-platform-standards/kro-lab/issuer.pem}
if [ ! -f "$KEY" ]; then
  (umask 077 && mkdir -p "$(dirname -- "$KEY")" && openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$KEY" 2>/dev/null)
fi
jwks=$(python3 -I scripts/kro/lab/jwt.py jwks "$KEY")
# Every stub server lists the union of the example grants plus tools no example is granted.
tools=$(python3 -I - <<'PY'
import glob, re
names = set()
for path in glob.glob("examples/gitops/secure-agents/*.yaml"):
    names.update(re.findall(r"^\s+- ((?:k8s|lookout)_[a-z_]+)$", open(path, encoding="utf-8").read(), re.M))
print(",".join(sorted(names) + ["k8s_delete_resource", "lookout_merge_mr"]))
PY
)
python_image=docker.io/library/python:3.14.10-alpine3.23@sha256:f6a7dec95e6205059dccfcb07faca3ca38729ea35df01231caf1d127bacedec8

# Keep the optional lab step http-hops (JWKS over HTTPS) if it is applied live (scripts/http-hops/render.py keep).
live_rgd=$(k get rgd uk8s-lab-platform -o json 2>/dev/null || echo '{}')
python3 -B -I scripts/http-hops/render.py keep "$live_rgd" < scripts/kro/lab/uk8s-lab-platform.yaml \
  | k apply --server-side --field-manager uk8s-kro -f -
k wait --for=condition=Ready resourcegraphdefinition/uk8s-lab-platform --timeout=120s
python3 -I - "$jwks" "$tools" "$python_image" "${revision:-1-31}" <<'PY' | k apply --server-side --field-manager uk8s-kro -f -
import json, sys
jwks, tools, image, revision = sys.argv[1:]
print(json.dumps({"apiVersion": "kro.run/v1alpha1", "kind": "LabPlatform", "metadata": {"name": "uk8s-platform-lab", "labels": {"app.kubernetes.io/part-of": "uk8s-kro"}},
                  "spec": {"jwks": jwks, "tools": tools, "pythonImage": image, "istioRevision": revision,
                           "servers": ["uk8s-kubernetes-readonly-mcp", "uk8s-gitlab-review-mcp"]}}))
PY
# The HTTPS listener's serving certificate, signed by the lab CA (scripts/replica/tls.sh, key only in Secrets).
host="uk8s-$(setting ENV).$(setting GATEWAY_DNS_SUFFIX)"
k wait --for=create namespace/uk8s-platform-gateway --timeout=120s
REPLICA_CONTEXT=$context bash scripts/replica/tls.sh serve uk8s-platform-gateway uk8s-platform-gateway-tls \
  "$host" uk8s-platform-gateway.uk8s-platform-gateway.svc.cluster.local
k wait --for=condition=Ready labplatform/uk8s-platform-lab --timeout=300s
k -n uk8s-platform-gateway wait --for=condition=Programmed gateway/uk8s-platform-gateway --timeout=180s
# Pods created before their namespace joined the mesh have no data plane: roll them once (mesh-check.sh fails on them).
for ns in uk8s-platform-gateway uk8s-platform-tools; do
  for d in $(k -n "$ns" get deployment -o jsonpath='{.items[*].metadata.name}'); do
    [ "$d" = uk8s-platform-gateway ] && continue   # agentgateway joins the mesh natively, without a sidecar
    if ! k -n "$ns" get pods -l "app.kubernetes.io/name=$d" -o jsonpath='{.items[*].spec.initContainers[*].name} {.items[*].spec.containers[*].name}' | grep -qw istio-proxy; then
      echo "lab.sh: restarting $ns/$d so it gets a sidecar"
      k -n "$ns" rollout restart "deployment/$d"
    fi
  done
  for d in $(k -n "$ns" get deployment -o jsonpath='{.items[*].metadata.name}'); do k -n "$ns" rollout status "deployment/$d" --timeout="$ROLLOUT_TIMEOUT"; done
done
echo "lab.sh: LabPlatform uk8s-platform-lab ready on $context"
