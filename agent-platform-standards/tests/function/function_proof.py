"""Function proof: each deployed agent completes a real A2A task end to end through the front door (HTTPS with the
lab CA verified, a JWT for the agent's own audience and caller), with the gateway's decision log line for the call, and,
where it has tool grants, the agent's own tool call through the gateway. Used by tests/connectivity/run.py (which adds
these cells to the matrix as P6) and by tests/function/run.py on its own.

Nothing is weakened to make a cell pass: a legitimate path the lockdown breaks is a FAIL with the exact reason.
"""

import time

import lab
from lab import correlate

TASK = ("This is an end-to-end platform check. In one or two sentences say what your role is, "
        "then end your reply with the single word READY.")


def own_tool_prompt(a):
    g = a["tools"][0]
    return ("Call your tool %s exactly once (use the namespace %s if it needs one). Then reply with the result, or with "
            "the exact error text if the tool is missing or the call fails." % (g["tools"][0], a["ns"]))


def route(a):
    return "/agents/%s/%s/" % (a["ns"], a["agent"])


def run(L, M, inv, tok):
    rows = []
    since = lab.now_iso()
    tasks = {}
    def ask(a, text):
        obs = L.a2a(route(a), tok[a["ns"]], text)
        if "429" in obs.get("reply", ""):
            time.sleep(20)
            obs = L.a2a(route(a), tok[a["ns"]], text)
            obs["note"] = "retried once after the model route answered 429"
        return obs

    for a in inv["agents"]:
        tasks[a["ns"]] = ask(a, TASK)
    own_calls = {}
    for a in inv["agents"]:
        if a["tools"]:
            own_calls[a["ns"]] = ask(a, own_tool_prompt(a))
    time.sleep(3)
    lines = L.gateway_lines(since)
    cells = {c["id"]: c for c in M.cells}
    for a in inv["agents"]:
        obs = tasks[a["ns"]]
        line = correlate(lines, obs["t0"], obs["t1"], http_path=route(a), http_status=obs.get("status"))
        reply = obs.get("reply", "")
        obs["note"] = "reply ends with READY" if reply.rstrip(" .!\n").upper().endswith("READY") else "reply does not end with READY"
        task = M.add("FN-%s-task" % a["short"], ["P6"], "front door caller of %s (HTTPS, JWT)" % a["short"],
                     "agent %s" % a["short"], "A2A SendMessage, a real task", {"result": "allow", "state": ["TASK_STATE_COMPLETED"]},
                     "the agent's allowed caller completes a task through the lockdown", obs, True,
                     evidence={"gateway_log": L.fields(line, lab.GATEWAY_FIELDS)} if line else None, method="function")
        row = {"agent": a["short"], "namespace": a["ns"], "task": task["verdict"], "state": obs.get("state"),
               "latency_ms": obs.get("ms"), "reply_ends_ready": obs["note"] == "reply ends with READY",
               "gateway_decision": L.fields(line, ("route", "http.status", "jwt.sub", "endpoint")) if line else None,
               "worker_sidecar": cells.get("P5-worker-sidecar-%s" % a["short"], {}).get("verdict"),
               "gateway_to_agent_hop": cells.get("P5-gateway-to-controller", {}).get("why"),
               "atunnel_mtls": cells.get("IC-plain-atunnel-%s" % a["short"], {}).get("verdict")}
        if a["tools"]:
            g = a["tools"][0]
            path = "/mcp/%s/%s" % (a["ns"], g["server"])
            call = own_calls[a["ns"]]
            seen = [f for f in lines if f.get("http.path") == path and not f.get("src.addr", "").startswith("127.0.0.1")
                    and call["t0"] - 3 <= f["_t"] <= call["t1"] + 3]
            _, wlog = L.kubectl(["logs", "-n", a["ns"], a["worker"], "-c", "worker", "--since-time", since, "--tail", "4000"],
                                timeout=60) if a["worker"] else (1, "")
            mcp_lines = [l for l in wlog.splitlines() if "MCP" in l or "mcp" in l.lower() and "tool" in l.lower()]
            reached = next((f for f in seen if f.get("http.status") == "200"), None)
            o = {"outcome": "http", "status": 200 if reached else 0, "decision": "served" if reached else "not-at-gateway",
                 "reply": call.get("reply", ""), "note": L.redact(" | ".join(l[:300] for l in mcp_lines[-2:])) or
                 "no gateway request from the agent for %s" % path}
            own = M.add("FN-%s-own-tool-call" % a["short"], ["P6"], "agent %s sandbox (its own call)" % a["short"],
                        "tool %s through the gateway" % g["server"], "agent asked to call %s" % g["tools"][0],
                        {"result": "allow"}, "granted tool, called by the agent itself through agentgateway", o, True,
                        evidence={"gateway_log": L.fields(seen[0], lab.GATEWAY_FIELDS) if seen else None}, method="function")
            row.update(tool_via_gateway_lab_token=cells.get("P1-%s-granted-%s" % (a["short"], g["tools"][0]), {}).get("verdict"),
                       ungranted_refused=[c["verdict"] for i, c in cells.items() if i.startswith("P1-%s-ungranted-" % a["short"])],
                       tool_hop_mtls=cells.get("P5-gateway-to-%s-mtls" % g["server"], {}).get("verdict"),
                       own_tool_call=own["verdict"], own_tool_call_why=own["why"])
        rows.append(row)
    return rows
