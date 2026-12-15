#!/usr/bin/env python3
"""Call Grafana MCP tools directly (no model) and save each request/response as evidence.

Usage:
  python3 scripts/mcp_capture.py --url http://127.0.0.1:18000/mcp \
      --calls scripts/mcp-calls.json --out evidence/mcp
  (with kubectl -n kagent port-forward svc/kagent-grafana-mcp 18000:8000 running)
  python3 scripts/mcp_capture.py --url ... --schema TOOL   # print a tool's input schema

Speaks MCP streamable HTTP (JSON or SSE replies). Never sees the Grafana token: the
MCP server holds it. Output files: NN-<id>.json with {request, response, elapsed_ms}.
"""
import argparse, json, os, sys, time, urllib.request, urllib.error

class MCP:
    def __init__(self, url, host=None):
        self.url, self.sid, self.n, self.host = url, None, 0, host

    def _post(self, payload):
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if self.sid:
            headers["Mcp-Session-Id"] = self.sid
        if self.host:
            headers["Host"] = self.host
        req = urllib.request.Request(self.url, json.dumps(payload).encode(), headers)
        with urllib.request.urlopen(req, timeout=120) as r:
            self.sid = r.headers.get("Mcp-Session-Id", self.sid)
            body = r.read().decode()
        if not body.strip():
            return None
        if body.lstrip().startswith("{"):
            return json.loads(body)
        msgs = [json.loads(l[5:].strip()) for l in body.splitlines() if l.startswith("data:")]
        return msgs[-1] if msgs else None

    def rpc(self, method, params=None):
        self.n += 1
        return self._post({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}})

    def notify(self, method):
        self._post({"jsonrpc": "2.0", "method": method})

    def init(self):
        r = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "grafana-mcp-showcase-capture", "version": "1"}})
        self.notify("notifications/initialized")
        return r

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--calls")
    ap.add_argument("--out")
    ap.add_argument("--schema")
    ap.add_argument("--host-header", default="kagent-grafana-mcp.kagent.svc:8000",
                    help="Host header to send. mcp-grafana rejects hosts outside --allowed-hosts, "
                         "so through a port-forward send the in-cluster Service name.")
    a = ap.parse_args()
    m = MCP(a.url, a.host_header or None)
    init = m.init()
    if a.schema:
        tools = m.rpc("tools/list")["result"]["tools"]
        for t in tools:
            if a.schema in ("all", t["name"]):
                print(t["name"], json.dumps(t.get("inputSchema", {}).get("properties", {}), indent=1)[:2500])
        return
    os.makedirs(a.out, exist_ok=True)
    json.dump({"request": "initialize", "response": init}, open(f"{a.out}/00-initialize.json", "w"), indent=2)
    calls = json.load(open(a.calls))
    failures = 0
    for i, c in enumerate(calls, 1):
        t0 = time.time()
        if c.get("method") == "tools/list":
            req = {"method": "tools/list"}
            resp = m.rpc("tools/list")
        else:
            req = {"method": "tools/call", "name": c["tool"], "arguments": c.get("arguments", {})}
            try:
                resp = m.rpc("tools/call", {"name": c["tool"], "arguments": c.get("arguments", {})})
            except urllib.error.HTTPError as e:
                resp = {"http_error": e.code, "body": e.read().decode()[:2000]}
        ms = int((time.time() - t0) * 1000)
        res = (resp or {}).get("result", {})
        is_err = bool(res.get("isError")) or "error" in (resp or {}) or "http_error" in (resp or {})
        expect_err = c.get("expect_error", False)
        ok = is_err == expect_err
        failures += 0 if ok else 1
        text = ""
        if res.get("content"):
            text = res["content"][0].get("text", "")
        elif "tools" in res:
            text = f'{len(res["tools"])} tools'
        else:
            text = json.dumps(resp)[:300]
        json.dump({"id": c["id"], "purpose": c.get("purpose", ""), "request": req,
                   "elapsed_ms": ms, "expected_error": expect_err, "pass": ok, "response": resp},
                  open(f"{a.out}/{i:02d}-{c['id']}.json", "w"), indent=2)
        print(f"{'PASS' if ok else 'FAIL'} {i:02d} {c['id']:<28} {ms:>6} ms  {text[:110]!r}")
    print(f"\nsummary: {len(calls) - failures}/{len(calls)} calls behaved as expected")
    sys.exit(1 if failures else 0)

if __name__ == "__main__":
    main()
