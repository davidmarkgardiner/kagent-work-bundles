"""Always-on agent health monitor: the release smoke checks, on a timer, as
Prometheus metrics. Reuses smoke/agent_checks.py, so "healthy" means the same
thing at deploy time and at 3am. Standard library only.

Two timers, because only one of the checks costs model tokens:
  --interval       model config, agent status, pod, skills and tools (free
                   Kubernetes reads). Default 60 s.
  --ping-interval  a real question to each agent. Default 900 s.
An agent is also pinged straight away when it is new, when its spec or its
Deployment changed (a release, a kagent upgrade, a rotated model key), and on
every cycle while it is failing, so recovery shows within a cycle.

Metrics on :8080/metrics
  agent_healthy{agent_namespace,agent}            1 or 0
  agent_check_ok{agent_namespace,agent,check}     1 or 0 per check that ran;
                                                  checks stop at the first failure
  agent_ping_seconds{agent_namespace,agent}       last successful answer time
  agent_checks_agents                             agents looked at in the last run
  agent_checks_last_run_timestamp_seconds         last completed run, 0 before the first

Why an agent failed goes to the log as one JSON line (never into a label).
A run that cannot read the Kubernetes API does not count as completed: the
timestamp goes stale and the AgentMonitorStale alert fires, instead of every
agent being reported down.

With GITLAB_URL, GITLAB_PROJECT and GITLAB_TOKEN set, a failure that lasts
also becomes a GitLab ticket with a diagnosis: see incidents.py.
"""
import argparse
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "smoke"))   # repo layout; in the pod both files sit together
import agent_checks as ac  # noqa: E402
import incidents  # noqa: E402

CHECKS = (("model", "model"), ("agent_status", "status"), ("pod", "pod"),
          ("skills", "skills"), ("tools", "tools"), ("ping", "ping"))


class Monitor:
    def __init__(self, args):
        self.args = args
        self.state = {}      # "ns/name" -> {"seen", "pinged_at", "ping", "ms", "healthy"}
        self.rows = []
        self.last_run = 0

    def check(self, agent):
        ns, name = agent["metadata"]["namespace"], agent["metadata"]["name"]
        st = self.state.setdefault(f"{ns}/{name}", {"seen": None, "pinged_at": 0, "ping": None, "ms": None,
                                                    "healthy": None})
        dep = ac.agent_deployment(agent) or {"metadata": {}}
        seen = (agent["metadata"].get("uid"), agent["metadata"].get("generation"),
                dep["metadata"].get("uid"), dep["metadata"].get("generation"))
        due = (st["ping"] != "PASS" or seen != st["seen"]
               or time.time() - st["pinged_at"] >= self.args.ping_interval)
        row = ac.check_agent(agent, self.args.controller, self.args.timeout, do_ping=due)
        if row["ping"] != "SKIP":
            st.update(seen=seen, pinged_at=time.time(), ping=row["ping"], ms=row["ms"])
        elif row["error"]:
            st.update(ping=None, ms=None)       # ping again as soon as the status checks pass
        else:
            row.update(ping=st["ping"], ms=st["ms"])
        return row

    def run_once(self):
        agents = ac.list_agents(self.args)
        with ThreadPoolExecutor(max_workers=self.args.workers) as pool:
            rows = list(pool.map(self.check, agents))      # an API error ends the run here
        present = {r["agent"] for r in rows}
        for want in self.args.expect:
            ref = want if "/" in want else f"{self.args.expect_namespace}/{want}"
            if ref not in present:
                rows.append({"agent": ref, "model": "SKIP", "agent_status": "FAIL", "pod": "SKIP", "skills": "SKIP",
                             "tools": "SKIP", "ping": "SKIP", "ms": None, "error": "expected agent not found in the cluster"})
        for r in rows:
            st = self.state.setdefault(r["agent"], {"seen": None, "pinged_at": 0, "ping": None, "ms": None,
                                                    "healthy": None})
            healthy = not r["error"]
            if not healthy or st["healthy"] is not True:    # every failure, and each recovery
                failed = next((label for key, label in CHECKS if str(r[key]).startswith("FAIL")), None)
                log("agent_check", agent=r["agent"], healthy=healthy, failed_check=failed, error=r["error"])
            st["healthy"] = healthy
        self.state = {k: v for k, v in self.state.items() if k in {r["agent"] for r in rows}}
        self.rows, self.last_run = rows, time.time()

    def metrics(self):
        rows, last_run = self.rows, self.last_run
        healthy, checks, pings = [], [], []
        for r in rows:
            ns, _, name = r["agent"].partition("/")
            who = f'agent_namespace="{ns}",agent="{name}"'
            healthy.append(f"agent_healthy{{{who}}} {0 if r['error'] else 1}")
            for key, label in CHECKS:
                if str(r[key])[:4] in ("PASS", "FAIL"):
                    checks.append(f'agent_check_ok{{{who},check="{label}"}} {int(r[key][:4] == "PASS")}')
            if r["ping"] == "PASS" and r["ms"]:
                pings.append(f"agent_ping_seconds{{{who}}} {r['ms'] / 1000:.3f}")
        out = []
        for name, text, lines in (
                ("agent_healthy", "1 when every check passed for this agent", healthy),
                ("agent_check_ok", "Result of one check for one agent", checks),
                ("agent_ping_seconds", "Time the agent took to answer the last successful ping", pings),
                ("agent_checks_agents", "Agents looked at in the last completed run", [f"agent_checks_agents {len(rows)}"]),
                ("agent_checks_last_run_timestamp_seconds", "Unix time of the last completed run",
                 [f"agent_checks_last_run_timestamp_seconds {last_run:.0f}"])):
            out += [f"# HELP {name} {text}", f"# TYPE {name} gauge", *lines]
        return "\n".join(out) + "\n"


def log(event, **fields):
    print(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event, **fields}), flush=True)


def serve(monitor, port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = {"/metrics": monitor.metrics, "/healthz": lambda: "ok\n"}.get(self.path)
            self.send_response(200 if body else 404)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.end_headers()
            self.wfile.write((body() if body else "not found\n").encode())

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selector", default="", help="only Agents with these labels (default: every Agent in the cluster)")
    ap.add_argument("--expect", default=os.environ.get("EXPECT_AGENTS", ""),
                    help="comma-separated agents that must exist, NAME or NS/NAME")
    ap.add_argument("--expect-namespace", default="kagent", help="namespace for --expect names given without one")
    ap.add_argument("--controller", default=os.environ.get("KAGENT_CONTROLLER", "http://kagent-controller.kagent.svc:8083"))
    ap.add_argument("--interval", type=int, default=60)
    ap.add_argument("--ping-interval", type=int, default=900)
    ap.add_argument("--timeout", type=int, default=90, help="seconds per ping")
    ap.add_argument("--workers", type=int, default=4, help="agents checked at the same time")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--ticket-after", type=int, default=300, help="seconds an agent must fail before a ticket is opened")
    args = ap.parse_args()
    args.agent = []
    args.expect = [e.strip() for e in args.expect.split(",") if e.strip()]

    monitor = Monitor(args)
    serve(monitor, args.port)
    tickets = incidents.from_env(log, args.controller, args.ticket_after)
    log("started", interval=args.interval, ping_interval=args.ping_interval, expect=args.expect, tickets=bool(tickets))
    while True:
        start = time.monotonic()
        try:
            monitor.run_once()
        except Exception as e:      # Kubernetes API trouble or a bug: keep serving, the timestamp goes stale
            log("run_failed", error=f"{type(e).__name__}: {e}")
        else:
            if tickets and monitor.rows:
                try:
                    tickets.update(monitor.rows)
                except Exception as e:      # GitLab trouble must not stop the checks; tried again next run
                    log("ticket_error", error=f"{type(e).__name__}: {e}")
        time.sleep(max(1, args.interval - (time.monotonic() - start)))


if __name__ == "__main__":
    main()
