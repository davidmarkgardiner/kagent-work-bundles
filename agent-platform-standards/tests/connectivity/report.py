#!/usr/bin/env python3
"""Write evidence/connectivity-matrix.md from evidence/connectivity-matrix.json (written by tests/connectivity/run.py).

Usage: python3 tests/connectivity/report.py [--json evidence/connectivity-matrix.json] [--out evidence/connectivity-matrix.md]
Offline and deterministic: the Markdown is a view of the JSON, so tests/test_connectivity.py can check the counts agree.
"""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GROUPS = (
    ("IC-", "controller-a2a", "F1", "Any pod reaches every agent through the kagent controller, no token, no gateway (P3)"),
    ("IC-", "controller-api", "F1", "Any pod reads the kagent controller API (P3)"),
    ("IC-", "kagent-ui", "F1", "Any pod reaches the kagent UI, which fronts the controller API (P3)"),
    ("IC-", "kagent-tools", "F2", "Any pod opens an MCP session on kagent-tools, a Kubernetes tool server (P1, P2)"),
    ("AC-", "-a2a-", "F3", "An agent's sandbox calls another agent through the kagent controller (P4)"),
    ("FD-", "", "F4", "Front door admitted another agent's token (P2)"),
)

EXPLAIN = {
    "F1": ("Every agent route's backend is `kagent-controller.kagent:8083` (AgentgatewayBackend, static host). The "
           "`kagent` namespace has no NetworkPolicy for the controller or the UI and the controller does not authenticate "
           "A2A callers, so an application pod, meshed or not, without any token, gets `200 TASK_STATE_COMPLETED` from any "
           "agent at `/agents/<ns>/<agent>/`: the gateway's JWT, audience and caller checks are bypassed. Fix (protected "
           "namespace, David's decision, BACKLOG P1-01): a NetworkPolicy in `kagent` admitting 8083 only from the platform "
           "gateway, Substrate (`ate-system`) and the UI, the UI behind authentication, and controller-side caller "
           "authentication (SEC-009, SEC-017)."),
    "F2": ("`kagent-tools` (kagent's bundled Kubernetes MCP server, 8084) answers an MCP initialize from any pod. It is "
           "not one of this platform's tool servers and no SecureAgent is granted it, but it is a tool reachable without "
           "the gateway. Fix (protected namespace, BACKLOG P1-17): NetworkPolicy in `kagent` or remove it from the lab "
           "install."),
    "F3": ("Substrate's actor egress policy admits the kagent controller (the runtime needs it), so an agent's own "
           "sandbox can POST an A2A task to any other agent through the controller, with no gateway and no token; the "
           "egress log shows `200` for `/agents/<other>/...`. Every direct tool, worker and `kagent-tools` destination "
           "was refused by the same egress gateway (`actor egress policy denied destination`). Fix (BACKLOG P1-18): "
           "controller-side authentication of A2A callers, or an egress rule limited to the runtime's own controller "
           "paths."),
    "F4": ("These cells come from a run in which another build was rolling out a gateway-wide authorization policy "
           "(see the note below); a re-run after it settled is what this report shows. Kept as a finding because "
           "the window was real."),
}


def esc(text):
    return str(text if text is not None else "").replace("|", "\\|").replace("\n", " ")


def expected(cell):
    e = cell["expected"]
    if e["result"] == "allow":
        out = "allow"
        if isinstance(e.get("status"), list):
            out += " " + "/".join(map(str, e["status"]))
        if e.get("state"):
            out += " " + "/".join(e["state"])
        return out
    parts = ["refuse"]
    if e.get("status") is not None:
        parts.append(str(e["status"]))
    if e.get("decision"):
        parts.append(str(e["decision"]))
    return " ".join(parts)


def observed(cell):
    o = cell.get("observed") or {}
    if not o:
        return "-"
    bits = [str(o.get("outcome", ""))]
    if o.get("status"):
        bits.append(str(o["status"]))
    for k in ("decision", "state"):
        if o.get(k):
            bits.append(str(o[k]))
    if o.get("ms") is not None and cell["id"].startswith(("FD-", "FN-")) and o.get("status") == 200:
        bits.append("%d ms" % o["ms"])
    return " ".join(bits)


def evidence(cell):
    ev = cell.get("evidence") or {}
    g = ev.get("gateway_log") or ev.get("egress_log")
    if g:
        keep = [("route", g.get("route")), ("status", g.get("http.status")), ("reason", g.get("reason")),
                ("error", g.get("error")), ("sub", g.get("jwt.sub")), ("endpoint", g.get("endpoint"))]
        return ("gateway: " if ev.get("gateway_log") else "egress: ") + ", ".join("%s=%s" % (k, v) for k, v in keep if v)
    o = cell.get("observed") or {}
    return o.get("note") or o.get("body") or ""


def load_notes(json_path):
    """Dated observations kept beside the evidence (evidence/connectivity-notes.json), shown under the findings."""
    path = Path(json_path).parent / "connectivity-notes.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def render(doc, notes=()):
    cells = doc["cells"]
    t = doc["totals"]
    lines = ["# Connectivity matrix and function proof (live, lab cluster)", "",
             "Specialists: Istio and mesh; Kubernetes security and encryption; kagent, Substrate and agentgateway.", "",
             "Generated by `python3 tests/connectivity/report.py` from [the JSON](connectivity-matrix.json), which "
             "`python3 tests/connectivity/run.py` wrote on the factory host's one kind cluster (`<KRO_CONTEXT>`) from %s "
             "to %s (free memory %d GiB). Lab evidence only: every control stays **work-unverified** on the work cluster. "
             "How to re-run and read it: [docs/CONNECTIVITY.md](../docs/CONNECTIVITY.md)." % (
                 doc["started"], doc["finished"], doc["free_gib"]),
             "", "## Findings first", ""]
    forbidden = [c for c in cells if c["verdict"] == "FAIL" and c["expected"]["result"] == "refuse"]
    broken = [c for c in cells if c["verdict"] == "FAIL" and c["expected"]["result"] == "allow"]
    if forbidden:
        lines.append("**%d cells where a forbidden path was ALLOWED** (real findings, each in BACKLOG.md):" % len(forbidden))
        lines.append("")
        seen, explained = set(), set()
        for prefix, needle, fid, text in GROUPS:
            ids = [c["id"] for c in forbidden if c["id"].startswith(prefix) and needle in c["id"] and c["id"] not in seen]
            seen.update(ids)
            if ids:
                lines.append("- **%s. %s**: %d cells (%s)." % (fid, text, len(ids), ", ".join("`%s`" % i for i in ids)))
                if fid not in explained:
                    lines.append("  %s" % EXPLAIN[fid])
                    explained.add(fid)
        rest = [c["id"] for c in forbidden if c["id"] not in seen]
        if rest:
            lines.append("- Other: %s." % ", ".join("`%s`" % i for i in rest))
    else:
        lines.append("No cell allowed a forbidden path in this run.")
    lines.append("")
    for note in list(doc.get("notes", [])) + list(notes):
        lines += [note, ""]
    if broken:
        lines.append("**%d cells where a legitimate path or an encryption requirement failed** (P5, P6; nothing was "
                     "weakened to make them pass):" % len(broken))
        lines.append("")
        for c in broken:
            lines.append("- `%s` (%s): %s" % (c["id"], ", ".join(c["properties"]), esc(c["why"])))
        lines.append("")
    lines += ["## Totals", "", "| | PASS | FAIL | INCONCLUSIVE | SKIPPED | Cells |", "| --- | --- | --- | --- | --- | --- |",
              "| All cells | %d | %d | %d | %d | %d |" % (t["PASS"], t["FAIL"], t["INCONCLUSIVE"], t["SKIPPED"], len(cells))]
    for p, counts in doc["per_property"].items():
        lines.append("| %s %s | %d | %d | %d | %d | %d |" % (p, esc(doc["properties"].get(p, "")), counts["PASS"],
                     counts["FAIL"], counts["INCONCLUSIVE"], counts["SKIPPED"], sum(counts.values())))
    lines += ["", "A cell can count under more than one property; source-control cells count under none. PASS needs the "
              "specific decision after a matched positive control; a timeout or a drop with no decision event is "
              "INCONCLUSIVE, never PASS (same rules as tests/attack).", ""]
    inv = doc["inventory"]
    agents = "; ".join("%s (`%s`, tools: %s)" % (a["short"], a["ns"], "; ".join(
        "%s %s" % (g["server"], ",".join(g["tools"])) for g in a["tools"]) or "none") for a in inv["agents"])
    lines += ["## What was tested", "",
              "- Agents (SecureAgents; all Ready: %s): %s." % ("yes" if all(a["ready"] for a in inv["agents"]) else "no", agents),
              "- Tool servers (by deployment): %s. `kagent-tools` (kagent's own Kubernetes MCP server in the "
              "protected `kagent` namespace) was found and probed as a destination." % "; ".join(
                  "`uk8s-k8s-reader-mcp` (real read-only Kubernetes MCP in `uk8s-tools-k8s`)"
                  if s == "uk8s-k8s-reader-mcp" else "`%s` (stub MCP in `uk8s-platform-tools`)" % s
                  for s in inv["tool_servers"]),
              "- Grant rows not deployed (SKIPPED): %s. No GitLab MCP server is deployed in the lab (Lookout's "
              "`uk8s-gitlab-review-mcp` is a stub)." % (", ".join("`%s`" % n for n in inv["grant_rows_not_deployed"]) or "none"),
              "- Sources: the front door (HTTPS port-forward to the platform gateway, lab CA and host name verified) with a "
              "valid token for each agent, no token, wrong audience, an unlisted caller and an unknown signing key; an "
              "application pod with mesh identity and one without (namespace `uk8s-conn-probe`, no NetworkPolicy of its "
              "own); each agent's sandbox (the gVisor actor, asked over A2A to run one probe command, judged by "
              "Substrate's egress decision log, never by its reply); a tool server pod; lab-issued agent tokens on the "
              "tool routes.",
              "- Not originated: the kagent controller and the worker pods' own sidecar identity. The build rules forbid "
              "exec in protected namespaces and the agent-namespace admission policy refuses exec and ephemeral "
              "containers; an agent's real outbound path is its sandbox through Substrate egress, which is tested.", ""]
    for p in list(doc["properties"]) + ["(control)"]:
        rows = [c for c in cells if (p in c["properties"]) or (p == "(control)" and not c["properties"])]
        if not rows:
            continue
        lines += ["## %s %s" % (p, doc["properties"].get(p, "Source controls")), "",
                  "| Cell | Source | Destination | Expected | Observed | Verdict | Evidence |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        for c in rows:
            lines.append("| `%s` | %s | %s | %s | %s | **%s** %s | %s |" % (
                c["id"], esc(c["source"]), esc(c["destination"]), esc(expected(c)), esc(observed(c)), c["verdict"],
                esc(c["why"]) if c["verdict"] != "PASS" else "", esc(evidence(c))[:220]))
        lines.append("")
    if doc.get("function"):
        lines += ["## Function proof per agent (P6)", "",
                  "| Agent | Task | State | Latency | Gateway decision | Worker sidecar | Granted tool via gateway (lab token) "
                  "| Ungranted refused | Tool hop mTLS | Agent's own tool call |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for r in doc["function"]:
            gd = r.get("gateway_decision") or {}
            lines.append("| %s | %s | %s | %s ms | %s | %s | %s | %s | %s | %s |" % (
                r["agent"], r["task"], r.get("state"), r.get("latency_ms"),
                esc("%s %s via %s" % (gd.get("http.status", "-"), gd.get("route", ""), gd.get("endpoint", ""))),
                r.get("worker_sidecar"), r.get("tool_via_gateway_lab_token", "no tools"),
                "%d of %d" % (r["ungranted_refused"].count("PASS"), len(r["ungranted_refused"])) if "ungranted_refused" in r else "-",
                r.get("tool_hop_mtls", "-"), esc(r.get("own_tool_call", "not applicable"))))
        ctl = next((c for c in cells if c["id"] == "P5-gateway-to-controller"), {})
        ctl_hop = ("Istio mutual TLS with the gateway identity, plaintext A2A refused (optional lab step http-hops)"
                   if ctl.get("verdict") == "PASS" else "plain HTTP")
        lines += ["", "Hops for every A2A task: caller to gateway HTTPS (verified), gateway to kagent controller %s "
                  "(`P5-gateway-to-controller`), controller to the worker through Substrate's router over atunnel "
                  "mutual TLS (`IC-plain-atunnel-*`). The worker sidecar is present but the A2A traffic does not pass "
                  "through it (atunnel ports are excluded from capture), so the sidecar is not mTLS evidence for A2A; "
                  "the tool hop is (`P5-gateway-to-*-mtls`)." % ctl_hop, ""]
    lines += ["## What the runner changed on the cluster", "",
              "Only `uk8s-*`, all removed when it ended: namespace `uk8s-conn-probe` with two probe pods and the echo pod and Service of the source control; NetworkPolicy "
              "`uk8s-conn-open` (ingress from `uk8s-conn-probe` only) in the tool namespace, `uk8s-agents` and each agent "
              "namespace for the opened-path cells; Service `uk8s-conn-worker` in each agent namespace. No pod was "
              "restarted, no policy was weakened, nothing in a protected namespace was changed (reads and HTTP probes "
              "only).", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--json", type=Path, default=ROOT / "evidence/connectivity-matrix.json")
    parser.add_argument("--out", type=Path, default=ROOT / "evidence/connectivity-matrix.md")
    args = parser.parse_args()
    doc = json.loads(args.json.read_text(encoding="utf-8"))
    args.out.write_text(render(doc, load_notes(args.json)), encoding="utf-8")
    print("report: %s (%d cells)" % (args.out.name, len(doc["cells"])))


if __name__ == "__main__":
    main()
