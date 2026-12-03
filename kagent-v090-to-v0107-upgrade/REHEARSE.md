# Rehearse the direct Helm upgrade

## 1. Select the target and capture the baseline

Start with a read-only review. Use the change-approved, nonproduction context and the Helm release names already used by that install. Run commands from this bundle directory. Replace the example variables with workplace values. Use public chart addresses for an isolated lab with registry access, or substitute the approved internal mirror or local chart archives at work.

```bash
CTX=your-approved-nonproduction-context
NS=kagent
APP_RELEASE=kagent
CRD_RELEASE=kagent-crds
CRD_CHART=oci://ghcr.io/kagent-dev/kagent/helm/kagent-crds
APP_CHART=oci://ghcr.io/kagent-dev/kagent/helm/kagent
AGENT=lab-go
TARGET_VERSION=0.10.7

kubectl --context "$CTX" -n "$NS" get deploy,agent,modelconfig,pvc,svc
helm --kube-context "$CTX" -n "$NS" list
kubectl --context "$CTX" get crd agents.kagent.dev modelconfigs.kagent.dev
```

Use the workplace backup procedure to take a database backup, export custom resources and capture both releases' values. Record the original Agent and ModelConfig UIDs, running image digests and, where applicable, the PostgreSQL PVC UID. Verify you can locate the backup and record the rollback owner. Keep backup files and live connection details private. The work upgrade should use the existing database rather than silently provisioning a second database. The lab held its bundled PostgreSQL image at 18.3 Alpine to isolate the application upgrade.

Use an existing nonproduction Go agent or see [the synthetic fixture](#optional-synthetic-fixture). Send an ordinary request. Store the raw receipt in a private local directory. The helper uses the same trailing-slash controller route as the successful lab test.

```bash
EVIDENCE_DIR=$(mktemp -d)
./kagent-a2a-invoke.sh --context "$CTX" --ns "$NS" --controller-ns "$NS" \
  --agent "$AGENT" --text 'Reply with LAB_FIXTURE_OK.' --local-port 18090 \
  --receipt-file "$EVIDENCE_DIR/before-a2a.json"
SESSION_ID=$(jq -er '.result.contextId // .result.status.message.contextId // .result.history[0].contextId' \
  "$EVIDENCE_DIR/before-a2a.json")
```

## 2. Render, review and apply

[LAB-VALUES.yaml](LAB-VALUES.yaml) and the [UI post-render filter](omit-ui) are the exact minimal lab profile. For an existing work install, use reviewed workplace values. The lab fixture points at its own model and uses the bundled evaluation database. Retain the workplace identity configuration and approved model and database settings. To reproduce the lab's UI omission, use the supplied filter with the same Helm install and upgrade commands. It needs local Python 3 and only processes manifest text. The deployed runtime and fixture are Go.

Review targets for `controller.goAgentImage`, existing model settings, exact mirrored digests, explicit agent runtime, and old Substrate settings. On the tested minimal profile both CRD and application releases used `kmcp.enabled=false`. If the workplace has a separately managed kMCP deployment, preserve its ownership. Use the reviewed CRD overrides when applicable.

```bash
APP_VALUES=reviewed-work-values.yaml
helm template "$CRD_RELEASE" "$CRD_CHART" -n "$NS" --version "$TARGET_VERSION" \
  --set kmcp.enabled=false > "$EVIDENCE_DIR/crds-target.yaml"
helm template "$APP_RELEASE" "$APP_CHART" -n "$NS" --version "$TARGET_VERSION" \
  -f "$APP_VALUES" --post-renderer ./omit-ui > "$EVIDENCE_DIR/app-target.yaml"
```

Review chart ownership and rendered kinds before mutating the approved target. Backups and the original A2A reply are preconditions for the rehearsal. Use the work team's normal GitOps or Helm process. When Helm owns both releases, use this order:

```bash
helm upgrade "$CRD_RELEASE" "$CRD_CHART" --version "$TARGET_VERSION" \
  --kube-context "$CTX" -n "$NS" --set kmcp.enabled=false --wait --timeout 5m
kubectl --context "$CTX" wait crd/agentharnesses.kagent.dev --for=condition=Established --timeout=90s

helm upgrade "$APP_RELEASE" "$APP_CHART" --version "$TARGET_VERSION" \
  --kube-context "$CTX" -n "$NS" --reset-values -f "$APP_VALUES" \
  --post-renderer ./omit-ui --wait --timeout 10m
```

Use `--reset-values` only with the complete, reviewed overrides for the target. Do not delete CRDs or replace an existing persistent volume. The upstream guide documents rollback and database compatibility details. If the rollout fails, capture events, migration status and image/values differences before choosing a recovery under the workplace change plan. [Upstream 0.x upgrade guide](https://www.kagent.dev/docs/kagent/0.x/operations/upgrade/)

## 3. Verify the same session and the updated APIs

Recycle checks through the new controller after confirming the old controller pod has gone and the agent Deployment uses the approved Go 0.10.7 image. Continue the exact session from Step 1.

```bash
kubectl --context "$CTX" -n "$NS" get deploy,pod,agent,modelconfig,pvc
kubectl --context "$CTX" get crd agents.kagent.dev modelconfigs.kagent.dev agentharnesses.kagent.dev
kubectl --context "$CTX" get --raw "/apis/kagent.dev/v1alpha1/namespaces/$NS/agents/$AGENT" |
  jq '{apiVersion, uid: .metadata.uid}'

./kagent-a2a-invoke.sh --context "$CTX" --ns "$NS" --controller-ns "$NS" \
  --agent "$AGENT" --context-id "$SESSION_ID" --text 'Continue and reply with LAB_FIXTURE_OK.' \
  --local-port 18090 --receipt-file "$EVIDENCE_DIR/after-a2a.json"
jq -e --arg sid "$SESSION_ID" \
  '(.result.contextId // .result.status.message.contextId // .result.history[0].contextId) == $sid' \
  "$EVIDENCE_DIR/after-a2a.json"
```

Read the PostgreSQL migration metadata through the approved database access path. Confirm the existing session and pre-upgrade events remain readable and the continued session appended events. Compare the previously captured Kubernetes UIDs. Use a server-side dry-run of a new Agent object with runtime omitted if you need to verify the default without creating a Python workload. Confirm no Substrate CRDs or workloads are required by this release and no unwanted UI or bundled tools appeared.

## Optional synthetic fixture

[fixture/main.go](fixture/main.go) returns a deterministic OpenAI-compatible response. It needs no real provider credential. Use it on a fresh rehearsal stack or a separate ModelConfig. Keep the existing Default ModelConfig in place for shared agents.

1. Build the Go binary with `CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -o fixture/fixture fixture/main.go`. Use the actual node architecture if it differs. Build the [scratch image](fixture/Dockerfile) for the same platform with your approved build process.
2. In Kind, load the local image `kagent-0107-model-fixture:local` and apply [fixture/fixture.yaml](fixture/fixture.yaml). On AKS, import the fixture into an approved registry, set the image to its mirrored digest and replace `imagePullPolicy: Never` with the approved policy. Adapt manifest namespaces consistently.
3. On a blank lab install only, use [LAB-VALUES.yaml](LAB-VALUES.yaml) with a synthetic value in the `kagent-openai` Secret under `OPENAI_API_KEY`. Install v0.9.0 CRDs and the v0.9.0 application before the baseline. Apply [fixture/agent.yaml](fixture/agent.yaml), wait for Ready, and resume Step 1. The bundled PVC and bundled database settings in the lab values are for this disposable evaluation profile.
