"""Lab stand-in for a GitLab MCP server: two read-only tools over streamable
HTTP. At work use the real one. Needs GITLAB_URL, GITLAB_PROJECT, GITLAB_TOKEN (read_api)."""
import json
import os
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = f"{os.environ['GITLAB_URL']}/api/v4/projects/{urllib.parse.quote(os.environ['GITLAB_PROJECT'], safe='')}"
TOOLS = [
    {"name": "search_issues", "description": "Search tickets in the project, open and closed, newest first.",
     "inputSchema": {"type": "object", "properties": {"search": {"type": "string"}}, "required": ["search"]}},
    {"name": "list_merge_requests", "description": "Recently updated merge requests: what changed lately.",
     "inputSchema": {"type": "object", "properties": {}}}]


def get(path, **q):
    req = urllib.request.Request(f"{BASE}{path}?{urllib.parse.urlencode(q)}",
                                 headers={"PRIVATE-TOKEN": os.environ["GITLAB_TOKEN"]})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def run(name, args):
    if name == "search_issues":
        rows = get("/issues", search=args.get("search", ""), per_page=10)
    elif name == "list_merge_requests":
        rows = get("/merge_requests", order_by="updated_at", per_page=10)
    else:
        raise ValueError(f"unknown tool {name}")
    return json.dumps([{f: r.get(f) for f in ("iid", "title", "state", "created_at", "updated_at", "web_url")}
                       for r in rows])


class H(BaseHTTPRequestHandler):
    def send(self, code, data=b""):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        m = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "id" not in m:
            return self.send(202)
        if m["method"] == "initialize":
            res = {"protocolVersion": m["params"].get("protocolVersion", "2025-03-26"), "capabilities": {"tools": {}},
                   "serverInfo": {"name": "gitlab-lab", "version": "1"}}
        elif m["method"] == "tools/list":
            res = {"tools": TOOLS}
        elif m["method"] == "tools/call":
            try:
                text, bad = run(m["params"]["name"], m["params"].get("arguments") or {}), False
            except Exception as e:
                text, bad = f"{type(e).__name__}: {e}", True
            res = {"isError": bad, "content": [{"type": "text", "text": text}]}
        else:
            res = {}
        self.send(200, json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": res}).encode())

    def do_GET(self):
        self.send(405)

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("", 8000), H).serve_forever()
