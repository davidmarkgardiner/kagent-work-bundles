#!/usr/bin/env bash
# Platform layer, once per cluster: kagent, kro + the ReleasedAgent template
# with this environment's catalog, and the mock model. The release (agent
# instances + smoke test) then comes from Nexus via Flux.
#   ENV=preprod|prod CTX=<kube context> platform/install.sh
# kagent 0.10.7: the version work runs (Dec 2026).
set -euo pipefail
cd "$(dirname "$0")"
CTX="${CTX:-kind-flux-oci-demo}"
VER="${KAGENT_VERSION:-0.10.7}"
KRO_VER="${KRO_VERSION:-0.9.4}"
ENV="${ENV:-preprod}"
k() { kubectl --context "$CTX" "$@"; }

k create namespace kagent --dry-run=client -o yaml | k apply -f -
k -n kagent create configmap mock-llm --from-file=mock_llm.py --from-file=mock_answers.json --dry-run=client -o yaml | k apply -f -
k apply -f mock-llm.yaml
k -n kagent create configmap skills-source --from-file=skills/ --dry-run=client -o yaml | k apply -f -
k apply -f skills-git.yaml
k apply -f smoke-rbac.yaml

OFF=()
for a in kgateway-agent istio-agent promql-agent observability-agent argo-rollouts-agent \
         helm-agent cilium-policy-agent cilium-manager-agent cilium-debug-agent grafana-mcp \
         kagent-tools ui; do
  OFF+=(--set "$a.enabled=false")
done

helm --kube-context "$CTX" upgrade --install kagent-crds \
  oci://ghcr.io/kagent-dev/kagent/helm/kagent-crds --version "$VER" -n kagent
helm --kube-context "$CTX" upgrade --install kagent \
  oci://ghcr.io/kagent-dev/kagent/helm/kagent --version "$VER" -n kagent \
  "${OFF[@]}" --set providers.openAI.apiKey=demo-key \
  --wait --timeout 10m

# kro, then the template rendered with this environment's catalog
helm --kube-context "$CTX" upgrade --install kro oci://registry.k8s.io/kro/charts/kro \
  --version "$KRO_VER" -n kro-system --create-namespace --wait --timeout 5m
set -a; . "catalog/$ENV.env"; set +a
sed -e "s#__ENV__#$ENV#" -e "s#__FLEET_HEALTH_REF__#$FLEET_HEALTH_REF#" released-agent-rgd.yaml | k apply -f -
until k get crd releasedagents.agents.demo.io >/dev/null 2>&1; do sleep 2; done
k -n kagent rollout status deploy/mock-llm --timeout=3m
k -n kagent get pods
