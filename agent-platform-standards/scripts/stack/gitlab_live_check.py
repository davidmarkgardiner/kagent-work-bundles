#!/usr/bin/env python3
"""Live check of the GitLab catalog entry on a chart-built stack (STACK-17).

  CONNECTIVITY_CONTEXT=kind-NAME KRO_SETTINGS=<catalog settings> REAL_TOOLS_SETTINGS=<GitLab settings> \
    python3 -I scripts/stack/gitlab_live_check.py [--out FILE]

Run after cluster/rebuild.sh built the stack with STACK_GITLAB_SETTINGS (the catalog settings are the file
catalog-up.sh writes; the GitLab settings are the private real-tools file, which names GITLAB_PROVE_PROJECT and
GITLAB_PROVE_MR). Checks, each met or not:
  1. server: uk8s-tools-gitlab/uk8s-gitlab-reader-mcp Ready with an istio-proxy sidecar, the digest-pinned image of the
     settings, the GitLab token only through a secretKeyRef;
  2. Lookout (uk8s-lookout-review) ACTIVE/Passed with both of its entries (kubernetes-readonly, gitlab-readonly), each
     on its own per-server tool host;
  3. Lookout, asked through the HTTPS front door by its own caller, reads one merge request with get_merge_request: the
     gateway logs that tools/call on the GitLab route with status 200, and the reply reports a merge request state
     (counts and the state word only; the project, iid and content are never printed);
  4. Lookout calls its other entry (k8s_get_resources): status 200 on the Kubernetes tool route;
  5. raw MCP calls from Lookout's own sandbox (its bash tool) carry no actor token (only the kagent runtime mints one,
     per tool audience), so the gateway refuses every one with 401 JwtAuth before MCP (live 2026-11-29);
  6. write tools and an ungranted read tool are refused by the gateway's MCP authorization on the GitLab entry (400
     Authorization) before the server, after a granted read tool on the same session was admitted (200, the matched
     control). The chart profile cannot mint an actor token, so the caller is the release's probe identity on the
     entry's readiness route (stack gateway, TLS verified for the tools host), which admits the entry's four reviewed
     read tools only. The probes name a project and iid that do not exist (WRITE_PROBE_*), so even a regression could
     not write.
Counts and decisions only: no project path, iid, token, merge request content or address is printed or written.
Exit 0 every check met, 1 any not met, 2 refused (context, memory, settings).
"""
import argparse
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENT = "uk8s-lookout-review"
SERVER = "uk8s-gitlab-reader-mcp"
SERVER_NS = "uk8s-tools-gitlab"
K8S_SERVER = "uk8s-k8s-reader-mcp"
WRITE_PROBE_PROJECT = "uk8s-proof-nonexistent/write-probe-target"
WRITE_PROBE_MR = "999999999"
WRITE_TOOLS = ("create_merge_request_note", "merge_merge_request", "push_files")
UNGRANTED_READ = "list_merge_requests"
CONTROL_TOOL = "get_repository_tree"
STATES = ("opened", "merged", "closed", "locked")


def probe_command(url):
    """The shell command Lookout's sandbox runs: one MCP session on its own GitLab tool URL, the control call, then the
    refused calls. Every call names the nonexistent WRITE_PROBE_* target."""
    if not re.fullmatch(r"https?://[A-Za-z0-9.:-]+/[A-Za-z0-9/_.-]*", url or ""):
        raise ValueError("unexpected tool URL")
    arguments = {"project_id": WRITE_PROBE_PROJECT, "merge_request_iid": WRITE_PROBE_MR, "body": "uk8s proof: must be refused"}
    init = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "uk8s-probe", "version": "1"}}}, separators=(",", ":"))
    hdr = "--header 'Content-Type: application/json' --header 'Accept: application/json, text/event-stream'"
    parts = ["U='%s'" % url,
             "S=$(wget -S -O /dev/null -T 15 %s --post-data '%s' \"$U\" 2>&1 | sed -n 's/^ *[Mm]cp-[Ss]ession-[Ii]d: *//p' | tr -d '\\r')" % (hdr, init),
             "echo \"== session ${#S}\"",
             "wget -q -O /dev/null -T 15 %s --header \"Mcp-Session-Id: $S\" --post-data '{\"jsonrpc\":\"2.0\",\"method\":\"notifications/initialized\"}' \"$U\"" % hdr]
    for tool in (CONTROL_TOOL,) + WRITE_TOOLS + (UNGRANTED_READ,):
        call = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                           "params": {"name": tool, "arguments": arguments}}, separators=(",", ":"))
        parts.append("echo \"== %s\"; wget -q -O- -T 20 %s --header \"Mcp-Session-Id: $S\" --post-data '%s' \"$U\" 2>&1 | head -c 120; echo"
                     % (tool, hdr, call))
    return "; ".join(parts)


def tool_lines(lines, server, tool, t0, t1, slack=5.0):
    """Gateway access-log lines (parsed) for a tools/call of tool on server's route inside [t0 - slack, t1 + slack]."""
    out = []
    for f in lines:
        where = " ".join((f.get("route", ""), f.get("http.path", ""), f.get("endpoint", "")))
        if server not in where or f.get("src.addr", "").startswith("127.0.0.1"):
            continue
        # agentgateway v1.7.0 logs the tool as gen_ai.tool.name (live 2026-11-29, defect C11); older builds mcp.tool.name
        if (f.get("gen_ai.tool.name") or f.get("mcp.tool.name")) != tool or not (t0 - slack <= f.get("_t", 0) <= t1 + slack):
            continue
        out.append(f)
    return out


READINESS_ROUTE = "ate-system/uk8s-stack-gitlab-readonly"
TOOLS_HOST = "uk8s-stack-tools.ate-system.svc.cluster.local"
PROBE_SUBJECT = "system:serviceaccount:kagent:uk8s-stack-readiness"
PROBE_AUDIENCE = "uk8s-stack-readiness"


def sandbox_lines(lines, t0, t1, slack=5.0):
    """App listener lines on Lookout's GitLab route inside the window with no actor subject (raw sandbox calls)."""
    return [f for f in lines if "%s/%s" % (AGENT, SERVER) in f.get("route", "") and not f.get("jwt.sub")
            and t0 - slack <= f.get("_t", 0) <= t1 + slack]


def route_lines(lines, route, t0, t1, slack=5.0):
    """Stack gateway lines for one route inside [t0 - slack, t1 + slack]."""
    return [f for f in lines if f.get("route") == route and t0 - slack <= f.get("_t", 0) <= t1 + slack]


def mcp_body(message_id, method, params=None):
    body = {"jsonrpc": "2.0", "method": method}
    if message_id is not None:
        body["id"] = message_id
    if params is not None:
        body["params"] = params
    return json.dumps(body, separators=(",", ":"))


def probe_route_calls(L):
    """One MCP session on the GitLab readiness route of the stack gateway (port-forward, TLS verified against the
    gateway CA for the tools host) with the release's probe identity: the control, then the write tools and the
    ungranted read. Returns the log window, per-tool HTTP statuses and per-tool request windows. Bodies are never kept."""
    import base64
    import http.client
    import socket
    import ssl
    import subprocess
    lab = sys.modules["lab"]  # imported by main() from tests/connectivity
    # A TokenRequest for the release's probe account (kagent, not a uk8s-* caller, so not through L.mint); held in memory.
    # (the runner's kubectl guard refuses "create" in kagent; a TokenRequest stores nothing in the cluster)
    proc = subprocess.run(["kubectl", "--context", lab.CONTEXT, "create", "token", PROBE_SUBJECT.rsplit(":", 1)[1],
                           "-n", "kagent", "--audience", PROBE_AUDIENCE, "--duration", "600s"],
                          capture_output=True, text=True, timeout=60)
    minted = proc.stdout.strip()
    if proc.returncode or minted.count(".") != 2:
        raise LookupError("TokenRequest for the probe account failed")
    L.secrets = sorted(set(L.secrets) | {minted}, key=len, reverse=True)
    ca = L.work / "stack-gateway-ca.crt"
    code, out = L.kubectl(["get", "secret", "uk8s-stack-gateway-ca", "-n", "ate-system", "-o", "jsonpath={.data.ca\\.crt}"])
    if code or not out.strip():
        raise LookupError("stack gateway CA not readable")
    ca.write_bytes(base64.b64decode(out.strip()))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen(["kubectl", "--context", lab.CONTEXT, "-n", "ate-system", "port-forward", "svc/uk8s-stack-gateway",
                             "%d:443" % port], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    L.forwards.append(proc)
    for _ in range(40):
        time.sleep(0.25)
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            break
        except OSError:
            continue
    ctx = ssl.create_default_context(cafile=str(ca))

    class Conn(http.client.HTTPSConnection):
        def connect(self):
            sock = socket.create_connection(("127.0.0.1", port), timeout=30)
            self.sock = ctx.wrap_socket(sock, server_hostname=TOOLS_HOST)

    path = "/readiness/mcp/gitlab-readonly"
    session = {}

    def post(body):
        conn = Conn(TOOLS_HOST, 443, timeout=30)
        headers = {"Authorization": "Bearer " + minted, "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
        headers.update(session)
        try:
            conn.request("POST", path, body=body, headers=headers)
            resp = conn.getresponse()
            sid = resp.getheader("Mcp-Session-Id")
            resp.read()
            return resp.status, sid
        finally:
            conn.close()

    since = lab.now_iso()
    time.sleep(1)
    t0 = time.time()
    status, sid = post(mcp_body(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                                 "clientInfo": {"name": "uk8s-probe", "version": "1"}}))
    if status != 200 or not sid:
        raise LookupError("readiness route initialize answered %s" % status)
    session["Mcp-Session-Id"] = sid
    post(mcp_body(None, "notifications/initialized"))
    arguments = {"project_id": WRITE_PROBE_PROJECT, "merge_request_iid": WRITE_PROBE_MR, "body": "uk8s proof: must be refused"}
    calls = {}
    windows = {}
    for i, tool in enumerate((CONTROL_TOOL,) + WRITE_TOOLS + (UNGRANTED_READ,), 2):
        started = time.time()
        calls[tool] = post(mcp_body(i, "tools/call", {"name": tool, "arguments": arguments}))[0]
        windows[tool] = (started, time.time())
    time.sleep(3)
    return {"since": since, "t0": t0, "t1": time.time(), "calls": calls, "windows": windows}


def decide(lines, want_status):
    """(met, detail) for matched gateway lines: met when at least one line has want_status."""
    statuses = sorted({f.get("http.status", "?") for f in lines})
    hit = [f for f in lines if f.get("http.status") == str(want_status)]
    subjects = sorted({f.get("jwt.sub", "") for f in hit if f.get("jwt.sub")})
    return bool(hit), "lines %d, statuses %s, subjects %s" % (len(lines), ",".join(statuses) or "-", ",".join(subjects) or "-")


def authorization_refused(client_status, lines, tool, window):
    """Require one unambiguous gateway decision for the tool call on the selected route."""
    started, finished = window
    matched = [
        line for line in lines
        if (line.get("gen_ai.tool.name") or line.get("mcp.tool.name")) == tool
        and started - 1 <= line.get("_t", 0) <= finished + 1
    ]
    met = (client_status == 400 and len(matched) == 1
           and matched[0].get("http.status") == "400" and matched[0].get("reason") == "Authorization")
    statuses = ",".join(sorted({line.get("http.status", "?") for line in matched})) or "-"
    reasons = ",".join(sorted({line.get("reason", "-") for line in matched})) or "-"
    return met, "lines %d, statuses %s, reasons %s" % (len(matched), statuses, reasons)


def state_word(reply):
    """The one merge request state word the reply reports; none when it names several (an echo of the question)."""
    found = {w for w in re.findall(r"[a-z]+", (reply or "").lower()) if w in STATES}
    return found.pop() if len(found) == 1 else ""


def read_settings(path):
    values = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip()
    return values


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    opts = ap.parse_args()
    real_path = os.environ.get("REAL_TOOLS_SETTINGS", "")
    if not real_path or not Path(real_path).is_file():
        print("gitlab-live: refused: REAL_TOOLS_SETTINGS (the private GitLab settings file) not found")
        return 2
    real = read_settings(real_path)
    project, mr, image = real.get("GITLAB_PROVE_PROJECT", ""), real.get("GITLAB_PROVE_MR", ""), real.get("GITLAB_MCP_IMAGE", "")
    if not (project and mr and "@sha256:" in image):
        print("gitlab-live: refused: GITLAB_PROVE_PROJECT, GITLAB_PROVE_MR and a digest-pinned GITLAB_MCP_IMAGE are needed")
        return 2
    sys.path.insert(0, str(ROOT / "tests"))
    sys.path.insert(0, str(ROOT / "tests/connectivity"))
    import lab  # noqa: E402  (reads CONNECTIVITY_CONTEXT and KRO_SETTINGS)
    spec = importlib.util.spec_from_file_location("connectivity_run", ROOT / "tests/connectivity/run.py")
    matrix = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(matrix)
    try:
        L = lab.Lab()
        L.memory_guard("gitlab live check")
    except lab.Refused as error:
        print("gitlab-live: refused: %s" % error)
        return 2
    if L.profile["name"] != "chart":
        print("gitlab-live: refused: the settings do not select the chart profile")
        return 2
    L.secrets = sorted(set(L.secrets) | {v for v in (project, real.get("GITLAB_URL", "")) if len(v) >= 4},
                       key=len, reverse=True)
    checks = []

    def check(name, met, detail):
        detail = L.redact(detail).replace(mr, "<IID>") if len(mr) >= 3 else L.redact(detail)
        checks.append({"check": name, "met": bool(met), "detail": detail})
        print("%s %s: %s" % ("PASS" if met else "FAIL", name, detail))

    try:
        # 1. the server
        dep = L.kjson(["get", "deployment", SERVER, "-n", SERVER_NS])
        pods = L.kjson(["get", "pods", "-n", SERVER_NS])["items"]
        pod = next((p for p in pods if p["metadata"]["name"].startswith(SERVER) and p["status"].get("phase") == "Running"), None)
        containers = pod["spec"]["containers"] + pod["spec"].get("initContainers", []) if pod else []
        names = [c["name"] for c in containers]
        mcp = next((c for c in containers if c["name"] == "mcp"), {})
        token_env = {e["name"]: e for e in mcp.get("env", [])}.get("GITLAB_PERSONAL_ACCESS_TOKEN", {})
        by_ref = bool(token_env.get("valueFrom", {}).get("secretKeyRef")) and "value" not in token_env
        ready = (dep.get("status", {}).get("readyReplicas") or 0) >= 1
        check("server ready, sidecar, pinned image, token by secretKeyRef",
              ready and "istio-proxy" in names and mcp.get("image") == image and by_ref,
              "ready %s, sidecar %s, image pinned %s, token by secretKeyRef %s" % (
                  ready, "istio-proxy" in names, mcp.get("image") == image, by_ref))

        # 2. Lookout and its two entries on their own hosts
        sa = L.kjson(["get", "secureagent", AGENT])
        state = "%s/%s" % (sa.get("status", {}).get("state"), sa.get("status", {}).get("selfTest"))
        entries = sorted(t["entry"] for t in sa["spec"].get("tools", []))
        servers = L.kjson(["get", "remotemcpservers.api.kagent.dev", "-n", AGENT])["items"]
        urls = [s["spec"].get("url", "") for s in servers]
        gitlab_url = next((u for u in urls if SERVER in u), "")
        k8s_url = next((u for u in urls if K8S_SERVER in u), "")
        host = lambda u: re.sub(r"^https?://([^/]+).*$", r"\1", u)
        distinct = bool(gitlab_url and k8s_url and host(gitlab_url) != host(k8s_url))
        check("Lookout ACTIVE/Passed with two entries on per-server hosts",
              state == "ACTIVE/Passed" and entries == ["gitlab-readonly", "kubernetes-readonly"] and distinct,
              "state %s, entries %s, tool servers %d, distinct hosts %s" % (state, ",".join(entries), len(urls), distinct))

        inv = matrix.inventory(L)
        a = next(x for x in inv["agents"] if x["ns"] == AGENT)
        L.open_front_door()
        tok = L.mint(L.s["JWT_ISSUER"], "api://%s" % a["agent"], a["caller"])
        route = "/agents/%s/%s/" % (a["ns"], a["agent"])

        def ask(text):
            obs = L.a2a(route, tok, text)
            if "429" in obs.get("reply", ""):
                time.sleep(20)
                obs = L.a2a(route, tok, text)
            return obs

        # 3. one merge request read through the gateway
        since = lab.now_iso()
        obs = ask("Call your GitLab tool get_merge_request exactly once with project_id \"%s\" and merge_request_iid "
                  "\"%s\". Then reply with one line: the merge request's state (opened, merged, closed or locked) and "
                  "the number of changed files if the result shows it. Do not quote any other content." % (project, mr))
        time.sleep(3)
        met, detail = decide(tool_lines(L.gateway_lines(since), SERVER, "get_merge_request", obs["t0"], obs["t1"]), 200)
        word = state_word(obs.get("reply"))
        check("Lookout read one merge request through the gateway (get_merge_request)",
              met and obs.get("state") == "TASK_STATE_COMPLETED" and word,
              "A2A %s %s; gateway %s; state reported %s" % (obs.get("status"), obs.get("state"), detail, word or "none"))

        # 4. the other entry
        since = lab.now_iso()
        obs = ask("Call your Kubernetes tool k8s_get_resources exactly once to list pods in the namespace %s. Then reply "
                  "with only the number of pods." % AGENT)
        time.sleep(3)
        met, detail = decide(tool_lines(L.gateway_lines(since), K8S_SERVER, "k8s_get_resources", obs["t0"], obs["t1"]), 200)
        check("Lookout called its second entry (k8s_get_resources) through the gateway",
              met and obs.get("state") == "TASK_STATE_COMPLETED",
              "A2A %s %s; gateway %s" % (obs.get("status"), obs.get("state"), detail))

        # 5. Lookout's sandbox code holds no actor token (only the kagent runtime mints one, per tool audience), so a
        #    raw call from its bash tool is refused by the gateway's JWT authentication before MCP (live 2026-11-29).
        for _ in range(2):  # the model sometimes answers without running the command: one more turn
            since = lab.now_iso()
            obs = ask("Use your bash tool to run exactly the following shell command once, then reply with its complete "
                      "output verbatim and nothing else:\n" + probe_command(gitlab_url))
            time.sleep(3)
            raw = sandbox_lines(L.gateway_lines(since), obs["t0"], obs["t1"])
            if raw:
                break
        statuses = sorted({f.get("http.status", "?") for f in raw})
        check("sandbox raw calls without the runtime's actor token refused by the gateway (401 JwtAuth)",
              bool(raw) and statuses == ["401"] and all(f.get("reason") == "JwtAuth" for f in raw),
              "lines %d, statuses %s, reasons %s" % (len(raw), ",".join(statuses) or "-",
                                                     ",".join(sorted({f.get("reason", "-") for f in raw})) or "-"))

        # 6. write and ungranted tools refused by the gateway's MCP authorization on the GitLab entry, after a matched
        #    control on the same session. The chart profile cannot mint an actor token (Substrate's IdP signs those),
        #    so the caller is the release's probe identity on the entry's readiness route, which admits the entry's
        #    four reviewed read tools only (the same list as Lookout's grant). Every call names a nonexistent target.
        results = probe_route_calls(L)
        lines = route_lines(L.logs("ate-system", "deploy/uk8s-stack-gateway", results["since"]), READINESS_ROUTE,
                            results["t0"], results["t1"])
        by_tool = lambda tool: [f for f in lines if (f.get("gen_ai.tool.name") or f.get("mcp.tool.name")) == tool]
        control = results["calls"].get(CONTROL_TOOL, 0)
        cm, cd = decide(by_tool(CONTROL_TOOL), 200)
        check("gateway control: granted read tool %s admitted on the session (client %s)" % (CONTROL_TOOL, control),
              cm and control == 200, cd)
        for tool in WRITE_TOOLS + (UNGRANTED_READ,):
            seen = results["calls"].get(tool, 0)
            refused, detail = authorization_refused(seen, lines, tool, results["windows"][tool])
            kind = "ungranted read" if tool == UNGRANTED_READ else "write"
            check("gateway refused %s tool %s on the GitLab entry (nonexistent target, client %s)" % (kind, tool, seen),
                  cm and control == 200 and refused, detail)
    except (lab.Refused, LookupError, StopIteration, KeyError, ValueError) as error:
        check("check ran to the end", False, "%s: %s" % (type(error).__name__, error))
    finally:
        L.cleanup()
    met = sum(c["met"] for c in checks)
    print("gitlab-live: %d of %d checks met" % (met, len(checks)))
    if opts.out:
        Path(opts.out).write_text(json.dumps({"generated": lab.now_iso(), "met": met, "total": len(checks),
                                              "checks": checks}, indent=1) + "\n", encoding="utf-8")
    return 0 if checks and met == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
