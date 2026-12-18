"""Release smoke test for kagent agents: model config, skills, tools and a live
call, for every agent a release ships. No per-agent setup needed.

For each Agent it checks, in order:
  model   the ModelConfig exists and kagent accepted it
  agent   the Agent is Accepted and Ready, for its current spec
  pod     the agent's Deployment has finished rolling out (no old replica left)
  skills  every skill init container in the running pod finished successfully
  tools   every tool server the agent uses is accepted, and every tool the agent
          names is one the server actually discovered; sub-agents are Ready
  ping    an A2A message gets a completed, non-empty answer from the model.
          Exact answers only where the agent opts in (annotations below).

Which agents:
  --selector LABELS   Agents carrying these labels (Flux adds
                      kustomize.toolkit.fluxcd.io/name=<kustomization>)
  --agent NS/NAME     repeatable
  --all               every Agent in the cluster
  --expect A,B        agents that must be present (default $EXPECT_AGENTS);
                      a missing one fails the run

Per-agent tuning, as annotations on the Agent (all optional):
  release-checks/ping-question   what to send (default: "Reply with the single word PONG.")
  release-checks/ping-expect     exact answer required, e.g. PONG
                                 (case, spaces, quotes, end punctuation ignored)

Runs in the cluster as a Job (in-cluster API, controller Service) or from a
laptop (kubectl, and a port-forwarded --controller URL). Standard library
only. Exits 1 if any agent fails. Last line: REPORT <json>.

Tested against kagent 0.10.7.
"""
import argparse
import json
import os
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

SA = "/var/run/secrets/kubernetes.io/serviceaccount"
DEFAULT_PING = "Reply with the single word PONG."
ANN = "release-checks/"
USER = {"X-User-Id": "release-checks"}      # keeps these chats out of people's own kagent history
SETTLE_SECONDS = 150        # how long to wait for kagent to catch up with a just-changed spec
SETTLING = ("older spec", "rollout unfinished", "rollout not observed", "old agent replicas",
            "init containers still running")


# --- Kubernetes reads: in-cluster API, or kubectl from a laptop -------------

def k8s_get(path):
    """GET a Kubernetes API path; parsed JSON, or None on 404."""
    if os.path.exists(f"{SA}/token"):
        host = os.environ["KUBERNETES_SERVICE_HOST"]
        port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
        req = urllib.request.Request(f"https://{host}:{port}{path}")
        req.add_header("Authorization", "Bearer " + open(f"{SA}/token").read().strip())
        ctx = ssl.create_default_context(cafile=f"{SA}/ca.crt")
        try:
            with urllib.request.urlopen(req, context=ctx, timeout=15) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
    out = subprocess.run(["kubectl", "get", "--raw", path], capture_output=True, text=True)
    if out.returncode != 0:
        if "NotFound" in out.stderr or "not found" in out.stderr:
            return None
        raise RuntimeError(out.stderr.strip())
    return json.loads(out.stdout)


def condition(obj, ctype):
    for c in ((obj or {}).get("status") or {}).get("conditions") or []:
        if c.get("type") == ctype:
            return c
    return None


def cond_true(obj, ctype):
    c = condition(obj, ctype)
    return bool(c) and c.get("status") == "True"


def cond_text(obj, ctype):
    c = condition(obj, ctype)
    if not c:
        return f"{ctype} missing"
    return f"{ctype}={c.get('status')}" + (f" ({c['message'][:160]})" if c.get("message") else "")


def kagent_get(ns, plural, name, versions=("v1alpha2", "v1alpha1")):
    """kagent CRDs moved between versions; try the newer one first."""
    for v in versions:
        try:
            obj = k8s_get(f"/apis/kagent.dev/{v}/namespaces/{ns}/{plural}/{name}")
        except RuntimeError:
            obj = None
        if obj:
            return obj
    return None


# --- A2A call and reply parsing (kagent returns errors as HTTP 200) ----------

def parse_reply(body):
    """(ok, final_text, error) for a kagent A2A message/send response.

    kagent reports agent and model failures inside an HTTP 200 body, so the
    status code proves nothing. Fail on a JSON-RPC error, a kagent_error_code
    in the history, a task state other than completed, or no final text.
    Only the final answer counts: an earlier artifact may say something the
    final one contradicts.
    """
    if "error" in body:
        return False, "", f"JSON-RPC error: {body['error']}"
    result = body.get("result") or {}
    state = (result.get("status") or {}).get("state")
    history = result.get("history") or []
    for msg in history:
        code = (msg.get("metadata") or {}).get("kagent_error_code")
        if code:
            texts_ = [p.get("text", "") for p in msg.get("parts", []) if p.get("kind") == "text"]
            return False, "", f"{code}: {' '.join(texts_)[:300]}"

    def texts(parts):
        return [p["text"] for p in parts or [] if p.get("kind") == "text" and isinstance(p.get("text"), str)]

    arts = [a for a in result.get("artifacts") or [] if texts(a.get("parts"))]
    text = "\n".join(texts(arts[-1]["parts"])) if arts else ""
    if not text:
        agent_msgs = [m for m in history if m.get("role") == "agent" and texts(m.get("parts"))]
        if agent_msgs:
            text = "\n".join(texts(agent_msgs[-1]["parts"]))
    status_text = " ".join(texts(((result.get("status") or {}).get("message") or {}).get("parts")))
    if state != "completed":
        return False, text, f"task state {state!r}: {(status_text or text)[:300]}"
    if not text:
        return False, "", "task completed with no agent text"
    return True, text, None


def tool_calls(body):
    """Names of the tools the agent called while answering (kagent records
    them as data parts in the task history and artifacts)."""
    names = []
    result = body.get("result") or {}
    msgs = list(result.get("history") or []) + list(result.get("artifacts") or [])
    for m in msgs:
        for p in m.get("parts") or []:
            if p.get("kind") != "data":
                continue
            data = p.get("data") or {}
            meta = p.get("metadata") or {}
            kind = str(meta.get("adk_type") or meta.get("kagent_type") or meta.get("type") or "")
            if "function_call" in kind or ("name" in data and "args" in data):
                if data.get("name"):
                    names.append(data["name"])
    return names


def ask(controller, ns, name, question, timeout, keep=False):
    """One A2A message/send. Returns (ok, text, error, ms, raw_body).
    A fresh contextId every time: reusing one across agents or runs gets a
    fast 403 from kagent. keep: leave the chat in kagent after a good answer."""
    msg_id, context_id = str(uuid.uuid4()), str(uuid.uuid4())
    payload = {
        "jsonrpc": "2.0", "id": msg_id, "method": "message/send",
        "params": {"message": {
            "kind": "message", "messageId": msg_id, "contextId": context_id,
            "role": "user", "parts": [{"kind": "text", "text": question}],
        }},
    }
    # The trailing slash matters: without it the controller answers 404.
    url = f"{controller.rstrip('/')}/api/a2a/{ns}/{name}/"
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", **USER})
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.load(r)
    except urllib.error.HTTPError as e:
        return False, "", f"HTTP {e.code} after {int((time.monotonic()-start)*1000)} ms", 0, {}
    except Exception as e:  # timeout, connection refused, bad JSON
        return False, "", f"transport: {e}", 0, {}
    ms = int((time.monotonic() - start) * 1000)
    ok, text, err = parse_reply(body)
    if ok and not keep:
        forget_session(controller, context_id)
    return ok, text, err, ms, body


def forget_session(controller, context_id):
    """Delete the chat a successful check left in kagent. Failed ones stay, to
    look into. Best effort: cleaning up must never fail a check."""
    try:
        urllib.request.urlopen(urllib.request.Request(
            f"{controller.rstrip('/')}/api/sessions/{context_id}", method="DELETE", headers=USER), timeout=10).close()
    except Exception:
        pass


def normalise(text):
    """Exact-answer comparison: case, whitespace, quotes and end punctuation ignored."""
    return text.strip().strip("`'\"").rstrip(".!").strip().upper()


# --- The checks --------------------------------------------------------------

def check_model(agent, ns):
    mc = ((agent.get("spec") or {}).get("declarative") or {}).get("modelConfig")
    if not mc:
        return "SKIP", None                   # BYO agents carry their own model
    mc_ns, _, mc_name = mc.rpartition("/")
    obj = kagent_get(mc_ns or ns, "modelconfigs", mc_name)
    if not obj:
        return "FAIL", f"ModelConfig {mc} not found"
    if condition(obj, "Accepted") and not cond_true(obj, "Accepted"):
        return "FAIL", f"ModelConfig {mc}: {cond_text(obj, 'Accepted')}"
    return "PASS", None


def check_agent_status(agent):
    problems = []
    gen = agent["metadata"].get("generation")
    for ctype in ("Accepted", "Ready"):
        if not cond_true(agent, ctype):
            problems.append(f"Agent {cond_text(agent, ctype)}")
    # kagent rewrites Accepted and status.observedGeneration on every change,
    # but the Ready condition only when it flips: its own generation goes stale.
    acc = condition(agent, "Accepted") or {}
    seen = (agent.get("status") or {}).get("observedGeneration", acc.get("observedGeneration"))
    if gen and seen is not None and seen != gen:
        problems.append(f"Agent status is about an older spec (generation {seen}, current {gen})")
    return ("FAIL", "; ".join(problems)) if problems else ("PASS", None)


def agent_deployment(agent):
    ns, name = agent["metadata"]["namespace"], agent["metadata"]["name"]
    return k8s_get(f"/apis/apps/v1/namespaces/{ns}/deployments/{name}")


def rollout_problem(dep):
    if not dep:
        return "agent Deployment not found"
    want = (dep.get("spec") or {}).get("replicas", 1)
    st = dep.get("status") or {}
    if st.get("observedGeneration", 0) < dep["metadata"].get("generation", 0):
        return "agent Deployment rollout not observed yet"
    if st.get("updatedReplicas", 0) < want or st.get("availableReplicas", 0) < want:
        return (f"agent rollout unfinished: {st.get('updatedReplicas', 0)} updated, "
                f"{st.get('availableReplicas', 0)} available of {want}")
    if st.get("replicas", 0) > want:
        return f"old agent replicas still running ({st.get('replicas')} for {want} wanted)"
    return None


def agent_pods(dep):
    ns = dep["metadata"]["namespace"]
    sel = ((dep.get("spec") or {}).get("selector") or {}).get("matchLabels") or {}
    q = urllib.parse.quote(",".join(f"{k}={v}" for k, v in sel.items()))
    return (k8s_get(f"/api/v1/namespaces/{ns}/pods?labelSelector={q}") or {}).get("items", [])


def stuck_pod_cause(dep):
    """Why the newest agent pod isn't running, e.g. a skill init container
    failing to fetch its repo."""
    pods = sorted(agent_pods(dep), key=lambda p: p["metadata"].get("creationTimestamp", ""))
    if not pods:
        return None
    st = pods[-1].get("status") or {}
    for s in (st.get("initContainerStatuses") or []) + (st.get("containerStatuses") or []):
        waiting = (s.get("state") or {}).get("waiting") or {}
        last = ((s.get("lastState") or {}).get("terminated") or {})
        if waiting.get("reason") or last.get("exitCode"):
            return (f"container {s['name']} {waiting.get('reason') or 'failed'}"
                    + (f", last exit {last.get('exitCode')}" if last.get("exitCode") is not None else ""))
    return None


def declared_skills(agent):
    skills = (agent.get("spec") or {}).get("skills") or {}
    names = [g.get("name") or g.get("path") or g.get("url") for g in skills.get("gitRefs") or []]
    names += [str(r) for r in skills.get("refs") or []]
    return [n for n in names if n]


def check_skills(agent, dep):
    """Skills are fetched by init containers before the agent starts. Check
    every init container in a current, ready pod finished with exit code 0."""
    want = declared_skills(agent)
    if not want:
        return "-", None
    pods = agent_pods(dep)
    ready = [p for p in pods if cond_true(p, "Ready") and not p["metadata"].get("deletionTimestamp")]
    if not ready:
        return "FAIL", "no ready agent pod to inspect skills in"
    pod = max(ready, key=lambda p: p["metadata"].get("creationTimestamp", ""))
    inits = (pod.get("status") or {}).get("initContainerStatuses") or []
    if not inits:
        return "FAIL", f"agent declares skills {want} but its pod has no init containers"
    for s in inits:
        term = (s.get("state") or {}).get("terminated")
        if not term:
            return "FAIL", "skill init containers still running"
        if term.get("exitCode") != 0:
            return "FAIL", f"init container {s['name']} exited {term.get('exitCode')} ({term.get('reason')})"
    return f"PASS {len(want)}", None


TOOL_PLURALS = {"RemoteMCPServer": "remotemcpservers", "MCPServer": "mcpservers", "ToolServer": "toolservers"}


def check_tools(agent):
    ns = agent["metadata"]["namespace"]
    tools = ((agent.get("spec") or {}).get("declarative") or {}).get("tools") or []
    if not tools:
        return "-", None
    problems, count = [], 0
    for t in tools:
        if t.get("type") == "Agent" or t.get("agent"):
            ref = t.get("agent") or {}
            sub = kagent_get(ref.get("namespace") or ns, "agents", ref.get("name", ""))
            count += 1
            if not sub:
                problems.append(f"sub-agent {ref.get('name')} not found")
            elif not cond_true(sub, "Ready"):
                problems.append(f"sub-agent {ref.get('name')}: {cond_text(sub, 'Ready')}")
            continue
        ref = t.get("mcpServer") or {}
        kind, name = ref.get("kind") or "RemoteMCPServer", ref.get("name", "")
        want = ref.get("toolNames") or []
        count += max(len(want), 1)
        if kind == "Service":
            if not k8s_get(f"/api/v1/namespaces/{ref.get('namespace') or ns}/services/{name}"):
                problems.append(f"tool Service {name} not found")
            continue
        plural = TOOL_PLURALS.get(kind)
        if not plural:
            problems.append(f"unknown tool server kind {kind}")
            continue
        srv = kagent_get(ref.get("namespace") or ns, plural, name)
        if not srv:
            problems.append(f"{kind} {name} not found")
            continue
        for ctype in ("Accepted", "Ready"):
            if condition(srv, ctype) and not cond_true(srv, ctype):
                problems.append(f"{kind} {name}: {cond_text(srv, ctype)}")
        found = (srv.get("status") or {}).get("discoveredTools")
        if found is not None and want:
            have = {d.get("name") for d in found}
            missing = [w for w in want if w not in have]
            if missing:
                problems.append(f"{kind} {name} does not offer {missing} (it offers {len(have)} tools)")
    return ("FAIL", "; ".join(problems)) if problems else (f"PASS {count}", None)


def ping(agent, controller, timeout):
    ns, name = agent["metadata"]["namespace"], agent["metadata"]["name"]
    ann = agent["metadata"].get("annotations") or {}
    question = ann.get(ANN + "ping-question", DEFAULT_PING)
    expect = ann.get(ANN + "ping-expect")
    ok, text, err, ms, _ = ask(controller, ns, name, question, timeout)
    if ok and expect and normalise(text) != normalise(expect):
        ok, err = False, f"expected exactly {expect!r}, got {text[:120]!r}"
    return ok, err, ms


def check_agent(agent, controller, timeout, do_ping=True):
    ns, name = agent["metadata"]["namespace"], agent["metadata"]["name"]
    row = {"agent": f"{ns}/{name}", "model": "SKIP", "agent_status": "SKIP", "pod": "SKIP",
           "skills": "SKIP", "tools": "SKIP", "ping": "SKIP", "ms": None, "error": None}

    def fail(col, err):
        row[col], row["error"] = "FAIL", err
        return row

    row["model"], err = check_model(agent, ns)
    if err:
        return fail("model", err)
    dep = agent_deployment(agent)

    def with_cause(err):
        cause = stuck_pod_cause(dep) if dep else None
        return err + (f"; newest pod: {cause}" if cause else "")

    row["agent_status"], err = check_agent_status(agent)
    if err:
        return fail("agent_status", with_cause(err))
    err = rollout_problem(dep)
    if err:
        return fail("pod", with_cause(err))
    row["pod"] = "PASS"
    row["skills"], err = check_skills(agent, dep)
    if err:
        return fail("skills", err)
    row["tools"], err = check_tools(agent)
    if err:
        return fail("tools", err)
    if not do_ping:                   # monitor/agent_monitor.py pings less often than it checks status
        return row
    ok, err, ms = ping(agent, controller, timeout)
    row["ping"], row["ms"], row["error"] = ("PASS" if ok else "FAIL"), ms or None, err
    return row


def check_settled(agent, controller, timeout):
    """check_agent, retried while the only problem is one that clears by itself
    once kagent catches up with a spec that just changed (or was rolled back)."""
    ns, name = agent["metadata"]["namespace"], agent["metadata"]["name"]
    deadline = time.monotonic() + SETTLE_SECONDS
    while True:
        row = check_agent(agent, controller, timeout)
        if not row["error"] or not any(s in row["error"] for s in SETTLING) or time.monotonic() > deadline:
            return row
        time.sleep(5)
        agent = kagent_get(ns, "agents", name) or agent


# --- Main ----------------------------------------------------------------------

def list_agents(args):
    if args.agent:
        out = []
        for ref in args.agent:
            ns, _, name = ref.rpartition("/")
            a = kagent_get(ns or "kagent", "agents", name)
            out.append(a or {"metadata": {"namespace": ns or "kagent", "name": name}, "status": {}})
        return out
    q = "?labelSelector=" + urllib.parse.quote(args.selector) if args.selector else ""
    return (k8s_get("/apis/kagent.dev/v1alpha2/agents" + q) or {}).get("items", [])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--agent", action="append", default=[], help="NS/NAME, repeatable")
    ap.add_argument("--selector", default="", help="label selector, e.g. kustomize.toolkit.fluxcd.io/name=agents")
    ap.add_argument("--expect", default="", help="comma-separated agent names that must be present")
    ap.add_argument("--controller", default=os.environ.get(
        "KAGENT_CONTROLLER", "http://kagent-controller.kagent.svc:8083"))
    ap.add_argument("--timeout", type=int, default=90, help="seconds per ping")
    args = ap.parse_args()
    if not (args.all or args.agent or args.selector):
        ap.error("give --selector, --agent NS/NAME or --all")

    agents = list_agents(args)
    rows = [check_settled(a, args.controller, args.timeout) for a in agents]
    expect = [e for e in (args.expect or os.environ.get("EXPECT_AGENTS", "")).split(",") if e]
    seen = {r["agent"].rpartition("/")[2] for r in rows}
    for name in expect:
        if name.rpartition("/")[2] not in seen:
            rows.append({"agent": name, "model": "SKIP", "agent_status": "FAIL", "pod": "SKIP", "skills": "SKIP",
                         "tools": "SKIP", "ping": "SKIP", "ms": None,
                         "error": "shipped in this release but not found in the cluster"})
    failed = [r for r in rows if r["error"]]

    print(f"release: {os.environ.get('RELEASE', 'unknown')}")
    print(f"{'AGENT':34} {'MODEL':6} {'AGENT':6} {'POD':5} {'SKILLS':7} {'TOOLS':7} {'PING':11}")
    for r in rows:
        p = r["ping"] + (f" {r['ms']}ms" if r["ms"] and r["ping"] == "PASS" else "")
        print(f"{r['agent']:34} {r['model']:6} {r['agent_status']:6} {r['pod']:5} {r['skills']:7} {r['tools']:7} {p:11}")
        if r["error"]:
            print(f"  error: {r['error']}")
    if not rows:
        print("no agents found: nothing proves this release works")
    print(f"summary: {len(rows) - len(failed)}/{len(rows)} agents healthy")
    print("REPORT " + json.dumps({"release": os.environ.get("RELEASE"), "agents": rows}))
    sys.exit(1 if failed or not rows else 0)


if __name__ == "__main__":
    main()
