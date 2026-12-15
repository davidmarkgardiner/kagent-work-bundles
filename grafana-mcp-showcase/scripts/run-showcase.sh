#!/usr/bin/env bash
# Run every prompt in prompts/showcase-prompts.json against the agent and save receipts.
# Usage: scripts/run-showcase.sh --base A2A_BASE [--protocol 0x|1x] [--agent NAME] [--only ID]
#   kagent 0.x/0.9: --protocol 0x --base http://127.0.0.1:8083/api/a2a/kagent
#   kagent 1.x:     --protocol 1x --base http://127.0.0.1:8083/agents/kagent
# (port-forward first: kubectl -n kagent port-forward svc/kagent-controller 8083:8083)
# One call per prompt, no retries. Output: evidence/agent/<id>.{json,md} and evidence/agent/SUMMARY.md
set -euo pipefail
BASE="" PROTO="0x" AGENT="grafana-showcase-agent" ONLY="" GAP=5
while [[ $# -gt 0 ]]; do
  case "$1" in
    --base) BASE="${2:?}"; shift 2 ;;
    --protocol) PROTO="${2:?}"; shift 2 ;;
    --agent) AGENT="${2:?}"; shift 2 ;;
    --only) ONLY="${2:?}"; shift 2 ;;
    -h|--help) sed -n 2,8p "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 1 ;;
  esac
done
[[ -n "$BASE" ]] || { echo "missing --base" >&2; exit 1; }
HERE="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$HERE/evidence/agent"; mkdir -p "$OUT"
n=$(jq length "$HERE/prompts/showcase-prompts.json"); pass=0; ran=0
for i in $(seq 0 $((n - 1))); do
  id=$(jq -r ".[$i].id" "$HERE/prompts/showcase-prompts.json")
  [[ -z "$ONLY" || "$ONLY" == "$id" ]] || continue
  text=$(jq -r ".[$i].prompt" "$HERE/prompts/showcase-prompts.json")
  ran=$((ran + 1))
  if line=$(python3 "$HERE/scripts/ask_agent.py" --protocol "$PROTO" --base "$BASE" --agent "$AGENT" --out "$OUT/$id" --text "$text"); then
    pass=$((pass + 1)); echo "PASS $id $line"
  else
    echo "FAIL $id $line"
  fi
  sleep "$GAP"
done
{
  echo "# Agent showcase run"; echo; echo "- agent: \`$AGENT\`  "; echo "- protocol: \`$PROTO\`  "
  echo "- completed: $pass of $ran  "; echo "- when: $(date -u +%FT%TZ)"; echo
  echo "| Prompt | State | Seconds | MCP tools called |"; echo "|---|---|---|---|"
  for f in "$OUT"/*.md; do
    [[ "$(basename "$f")" == SUMMARY.md ]] && continue
    st=$(sed -n 's/^- state: `\(.*\)`.*/\1/p' "$f"); secs=$(sed -n 's/^- wall time: \(.*\)s.*/\1/p' "$f")
    tools=$(sed -n 's/^- MCP tool calls ([0-9]*): //p' "$f")
    echo "| [$(basename "$f" .md)]($(basename "$f")) | $st | $secs | $tools |"
  done
} > "$OUT/SUMMARY.md"
echo "completed $pass of $ran; summary: $OUT/SUMMARY.md"
[[ $pass == "$ran" ]]
