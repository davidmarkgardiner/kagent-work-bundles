#!/usr/bin/env bash
# kro refuses a ResourceGraphDefinition change that removes a field from the
# instance schema, and then stops reconciling every instance of it. Catch that
# in CI: compare the template's fields with the live CRD on each cluster we can
# read. Adding fields is fine; removing or renaming one needs a new version.
set -euo pipefail
cd "$(dirname "$0")/.."
. ci/lib.sh
NEW="$(sed -e 's/__ENV__/check/' -e 's/__FLEET_HEALTH_REF__/check/' platform/released-agent-rgd.yaml \
  | kubectl create --dry-run=client -o json -f -)"
rc=0
for ctx in "$EVAL_CTX" "$PREPROD" "$PROD"; do
  LIVE="$(kubectl --context "$ctx" get crd releasedagents.agents.demo.io -o json 2>/dev/null)" || {
    echo "template check: $ctx has no ReleasedAgent CRD yet, skipped"; continue; }
  python3 - "$ctx" <(echo "$NEW") <(echo "$LIVE") <<'PY' || rc=1
import json, sys
ctx, new, live = sys.argv[1], json.load(open(sys.argv[2])), json.load(open(sys.argv[3]))
schema = new["spec"]["schema"]
newf = {"spec": set(schema.get("spec", {})), "status": set(schema.get("status", {}))}
ver = next(v for v in live["spec"]["versions"] if v.get("storage"))
props = ver["schema"]["openAPIV3Schema"]["properties"]
livef = {k: set((props.get(k) or {}).get("properties", {})) for k in ("spec", "status")}
KRO_OWNED = {"conditions", "state", "observedGeneration", "managedResources"}   # kro adds these itself
livef["status"] -= KRO_OWNED
gone = [f"{k}.{f}" for k in livef for f in sorted(livef[k] - newf[k])]
if schema.get("apiVersion") != ver["name"] or schema.get("kind") != live["spec"]["names"]["kind"]:
    gone.append(f"kind/version changed from {live['spec']['names']['kind']}/{ver['name']}")
if gone:
    sys.exit(f"BLOCKED: template drops {gone} that {ctx} already serves; kro would refuse it. "
             "Keep the field, or publish a new version (e.g. v1alpha2) alongside.")
print(f"template check: {ctx} ok")
PY
done
exit $rc
