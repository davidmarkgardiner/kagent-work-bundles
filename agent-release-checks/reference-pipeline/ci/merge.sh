#!/usr/bin/env bash
# What the GitLab pipeline does when a merge request lands on main:
#   0. checks that need no deploy: clean tree, kro template, server dry-run of
#      every environment's overlay
#   1. push release/ to Nexus as one artifact per commit (never replaced)
#   2. eval those exact bytes, by digest, on the eval cluster
#   3. register the result; the status comes from the report
#   4. only if it passed: sign the digest, attach the eval report, move "preprod"
set -euo pipefail
cd "$(dirname "$0")/.."
. ci/lib.sh

SHA="$(git rev-parse HEAD)"; SHORT="${SHA:0:12}"
[ -z "$(git status --porcelain -- release ci platform cluster)" ] \
  || die "REFUSED: uncommitted changes under release/ ci/ platform/ cluster/; the artifact must be the commit"

WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT

# 0. Cheap checks first
ci/eval-cluster.sh
ci/check-template.sh
for env in preprod prod; do
  render "release/agents/overlays/$env" "cluster/$env/cluster-vars.yaml" > "$WORK/$env.yaml"
  kubectl --context "$EVAL_CTX" apply --dry-run=server -f "$WORK/$env.yaml" >/dev/null \
    || die "BLOCKED: the $env overlay doesn't pass a server dry-run"
done
echo "checks passed: template, dry-run of preprod and prod overlays"
EXPECT="$(python3 -c '
import sys, yaml
print(",".join(d["metadata"]["name"] for d in yaml.safe_load_all(open(sys.argv[1])) if d and d["kind"] == "ReleasedAgent"))' "$WORK/prod.yaml")"

# 1. Candidate: one immutable artifact per commit. A rerun reuses it.
rc=0; DIGEST="$(oci_digest "$SHA")" || rc=$?
if [ $rc = 3 ]; then
  mkdir "$WORK/build"; cp -R release/. "$WORK/build/"
  find "$WORK/build" -name __pycache__ -prune -exec rm -rf {} +       # never ship local caches
  printf 'RELEASE=%s\nBUILD_ID=%s\nEXPECT_AGENTS=%s\n' "$SHORT" "$(date +%s)-$$" "$EXPECT" \
    > "$WORK/build/smoke/release.env"                                  # a new smoke Job per build
  DIGEST="$(flux push artifact "$OCI:$SHA" --path="$WORK/build" --source="local://flux-oci-demo" \
    --revision="main@sha1:$SHA" --creds="$CREDS" --insecure-registry -o json \
    | python3 -c 'import json,sys;print(json.load(sys.stdin)["digest"])')"
  [ "$(oci_digest "$SHA")" = "$DIGEST" ] || die "pushed $SHORT but Nexus doesn't serve that digest"
  echo "pushed candidate $SHORT ($DIGEST)"
elif [ $rc = 0 ]; then
  echo "candidate $SHORT already in Nexus ($DIGEST); reusing it"
else
  die "can't read Nexus"
fi

# 2 + 3. Eval, then register whatever happened
ci/eval.sh "$SHA" "$DIGEST" "$WORK/report.json" || true
ci/register.sh "$SHA" "$DIGEST" "$WORK/report.json" \
  || die "BLOCKED: $SHORT did not pass eval; preprod not moved"

# 4. Sign (clusters only apply signed artifacts) and attach the eval report
cosign sign --key "$KEYS/cosign.key" --tlog-upload=false "${COSIGN_FLAGS[@]}" -y \
  "$REGISTRY/$REPO@$DIGEST" >/dev/null 2>&1 || die "signing failed"
cosign attest --key "$KEYS/cosign.key" --tlog-upload=false "${COSIGN_FLAGS[@]}" -y \
  --type https://flux-oci-demo/eval/v1 --predicate "$WORK/report.json" \
  "$REGISTRY/$REPO@$DIGEST" >/dev/null 2>&1 || die "attaching the eval report failed"
oci_tag preprod "$DIGEST" || die "could not move preprod"
echo "signed $SHORT and moved preprod to it"
