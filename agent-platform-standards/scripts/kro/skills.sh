#!/usr/bin/env bash
# Lab only: add the in-cluster skill source (scripts/kro/lab/uk8s-skills-source.yaml): one OCI image built from
# examples/gitops/skills (scripts/kro/lab/skills_oci.py, reproducible digest) served read-only, so SecureAgents with
# skills (Lookout, Sentinel) can materialise them. Run after lab.sh. The admission policies carry the source's two recorded exceptions. Additive and idempotent: it creates only namespace uk8s-platform-skills and what is
# in it; it never deletes anything.
# For a standalone run, set SKILLS_OCI_REF to the printed value and apply the RGD with install.sh.
# cluster/rebuild.sh computes the same ref before install and saves it after this deployment succeeds.
# Usage: bash scripts/kro/skills.sh [--print]   --print only prints SKILLS_OCI_REF, contacting no cluster.
# Exit codes: 0 ready, 1 a command failed, 2 missing settings.
set -euo pipefail
# Pod readiness waits include image pulls: a cold cache on a slow disk needs minutes (docs/CLUSTER.md, cold proof).
ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

SETTINGS=${KRO_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-platform-standards/kro-settings.env}
[ -f "$SETTINGS" ] || { echo "skills.sh: settings file not found: $SETTINGS" >&2; exit 2; }
setting() { sed -n "s/^$1=//p" "$SETTINGS" | tail -n 1; }
context=$(setting KRO_CONTEXT); revision=$(setting ASM_REVISION)
[ -n "$context" ] && [ -n "$revision" ] || { echo "skills.sh: KRO_CONTEXT and ASM_REVISION are required" >&2; exit 2; }
[[ "$context" == kind-* ]] || { echo "skills.sh: refusing context $context: the lab skill source is for a local kind cluster" >&2; exit 2; }

image=docker.io/library/python:3.14.10-alpine3.23@sha256:f6a7dec95e6205059dccfcb07faca3ca38729ea35df01231caf1d127bacedec8
# SKILLS_REGISTRY_IP: a free, fixed private cluster IP inside the cluster's Service range (kept in the private settings
# file): the OCI client pulls from a private address over plain HTTP; a DNS name would make it try HTTPS.
ip=$(setting SKILLS_REGISTRY_IP)
[ -n "$ip" ] || { echo "skills.sh: SKILLS_REGISTRY_IP is required" >&2; exit 2; }
digest=$(python3 -I scripts/kro/lab/skills_oci.py digest examples/gitops/skills)
ref="$ip:5000/uk8s-skills@$digest"
if [ "${1:-}" = --print ]; then echo "SKILLS_OCI_REF=$ref"; exit 0; fi

code_digest=$(sha256sum <scripts/kro/lab/skills_registry.py | cut -d' ' -f1)
available=$(free -g | awk '/^Mem:/ {print $7}')
(( available >= 5 )) || { echo "skills.sh: only $available GiB of memory available, need 5 GiB" >&2; exit 1; }
k() { kubectl --context "$context" "$@"; }
render() {
  sed -e "s|<PYTHON_IMAGE>|$image|g" -e "s|<ISTIO_REVISION>|$revision|g" -e "s|<SKILLS_DIGEST>|$digest|g" \
    -e "s|<SKILLS_REGISTRY_IP>|$ip|g" -e "s|<SKILLS_CODE_DIGEST>|$code_digest|g" scripts/kro/lab/uk8s-skills-source.yaml
}

# The namespace first (its document comes first), so the server-side dry run of the rest sees the admission policies.
render | sed '/^---$/q' | k apply --server-side --field-manager uk8s-skills -f -
render | k apply --server-side --field-manager uk8s-skills --dry-run=server -f - >/dev/null
k -n uk8s-platform-skills create configmap uk8s-skills-code --from-file=scripts/kro/lab/skills_registry.py \
  --dry-run=client -o json | k apply --server-side --field-manager uk8s-skills -f -
python3 -I scripts/kro/lab/skills_oci.py configmap examples/gitops/skills uk8s-skills-blobs uk8s-platform-skills \
  | k apply --server-side --field-manager uk8s-skills -f -
render | k apply --server-side --field-manager uk8s-skills -f -
k -n uk8s-platform-skills rollout status deployment/uk8s-skills-registry --timeout="$ROLLOUT_TIMEOUT"
sidecar() { k -n uk8s-platform-skills get pods -l app.kubernetes.io/name=uk8s-skills-registry \
  -o jsonpath='{.items[*].spec.initContainers[*].name} {.items[*].spec.containers[*].name}' | grep -qw istio-proxy; }
# A pod created before istiod discovered the new namespace has no data plane (as in lab.sh): roll it once.
if ! sidecar; then
  echo "skills.sh: restarting uk8s-platform-skills/uk8s-skills-registry so it gets a sidecar"
  sleep 5
  k -n uk8s-platform-skills rollout restart deployment/uk8s-skills-registry
  k -n uk8s-platform-skills rollout status deployment/uk8s-skills-registry --timeout="$ROLLOUT_TIMEOUT"
fi
sidecar || { echo "skills.sh: the skill source has no mesh data plane" >&2; exit 1; }
echo "skills.sh: skill source ready on $context"
echo "SKILLS_OCI_REF=$ref"
