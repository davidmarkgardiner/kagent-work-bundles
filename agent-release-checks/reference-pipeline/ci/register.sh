#!/usr/bin/env bash
# Record a candidate in the central registry (here: a Nexus raw repository).
# The status is derived from the eval report, never passed in: "passed" only
# when the report is for this exact release and digest, covers at least one
# agent, and every agent passed. Exits 0 when the release passed.
#   ci/register.sh SHA DIGEST EVAL_REPORT
set -euo pipefail
cd "$(dirname "$0")/.."
. ci/lib.sh
SHA="$1"; DIGEST="$2"; REPORT="$3"
ENTRY="$(mktemp)"; trap 'rm -f "$ENTRY"' EXIT
STATUS="$(python3 - "$REPORT" "$SHA" "$DIGEST" "$ENTRY" <<'PY'
import json, sys, datetime
report_file, sha, digest, out = sys.argv[1:]
try:
    rep = json.load(open(report_file))
except (OSError, ValueError):
    rep = {}
agents = rep.get("agents") or []
problems = []
if rep.get("release") != sha: problems.append("report is for another release")
if rep.get("digest") != digest: problems.append("report is for another artifact digest")
if not agents: problems.append("report covers no agents")
if not (rep.get("passed") is True and all(a.get("passed") is True for a in agents)): problems.append("an agent failed")
status = "failed" if problems else "passed"
json.dump({"release": sha, "artifact": f"agent-manifests@{digest}", "digest": digest, "commit": sha,
           "status": status, "problems": problems,
           "registered_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
           "agents": [{"agent": a.get("agent"), "eval_score": a.get("score"), "threshold": a.get("threshold"),
                       "passed": a.get("passed")} for a in agents]}, open(out, "w"), indent=2)
print(status)
PY
)"
reg_put "$ENTRY" "releases/$SHA/release.json" || die "could not write the registry entry"
[ -s "$REPORT" ] && reg_put "$REPORT" "releases/$SHA/eval-report.json"
echo "registered ${SHA:0:12} as $STATUS"
[ "$STATUS" = passed ]
