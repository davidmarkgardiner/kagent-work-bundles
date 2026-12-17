#!/usr/bin/env bash
# Eval stage: pull the candidate by digest (the exact bytes that would ship),
# run its agents in a fresh namespace on the eval cluster, ask the golden
# questions in release/evals, and write a report bound to that digest.
#   ci/eval.sh SHA DIGEST REPORT_FILE        exit 1 if any agent scores too low
set -euo pipefail
cd "$(dirname "$0")/.."
. ci/lib.sh
SHA="$1"; DIGEST="$2"; REPORT="$3"
k() { kubectl --context "$EVAL_CTX" "$@"; }

ci/eval-cluster.sh

NS="eval-${SHA:0:12}-$(printf %04x $((RANDOM)))"
WORK="$(mktemp -d)"; PF=""
cleanup() {   # every exit path: stop the port-forward, drop this run's namespace
  if [ -n "$PF" ]; then kill "$PF" 2>/dev/null || true; fi
  k delete namespace "$NS" --wait=false >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

flux pull artifact "$OCI@$DIGEST" --output "$WORK" --creds "$CREDS" >/dev/null
render "$WORK/agents/overlays/preprod" cluster/preprod/cluster-vars.yaml > "$WORK/rendered.yaml"
# Same objects, moved into this run's namespace.
python3 - "$NS" "$WORK/rendered.yaml" > "$WORK/eval.yaml" <<'PY'
import sys, yaml
docs = [d for d in yaml.safe_load_all(open(sys.argv[2])) if d]
for d in docs:
    d["metadata"]["namespace"] = sys.argv[1]
if not docs:
    sys.exit("eval: the release renders no objects")
print(yaml.safe_dump_all(docs, sort_keys=False))
PY
AGENTS="$(python3 -c '
import sys, yaml
print(",".join(d["metadata"]["name"] for d in yaml.safe_load_all(open(sys.argv[1])) if d and d["kind"] == "ReleasedAgent"))' "$WORK/rendered.yaml")"

k create namespace "$NS" >/dev/null
k apply -f "$WORK/eval.yaml" >/dev/null
k -n "$NS" wait releasedagents --all --for=jsonpath='{.status.state}'=ACTIVE --timeout=300s >/dev/null

# Own port, owned process, bounded wait: never talk to someone else's controller.
PORT="$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')"
k -n kagent port-forward svc/kagent-controller "$PORT:8083" >/dev/null 2>&1 & PF=$!
for _ in $(seq 1 30); do
  kill -0 "$PF" 2>/dev/null || die "eval: port-forward to the eval controller exited"
  curl -s --max-time 2 -o /dev/null "localhost:$PORT/api/agents" && break
  sleep 1
done
curl -s --max-time 5 -o /dev/null "localhost:$PORT/api/agents" || die "eval: controller not reachable on port $PORT"

RELEASE="$SHA" DIGEST="$DIGEST" python3 ci/eval.py --suite "$WORK/evals" --agents "$AGENTS" \
  --namespace "$NS" --controller "http://localhost:$PORT" --report "$REPORT"
