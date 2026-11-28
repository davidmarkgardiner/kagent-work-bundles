#!/usr/bin/env bash
# Build the lab GitLab MCP server image from the pinned npm lockfile and load it into the lab kind node
# (docs/REAL-TOOLS.md). Prints the line to put in the private settings file: GITLAB_MCP_IMAGE=<name>@sha256:<digest>.
#   bash scripts/real-tools/gitlab-image/build.sh [kind-cluster-name]   (default: the cluster behind KRO_CONTEXT)
# Checks before building: package-lock.json pins @zereight/mcp-gitlab 3.0.0 with the sha512 the npm registry published.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
want=sha512-JD5G/k1Zn0sfyEDNNw+8G3fONfKMvDfDEQy1hs593jcZWoOFOkQ8zOCxxsO0AwaAd9WrO75xuQziV5pC6y32JA==
got=$(jq -r '.packages["node_modules/@zereight/mcp-gitlab"] | "\(.version) \(.integrity)"' package-lock.json)
[ "$got" = "3.0.0 $want" ] || { echo "gitlab-image: lockfile does not pin @zereight/mcp-gitlab 3.0.0 with the reviewed checksum" >&2; exit 1; }
SETTINGS=${KRO_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/kro-settings.env}
context=$(sed -n 's/^KRO_CONTEXT=//p' "$SETTINGS" | tail -n 1)
[[ "$context" == kind-* ]] || { echo "gitlab-image: refusing context '$context': lab only" >&2; exit 2; }
cluster=${1:-$(kubectl --context "$context" config view --minify -o jsonpath='{.clusters[0].name}' | sed 's/^kind-//')}
kind get clusters | grep -qx "$cluster" || { echo "gitlab-image: kind cluster '$cluster' not found (never creates one)" >&2; exit 2; }
image=docker.io/uk8s-local/gitlab-mcp:3.0.0
docker build --pull=false -t "$image" . >&2
kind load docker-image --name "$cluster" "$image" >&2
# kind load imports under a generated name; record the image index digest Docker built under the image's own name so
# the kubelet finds name@sha256:<digest> in the node's store (imagePullPolicy IfNotPresent never reaches a registry).
digest=$(docker image inspect "$image" --format '{{.Id}}')
[[ "$digest" == sha256:* ]] || { echo "gitlab-image: no image digest" >&2; exit 1; }
pinned=${image%:*}@$digest
for node in $(kind get nodes --name "$cluster"); do
  docker exec "$node" ctr -n k8s.io images tag --force "$image" "$pinned" >/dev/null
  docker exec "$node" crictl inspecti "$pinned" >/dev/null
done
echo "GITLAB_MCP_IMAGE=$pinned"
