"""Ask Prometheus/Mimir whether every agent on a cluster is healthy. For
pipelines with no route to the cluster. Standard library only.

  PROM_URL=https://... [PROM_TOKEN=...] [PROM_ORG_ID=...] ask_metrics.py --cluster NAME

Exits 0 only if the monitor completed a run recently and every agent passed.
Not a release gate: it says how the agents are now, not which release they
run. The release Job (flux/smoke) gates a release.
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request


def query(expr):
    url = os.environ["PROM_URL"].rstrip("/") + "/api/v1/query?" + urllib.parse.urlencode({"query": expr})
    req = urllib.request.Request(url)
    if os.environ.get("PROM_TOKEN"):
        req.add_header("Authorization", "Bearer " + os.environ["PROM_TOKEN"])
    if os.environ.get("PROM_ORG_ID"):
        req.add_header("X-Scope-OrgID", os.environ["PROM_ORG_ID"])
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["data"]["result"]


def verdict(last_run, agents, now, max_age):
    """(exit code, lines) from the two query results."""
    newest = max((float(s["value"][1]) for s in last_run), default=0)
    if now - newest > max_age:
        return 1, [f"no completed agent check run in the last {max_age} s: health unknown"]
    if not agents:
        return 1, ["the monitor runs but reports no agents"]
    lines, bad = [], 0
    for s in sorted(agents, key=lambda s: (s["metric"].get("agent_namespace", ""), s["metric"].get("agent", ""))):
        ok = float(s["value"][1]) == 1
        bad += not ok
        lines.append(f"{'PASS' if ok else 'FAIL'}  {s['metric'].get('agent_namespace')}/{s['metric'].get('agent')}")
    return int(bad > 0), lines + [f"summary: {len(agents) - bad}/{len(agents)} agents healthy"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cluster", default="", help="value of the cluster label; needed if several clusters report")
    ap.add_argument("--max-age", type=int, default=300, help="oldest acceptable check run, seconds")
    args = ap.parse_args()
    sel = f"{{cluster={json.dumps(args.cluster)}}}" if args.cluster else ""
    clusters = {s["metric"].get("cluster", "") for s in query(f"count by (cluster) (agent_checks_agents{sel})")}
    if len(clusters) > 1:
        sys.exit(f"several clusters report ({', '.join(sorted(clusters))}): pass --cluster")
    code, lines = verdict(query(f"agent_checks_last_run_timestamp_seconds{sel}"),
                          query(f"max by (agent_namespace, agent) (agent_healthy{sel})"), time.time(), args.max_age)
    print("\n".join(lines))
    sys.exit(code)


if __name__ == "__main__":
    main()
