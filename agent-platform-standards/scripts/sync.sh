#!/usr/bin/env bash
# Keep the generated docs and map in step with the code (David, 27 Nov 2026: update in sync, in real time).
#   scripts/sync.sh           regenerate the committed generated files: the agent map (JSON, page), the live map of the
#                             stub and the connection graph (JSON, page). Screenshots need Chromium and are not touched.
#   scripts/sync.sh --check   exit 1 if any committed generated file is stale; changes nothing (CI and the pre-commit hook use this)
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
mode="${1:-write}"
# Generate at the same depth as docs/agent-map so the relative links in the page match the committed copy.
mkdir -p build; tmp="build/sync-$$"; trap 'rm -rf "$tmp"' EXIT
python3 tools/agent-map/agent_map.py examples/gitops --out "$tmp" >/dev/null
# The documented commands of docs/agent-map/live/README.md and docs/agent-map/graph/README.md. The live map exits 1
# because the stub differs from the example on purpose.
python3 tools/agent-map/live_map.py --context '<CLUSTER_CONTEXT>' --gitops examples/gitops --out "$tmp/live" \
  --kubectl tests/fixtures/agent-map/live/kubectl --collected-at 2026-11-27T00:00:00Z >/dev/null || [ $? = 1 ]
python3 tools/agent-map/graph.py examples/gitops --out "$tmp/graph" --live "$tmp/live/live-map.json" \
  --traffic tests/fixtures/agent-map/live/traffic-sample.json
generated="agent-map.json index.html live/live-map.json live/live.html graph/graph.json graph/graph.html"
stale=0
for f in $generated; do
  if ! cmp -s "docs/agent-map/$f" "$tmp/$f"; then stale=1; echo "stale: docs/agent-map/$f"; fi
done
if [ "$mode" = "--check" ]; then
  [ "$stale" = 0 ] && echo "sync: OK, generated files match the code" || { echo "sync: run scripts/sync.sh and commit the result"; exit 1; }
else
  for f in $generated; do cp "$tmp/$f" "docs/agent-map/$f"; done
  if [ "$stale" = 0 ]; then
    echo "sync: already in step"
  else
    echo "sync: regenerated docs/agent-map; refresh the live and graph screenshots with tools/agent-map/screenshot.py"
  fi
fi
