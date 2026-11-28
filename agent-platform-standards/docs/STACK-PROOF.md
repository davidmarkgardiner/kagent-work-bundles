# Proof on a second cluster

The steps below are scripted end to end by `scripts/stack/up.sh`, `scripts/stack/catalog-up.sh` and
`scripts/stack/frontdoor-probe.sh` ([docs/STACK.md](STACK.md#one-install-path)); this page keeps the manual procedure and
the acceptance criteria they implement.

Run this on the proof host from the repository root. Use a new cluster name and a private working directory.
Make every kubeconfig and Helm operation target the named proof context. Record the commit, selected artifact
digests, tool and model profiles, and elapsed time. Save command output without credentials or bearer tokens.

## Prepare Kubernetes and the mesh

```bash
set -euo pipefail
umask 077
proof='<PROOF_CLUSTER_NAME>'
ctx="kind-$proof"
work="$(mktemp -d)"
k() { kubectl --context "$ctx" "$@"; }
h() { helm --kube-context "$ctx" "$@"; }
pin() { python3 -I cluster/lib/helpers.py pin versions.lock.json "$1"; }

CLUSTER_SETTINGS='<PRIVATE_CLUSTER_SETTINGS>' bash cluster/rebuild.sh --prove-as "$proof" --only cluster
CLUSTER_SETTINGS='<PRIVATE_CLUSTER_SETTINGS>' bash cluster/rebuild.sh --prove-as "$proof" --only gateway-api
k get --raw=/readyz
k wait --for=condition=Established crd/httproutes.gateway.networking.k8s.io --timeout=2m

for ns in istio-system ate-system kagent uk8s-stack-app uk8s-ingress uk8s-platform-policy uk8s-stack-proof uk8s-tools-k8s; do
  k create namespace "$ns" --dry-run=client -o yaml | k apply -f -
done
revision="$(pin istio | cut -d. -f1,2 | tr . -)"
for ns in ate-system kagent uk8s-stack-app uk8s-ingress; do
  k label namespace "$ns" uk8s.io/mesh=enabled --overwrite
done
k label namespace uk8s-ingress istio.io/rev="$revision" --overwrite
k label namespace kagent ate.dev/api-access=true --overwrite
sed "s/<ISTIO_REVISION>/$revision/g" scripts/replica/istiod-values.yaml >"$work/istiod.yaml"
h upgrade --install istio-base base --repo https://blob.istio.io/istio-release/charts \
  --version "$(pin istio)" -n istio-system --wait
h upgrade --install "istiod-$revision" istiod --repo https://blob.istio.io/istio-release/charts \
  --version "$(pin istio)" -n istio-system -f "$work/istiod.yaml" --wait --timeout 5m
h upgrade --install uk8s-ingress gateway --repo https://blob.istio.io/istio-release/charts \
  --version "$(pin istio)" -n uk8s-ingress --set revision="$revision" --set service.type=ClusterIP --wait
k -n uk8s-ingress get pods --show-labels
```

Expect a ready API server, established Gateway API CRDs and ready Istio Deployments. Confirm that the
ingress pods carry the `app` label selected by the front-door configuration. Use a dedicated ingress
workload for this proof.

## Prepare the provider and install the stack

Prepare the pinned upstream storage and trust prerequisites for a fresh Substrate installation. Use the
chart archive staging command and values contract in [the chart README](../charts/uk8s-agent-stack/README.md).
Keep DB credentials, object-store credentials, model provider key and certificates in Kubernetes Secrets.
Obtain an application JWT issuer, the Substrate actor issuer and their reachable JWKS endpoints. Gateways and istiod must trust the TLS CA
for any remote JWKS endpoint they fetch. Keep the signing keys at their respective issuers. Ensure the
Substrate worker can resolve and establish TLS to both listeners through its configured egress. The known DNS,
network, CA and issuer gaps are recorded in [REAL-TOOLS.md](REAL-TOOLS.md#the-agents-own-call-path).

```bash
chart="$work/uk8s-agent-stack"
stack_values='<PRIVATE_STACK_VALUES>'
python3 charts/uk8s-agent-stack/prepare.py --archives '<HELM_ARCHIVE_DIRECTORY>' "$chart"
python3 -B tools/catalog/render.py helm-values >"$work/catalog-tools.json"
helm template substrate "$chart" -n ate-system --include-crds \
  -f "$stack_values" -f "$work/catalog-tools.json" >"$work/stack.yaml"
# Install what the new API server cannot recognize until CRDs are registered.
k apply --server-side -f "$chart/crds/"
k wait --for=condition=Established crd/agents.api.kagent.dev crd/agentgatewayparameters.agentgateway.dev --timeout=3m
h upgrade --install substrate "$chart" -n ate-system -f "$stack_values" \
  -f "$work/catalog-tools.json" --skip-crds --wait --timeout 15m
k wait --for=condition=Accepted gatewayclass/agentgateway --timeout=3m
k -n ate-system wait --for=condition=Programmed gateway/uk8s-stack-gateway --timeout=5m
k -n ate-system get httproutes,agentgatewaypolicies
```

Render the app listener and front door using a populated copy of
[the settings template](../templates/stack/frontdoor.env.example). Create the TLS serving Secrets and
the upstream CA Secret before rendering. Run the following with your issued files and names.
Use a Kubernetes generic Secret containing `cacert` for
`AGENT_LISTENER_CA_SECRET_NAME`. The app listener's serving certificate needs the application hostname SAN.

```bash
frontdoor='<PRIVATE_FRONTDOOR_SETTINGS>'
front_setting() { python3 -I cluster/lib/helpers.py setting "$frontdoor" "$1"; }
k -n "$(front_setting INGRESS_NAMESPACE)" create secret tls "$(front_setting PUBLIC_AGENT_TLS_SECRET_NAME)" \
  --cert='<PUBLIC_INGRESS_CERT_CHAIN>' --key='<PUBLIC_INGRESS_KEY_FILE>'
k -n "$(front_setting APP_GATEWAY_NAMESPACE)" create secret tls "$(front_setting APP_GATEWAY_TLS_SECRET_NAME)" \
  --cert='<APP_LISTENER_CERT_CHAIN>' --key='<APP_LISTENER_KEY_FILE>'
k -n "$(front_setting INGRESS_NAMESPACE)" create secret generic "$(front_setting AGENT_LISTENER_CA_SECRET_NAME)" \
  --from-file=cacert='<APP_LISTENER_CA_FILE>'
for template in app-listener frontdoor; do
  python3 -I cluster/lib/helpers.py render "templates/stack/$template.yaml.tmpl" "$frontdoor" >"$work/$template.yaml"
  k apply --dry-run=server -f "$work/$template.yaml"
  k apply -f "$work/$template.yaml"
done
k -n uk8s-stack-app wait --for=condition=Programmed gateway/uk8s-stack-app --timeout=5m
k -n uk8s-stack-app get service,deploy,pod
```

Expect a ClusterIP app listener. Set the two real-tool peer settings files using the actual gateway
Deployment pod label and its ServiceAccount, plus `ASM_REVISION` and `TRUST_DOMAIN`. Apply the reviewed
read-only backend once for both gateways. The chart supplies challenge-specific reader RBAC.

```bash
api="$(k -n default get endpointslices -l kubernetes.io/service-name=kubernetes -o json |
  jq -er '[.items[].endpoints[].addresses[] | . + (if contains(":") then "/128" else "/32" end)] | unique | join(",")')"
python3 -I scripts/real-tools/render.py k8s-stack '<STACK_GATEWAY_SETTINGS>' \
  '<APP_GATEWAY_SETTINGS>' '' "$api" >"$work/tools.json"
k apply --server-side -f "$work/tools.json"
k -n uk8s-tools-k8s rollout status deployment/uk8s-k8s-reader-mcp --timeout=3m
h test substrate -n ate-system --logs --timeout 10m | tee "$work/helm-test.log"
```

Expect each hook to succeed. The model must return a chat completion. Every active catalog backend must
be Ready and advertise its reviewed tool names over MCP through the gateway. The A2A task must finish and
return the fresh tool challenge. Save the corresponding gateway MCP call event. A failed hook leaves
the release unproven. Diagnose TLS with the expected CA and SAN, inspect Gateway Programmed and route
Accepted/ResolvedRefs conditions, and inspect worker egress and actor policy before retrying.

## Activate catalog admission and request an agent

Use a populated copy of [the catalog settings template](../templates/stack/catalog.env.example). Set the app gateway name to `uk8s-stack-app`,
its namespace to `uk8s-stack-app`, and use the same application issuer, JWKS and hostname as the front
door. Set `AGENT_JWT_ISSUER`, `AGENT_JWKS_URL` and `AGENT_SUBJECT_PREFIX` to the Substrate actor identity
used for MCP, and list the selected fixture actor subject in the model gateway allow-list. For the
self-test projected token, use the API server's configured service-account issuer and an HTTPS JWKS
endpoint reachable from agentgateway. Publish a private DNS mapping for the application hostname to the
app gateway ClusterIP within the proof Job and Substrate egress DNS view. The external DNS view goes to
Istio. Verify the DNS answers and TLS trust from both views. The pinned kindnet includes NetworkPolicy support. Confirm enforcement from an authorized gateway connection
and a denied connection from the proof namespace.

```bash
catalog_settings='<PRIVATE_CATALOG_SETTINGS>'
python3 -B tools/catalog/render.py check --settings "$catalog_settings"
ADMISSION_CONTEXT="$ctx" KRO_SETTINGS="$catalog_settings" bash scripts/admission/up.sh --mode deny
h upgrade --install kro oci://registry.k8s.io/kro/charts/kro --version "$(pin kro)" \
  -n kro-system --create-namespace --wait --timeout 5m
test "$(python3 -I cluster/lib/helpers.py setting "$catalog_settings" KRO_CONTEXT)" = "$ctx"
KRO_SETTINGS="$catalog_settings" bash scripts/catalog/install.sh
proof_ca="$(python3 -I cluster/lib/helpers.py setting "$catalog_settings" SELF_TEST_CA_CONFIGMAP)"
if [[ -n "$proof_ca" ]]; then
  k -n uk8s-stack-checks create configmap "$proof_ca" --from-file=ca.crt='<APP_LISTENER_CA_FILE>' \
    --dry-run=client -o yaml | k apply -f -
fi
k wait --for=condition=Ready resourcegraphdefinition/uk8s-secure-agent --timeout=3m
k get validatingadmissionpolicy uk8s-grant-matrix -o json |
  jq -e '(.status.typeChecking.expressionWarnings // []) | length == 0'
```

Apply the request below through the trusted deployment identity only after a server-side dry run rejects
an unknown model, unknown skill, unknown tool entry and a tool name outside the caller's matrix grant.

```bash
agent=uk8s-overseer-health
python3 -B tools/catalog/render.py request catalog/examples/overseer-health.json \
  --settings "$catalog_settings" >"$work/agent.json"
reject() {
  if jq "$1" "$work/agent.json" | k apply --dry-run=server -f - >"$work/denied.log" 2>&1; then
    echo "Unexpected admission" >&2
    return 1
  fi
  grep -F "$2" "$work/denied.log"
}
reject '.spec.modelConfig = "unknown"' 'model selection must be a reviewed catalog entry'
reject '.spec.skills = ["unknown"]' 'skills must be reviewed catalog entries'
reject '.spec.tools += [{entry: "unknown", tools: ["k8s_get_resources"]}]' 'every tool must exist'
reject '.spec.tools[0].tools += ["k8s_delete_resource"]' 'every tool must exist'
k apply --dry-run=server -f "$work/agent.json"
time k apply -f "$work/agent.json"
k -n uk8s-stack-checks wait --for=condition=Complete "job/$agent-test" --timeout=10m
k -n uk8s-stack-checks logs "job/$agent-test"
k wait --for=jsonpath='{.status.selfTest}'=Passed "secureagent/$agent" --timeout=2m
k wait --for=condition=Ready "secureagent/$agent" --timeout=2m
```

Expect a fresh challenge returned by the agent's own granted call, a completed Job and
`status.selfTest=Passed`. Confirm the Job's owner reference is the SecureAgent. Capture the creation,
worker-ready and self-test completion timestamps. For a failure control, run this fixture with the
actor identity absent from the model allow-list, record the failed Job and absent Ready condition, then
restore the allow-list and recreate the disposable proof instance before the positive run.

## Verify both gateways and shut down one agent

Obtain three short-lived application JWTs from the application authentication handshake. Save the
allowed one, a valid token with the wrong audience, and a token with an invalid signature as separate
private curl header files with the line `Authorization: Bearer <JWT>`. In another terminal, run
`kubectl --context "<KIND_PROOF_CONTEXT>" -n uk8s-ingress port-forward svc/uk8s-ingress 18443:443`.
Keep host and SNI at the application hostname using curl's resolve override. Capture body and status
separately. Run the same TLS probe with an untrusted CA and expect curl exit 60.

```bash
host="$(python3 -I cluster/lib/helpers.py setting "$frontdoor" PUBLIC_AGENT_HOST)"
pubca='<PUBLIC_INGRESS_CA_FILE>'
allow_header='<ALLOWED_APPLICATION_HEADER_FILE>'
wrong_header='<WRONG_AUDIENCE_HEADER_FILE>'
bad_header='<INVALID_SIGNATURE_HEADER_FILE>'
path="/agents/$agent/$agent-agent/"
printf '%s\n' '{"jsonrpc":"2.0","id":"frontdoor-proof","method":"SendMessage","params":{"message":{"role":"ROLE_USER","messageId":"frontdoor-proof","parts":[{"text":"Identify your purpose."}]}}}' >"$work/a2a.json"
request() {
  curl -sS --cacert "$pubca" --resolve "$host:18443:127.0.0.1" \
    -H "Host: $host" -H 'Content-Type: application/json' -H 'A2A-Version: 1.0' \
    --data-binary @"$work/a2a.json" -o "$work/response.json" -w '%{http_code}' \
    "$@" "https://$host:18443$path"
}
test "$(request)" = 403
test "$(request -H "@$bad_header")" = 401
test "$(request -H "@$wrong_header")" = 403
test "$(request -H "@$allow_header")" = 200
jq -e '.result.task.status.state == "TASK_STATE_COMPLETED"' "$work/response.json"

k patch "secureagent/$agent" --type=merge -p '{"spec":{"enabled":false}}'
k wait --for=jsonpath='{.spec.replicas}'=0 -n "$agent" \
  "workerpool/$agent-workers" --timeout=3m
k wait --for=jsonpath='{.status.selfTest}'=Disabled "secureagent/$agent" --timeout=3m
test "$(request -H "@$allow_header")" = 403
k -n uk8s-stack-checks wait --for=delete "job/$agent-test" --timeout=3m
k -n "$agent" get workerpool,pod,httproute,agentgatewaypolicy
k -n "$agent" get "agentgatewaypolicy/$agent-agent-auth" -o json |
  jq -e '.spec.traffic.authorization.policy.matchExpressions == ["false"]'
k -n "$agent" get agentgatewaypolicy uk8s-k8s-reader-mcp-auth -o json |
  jq -e '.spec.traffic.authorization.policy.matchExpressions == ["false"]'
k patch "secureagent/$agent" --type=merge -p '{"spec":{"enabled":true}}'
k wait --for=jsonpath='{.status.selfTest}'=Passed "secureagent/$agent" --timeout=10m
test "$(request -H "@$allow_header")" = 200
```

Verify that the generated workers actually terminate, the app listener denies the disabled agent even
when addressed internally, and its MCP policy denies a fresh call with a still-valid actor token.
Repeat the positive public request after re-enable. Inspect Istio and agentgateway logs to attribute
each denial to the expected hop. A valid token denied by the per-agent policy must have reached
agentgateway. An invalid application token must stop at Istio. Inspect the live listener and route
status and Envoy upstream TLS context to confirm SAN validation and verify gateway-to-tool mTLS
from the destination-side Istio connection telemetry.

## Record per-agent telemetry

```bash
k create namespace uk8s-observability --dry-run=client -o yaml | k apply -f -
k label namespace uk8s-observability uk8s.io/mesh=enabled istio.io/rev="$revision" --overwrite
python3 -I cluster/lib/helpers.py render templates/stack/telemetry.yaml.tmpl "$catalog_settings" |
  k apply -f -
OBS_CONTEXT="$ctx" OBS_GRAFANA=0 bash scripts/observability/up.sh
k -n uk8s-stack-app get agentgatewaypolicy uk8s-gateway-tracing -o yaml
k -n uk8s-stack-app logs deploy/uk8s-stack-app --since=10m >"$work/gateway.log"
```

After running the request and self-test again, inspect the Prometheus
`agentgateway_requests_total` and `agentgateway_mcp_requests_total` series for the namespaced A2A
and tool route. Compare the successful task with its traced MCP call in Tempo and the gateway's
access log. Keep only route, decision, status, timestamp and trace identifier in the shared proof
report. Use the trace, metrics and logs to confirm that denial begins before a backend invocation
on the disabled route. Record any missing telemetry as a proof gap.

For direct queries, start two port-forwards in separate terminals on the proof host.

```bash
kubectl --context '<KIND_PROOF_CONTEXT>' -n uk8s-observability port-forward svc/uk8s-prometheus 19090:9090
kubectl --context '<KIND_PROOF_CONTEXT>' -n uk8s-observability port-forward svc/uk8s-tempo 13200:3200
```

Then confirm nonempty metrics and at least one trace following a newly submitted task.

```bash
curl -fsSG http://127.0.0.1:19090/api/v1/query \
  --data-urlencode "query=sum by (route,status) (increase(agentgateway_requests_total{route=\"$agent/$agent-agent-route\"}[10m]))" |
  jq -e '.status == "success" and (.data.result | length > 0)'
curl -fsSG http://127.0.0.1:19090/api/v1/query \
  --data-urlencode "query=sum by (route,method) (increase(agentgateway_mcp_requests_total{route=\"$agent/uk8s-k8s-reader-mcp-route\"}[10m]))" |
  jq -e '.status == "success" and (.data.result | length > 0)'
curl -fsSG http://127.0.0.1:13200/api/search \
  --data-urlencode 'q={resource.service.name="uk8s-stack-app"}' |
  jq -e '.traces | length > 0'
```