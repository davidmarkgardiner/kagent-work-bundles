#!/usr/bin/env bash
# Promotion gate, prod verification, automatic rollback.
#   1. The registry must say this release passed eval, for this exact digest.
#   2. Pre-prod must run that digest, and Flux must report the agents and the
#      smoke Job ready at it.
#   3. Move "prod". The rollback target is the last release that was confirmed
#      healthy in prod (registry: prod/last-good.json), not whatever ran before.
#   4. Wait for prod's smoke test, then watch prod for WATCH_SECONDS. On failure,
#      move "prod" back to the last good release and wait until prod is healthy
#      on it again. Only one promotion runs at a time.
# At work this is a manual GitLab job with resource_group: prod.
#   ci/promote.sh [COMMIT]          default: HEAD
# Exit: 0 promoted, 1 blocked or rolled back, 3 rollback failed (page someone).
set -euo pipefail
cd "$(dirname "$0")/.."
. ci/lib.sh
WAIT="${WAIT_SECONDS:-900}"; WATCH="${WATCH_SECONDS:-60}"
SHA="$(git rev-parse "${1:-HEAD}^{commit}")"; SHORT="${SHA:0:12}"
trap release_locks EXIT
lock promote-prod

ks_json() { kubectl --context "$1" -n flux-system get kustomization "$2" -o json 2>/dev/null; }
# Ask Flux to look now instead of at its next interval.
nudge() {
  local ctx="$1" now; now="$(date +%s)"
  kubectl --context "$ctx" -n flux-system annotate --overwrite ocirepository agent-manifests \
    reconcile.fluxcd.io/requestedAt="$now" >/dev/null 2>&1 || true
  kubectl --context "$ctx" -n flux-system annotate --overwrite kustomization agents agent-smoke \
    reconcile.fluxcd.io/requestedAt="$now" >/dev/null 2>&1 || true
}
smoke_log() { kubectl --context "$1" -n kagent logs job/agent-smoke --tail=20 2>/dev/null | grep -v '^REPORT' | sed 's/^/  /' || true; }

# One Kustomization, one read: 0 ready at digest, 1 failed at digest, 2 not yet.
ks_state() {
  ks_json "$1" "$2" | python3 -c '
import json, sys
want = sys.argv[1]
try: k = json.load(sys.stdin)
except ValueError: sys.exit(2)
st = k.get("status", {})
ready = next((c for c in st.get("conditions", []) if c["type"] == "Ready"), {})
current = st.get("observedGeneration") == k["metadata"].get("generation")
att, app = st.get("lastAttemptedRevision", ""), st.get("lastAppliedRevision", "")
if current and att.endswith(want) and ready.get("reason") in ("HealthCheckFailed", "ReconciliationFailed", "BuildFailed", "ArtifactFailed"):
    print(ready.get("message", "")[:300]); sys.exit(1)
sys.exit(0 if current and att.endswith(want) and app.endswith(want) and ready.get("status") == "True" else 2)' "$3"
}

# Agents and smoke Job ready at DIGEST in CTX: 0 pass, 1 fail, 2 timeout.
wait_release() {
  local ctx="$1" want="$2" end=$((SECONDS + WAIT)) k s msg all
  while :; do
    all=0
    for k in agents agent-smoke; do
      s=0; msg="$(ks_state "$ctx" "$k" "$want")" || s=$?
      [ $s = 1 ] && { echo "  flux ($k): $msg"; return 1; }
      [ $s = 0 ] || all=1
    done
    [ $all = 0 ] && return 0
    (( SECONDS < end )) || return 2
    sleep 5
  done
}

# After the smoke test: prod must stay healthy for WATCH seconds.
watch_prod() {
  local want="$1" end=$((SECONDS + WATCH)) bad
  while (( SECONDS < end )); do
    ks_state "$PROD" agents "$want" >/dev/null || { echo "  agents Kustomization no longer ready"; return 1; }
    bad="$(kubectl --context "$PROD" -n kagent get releasedagents -o jsonpath='{range .items[?(@.status.state!="ACTIVE")]}{.metadata.name} {end}' 2>/dev/null)" \
      || { echo "  can't read prod agents"; return 1; }
    [ -z "$bad" ] || { echo "  agents not ACTIVE: $bad"; return 1; }
    bad="$(kubectl --context "$PROD" -n kagent get deploy -l app.kubernetes.io/managed-by=kagent -o json 2>/dev/null \
      | python3 -c 'import json,sys
print(" ".join(d["metadata"]["name"] for d in json.load(sys.stdin)["items"] if (d["status"].get("availableReplicas") or 0) < d["spec"].get("replicas",1)))' 2>/dev/null)" || true
    [ -z "$bad" ] || { echo "  agent pods unavailable: $bad"; return 1; }
    sleep 10
  done
}

record() {   # record FILE_PATH JSON
  local f; f="$(mktemp)"; echo "$2" > "$f"; reg_put "$f" "$1" || echo "  warning: could not write $1 to the registry"; rm -f "$f"
}
now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# 1. Registry: passed eval, for this digest
rc=0; WANT="$(oci_digest "$SHA")" || rc=$?
[ $rc = 0 ] || { [ $rc = 3 ] && die "BLOCKED: $SHORT is not in Nexus" || die "BLOCKED: can't read Nexus"; }
rc=0; REC="$(reg_get "releases/$SHA/release.json")" || rc=$?
[ $rc = 0 ] || { [ $rc = 3 ] && die "BLOCKED: $SHORT has no registry entry" || die "BLOCKED: can't read the registry"; }
read -r STATUS RDIGEST < <(echo "$REC" | python3 -c 'import json,sys;r=json.load(sys.stdin);print(r.get("status"),r.get("digest"))')
[ "$STATUS" = passed ] || die "BLOCKED: registry status for $SHORT is '$STATUS', not passed"
[ "$RDIGEST" = "$WANT" ] || die "BLOCKED: $SHORT now points at $WANT, but eval passed $RDIGEST"
cosign verify --key "$KEYS/cosign.pub" --insecure-ignore-tlog "${COSIGN_FLAGS[@]}" "$REGISTRY/$REPO@$WANT" >/dev/null 2>&1 \
  || die "BLOCKED: $SHORT is not signed by CI"
echo "registry: $SHORT passed eval and is signed"

# 2. Pre-prod
[ "$(oci_digest preprod)" = "$WANT" ] || die "BLOCKED: preprod is not on $SHORT"
echo "waiting for the pre-prod smoke test on $SHORT..."
rc=0; wait_release "$PREPROD" "$WANT" || rc=$?
if [ $rc != 0 ]; then
  [ $rc = 2 ] && echo "BLOCKED: no pre-prod result for $SHORT after ${WAIT}s" || echo "BLOCKED: pre-prod failed on $SHORT"
  smoke_log "$PREPROD"; exit 1
fi
echo "pre-prod passed:"; smoke_log "$PREPROD"
[ "$(oci_digest preprod)" = "$WANT" ] || die "BLOCKED: preprod moved on while we waited"

# 3. What prod runs now, and what we'd roll back to
rc=0; CUR="$(oci_digest prod)" || rc=$?
case $rc in 0) ;; 3) CUR="" ;; *) die "BLOCKED: can't tell what prod runs now (Nexus error); prod not touched" ;; esac
rc=0; GOOD="$(reg_get prod/last-good.json)" || rc=$?
case $rc in 0) ;; 3) GOOD="" ;; *) die "BLOCKED: can't read prod/last-good.json; prod not touched" ;; esac
[ -z "$GOOD" ] || GOOD="$(echo "$GOOD" | python3 -c 'import json,sys;print(json.load(sys.stdin)["digest"])')"
if [ -n "$CUR" ] && [ "$CUR" != "$GOOD" ] && [ "$CUR" != "$WANT" ]; then
  echo "note: prod runs ${CUR:7:12}, which was never confirmed healthy; rollback target stays ${GOOD:7:12}"
fi

if [ "$CUR" = "$WANT" ]; then
  echo "prod already points at $SHORT; checking it is healthy rather than assuming so"
else
  [ -n "$GOOD" ] && { oci_tag prod-previous "$GOOD" || die "could not save prod-previous; prod not touched"; }
  oci_tag prod "$WANT" || die "could not move prod"
  nudge "$PROD"
  echo "PROMOTED: prod now points at $SHORT; waiting for the prod smoke test..."
fi

# 4. Verify in prod; roll back on failure
rc=0; wait_release "$PROD" "$WANT" || rc=$?
if [ $rc = 0 ]; then
  echo "prod smoke passed; watching prod for ${WATCH}s..."
  watch_prod "$WANT" || rc=1
fi
if [ $rc = 0 ]; then
  record prod/last-good.json "{\"release\": \"$SHA\", \"digest\": \"$WANT\", \"confirmed_at\": \"$(now)\"}"
  record "releases/$SHA/prod.json" "{\"status\": \"promoted\", \"at\": \"$(now)\"}"
  echo "prod passed:"; smoke_log "$PROD"; exit 0
fi

echo "PROD FAILED on $SHORT$([ $rc = 2 ] && echo " (no result after ${WAIT}s)")"
if [ -z "$GOOD" ] || [ "$GOOD" = "$WANT" ]; then
  record "releases/$SHA/prod.json" "{\"status\": \"failed-no-rollback\", \"at\": \"$(now)\"}"
  echo "no release has been confirmed healthy in prod, so there is nothing to roll back to."
  echo "prod is left on $SHORT: fix forward with a new release, or revert the commit."
  smoke_log "$PROD"; exit 1
fi
[ "$(oci_digest prod)" = "$WANT" ] || { echo "prod no longer points at $SHORT (someone moved it); not rolling back"; exit 1; }
oci_tag prod "$GOOD" || { echo "ROLLBACK FAILED: could not move prod back to ${GOOD:7:12}"; exit 3; }
nudge "$PROD"
echo "moved prod back to ${GOOD:7:12}; waiting for prod to be healthy on it..."
smoke_log "$PROD"
rc=0; wait_release "$PROD" "$GOOD" || rc=$?
if [ $rc = 0 ]; then
  record "releases/$SHA/prod.json" "{\"status\": \"rolled-back\", \"to\": \"$GOOD\", \"at\": \"$(now)\"}"
  echo "ROLLED BACK: prod is healthy again on ${GOOD:7:12}"; exit 1
fi
record "releases/$SHA/prod.json" "{\"status\": \"rollback-failed\", \"to\": \"$GOOD\", \"at\": \"$(now)\"}"
echo "ROLLBACK FAILED: prod points at ${GOOD:7:12} but is not healthy on it"; exit 3
