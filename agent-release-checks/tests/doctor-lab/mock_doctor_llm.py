"""Scripted stand-in for the doctor's model. It makes real calls to every tool
and reports what came back, so it tests the plumbing. It does NOT reason: it
says nothing about how good a real model's diagnosis would be."""
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def plan(agent, results):
    ns, name = agent
    pods = re.findall(rf"{re.escape(name)}-[a-z0-9]+-[a-z0-9]+\b", json.dumps(results))
    steps = [("k8s_describe_resource", {"resource_type": "agent", "resource_name": name, "namespace": ns}),
             ("k8s_get_resources", {"resource_type": "pods", "namespace": ns}),
             ("k8s_get_events", {"namespace": ns}),
             ("query_prometheus", {"datasourceUid": "prometheus", "expr": f'agent_check_ok{{agent="{name}"}}', "queryType": "instant", "endTime": "now"}),
             ("search_issues", {"search": name}),
             ("list_merge_requests", {})]
    if len(results) >= 2 and pods:
        steps.insert(2, ("k8s_get_pod_logs", {"pod_name": pods[0], "namespace": ns, "container": "skills-init", "tail_lines": 5}))
    return steps


def reply(body):
    msgs = body["messages"]
    start = max(i for i, m in enumerate(msgs) if m["role"] == "user")
    q = json.dumps(msgs[start])
    if "Find out why" not in q:
        return {"role": "assistant", "content": "PONG"}
    agent = re.search(r"agent ([\w-]+)/([\w-]+), failed check", q).groups()
    calls = [c["function"]["name"] for m in msgs[start:] for c in m.get("tool_calls") or []]
    results = [str(m.get("content")) for m in msgs[start:] if m["role"] == "tool"]
    steps = plan(agent, results)
    if len(calls) < len(steps):
        name, args = steps[len(calls)]
        return {"role": "assistant", "content": None, "tool_calls": [
            {"id": f"call_{len(calls)}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
    quoted = "\n".join(f"- `{c}`: {' '.join(r.split())[:220]}" for c, r in zip(calls, results))
    return {"role": "assistant", "content": f"### Likely cause\nScripted lab model: no diagnosis, only what the tools returned.\n\n### Evidence\n{quoted}"}


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        msg = reply(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        data = json.dumps({"id": "x", "object": "chat.completion", "model": "scripted", "created": 0,
                           "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls" if msg.get("tool_calls") else "stop"}],
                           "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("", 8000), H).serve_forever()
