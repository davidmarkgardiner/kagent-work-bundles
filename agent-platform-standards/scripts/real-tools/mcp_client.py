"""MCP client for scripts/real-tools/prove.sh. Standard library only; a token is read from a file and never printed.

  python3 -I mcp_client.py list <URL> <TOKEN_FILE|none>                  -> "<status> <comma-separated tool names>"
  python3 -I mcp_client.py schema <URL> <TOKEN_FILE> <TOOL>              -> the tool's input schema (JSON)
  python3 -I mcp_client.py call <URL> <TOKEN_FILE|none> <TOOL> <ARGS>    -> "<status> <ok|refused|error|...>" then the
                                                                          tool's text output (first 4000 characters, except successful event lists)
  python3 -I mcp_client.py count <URL> <TOKEN_FILE|none> <TOOL> <ARGS> [FIELD] -> the same first line, then only the shape
                                                                          of a JSON answer: "shape=<dict|list|text> entries=<n>
                                                                          bytes=<n>" and FIELD=<value> for one scalar field
                                                                          (GitLab proof: counts, never content)

Like scripts/kro/lab/probe.py: Host from $PROBE_HOST, https verified against $PROBE_CACERT (no unverified mode),
$PROBE_RESOLVE pins the host name to a port-forward. "refused" is only agentgateway's MCP authorization answer (HTTP 400,
JSON-RPC -32602 "unknown resource"); "401 authentication-failed" only the gateway's JWT refusal.
"""
import json
import os
import socket
import ssl
import sys
import urllib.error
import urllib.request


def pin():
    host, address = os.environ.get("PROBE_HOST"), os.environ.get("PROBE_RESOLVE")
    if host and address:
        real = socket.getaddrinfo
        socket.getaddrinfo = lambda name, *a, **k: real(address if name == host else name, *a, **k)


def post(url, token, body, session=None):
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": "2025-06-18"}
    if os.environ.get("PROBE_HOST"):
        headers["Host"] = os.environ["PROBE_HOST"]
    if token != "none":
        headers["Authorization"] = "Bearer " + open(token, encoding="utf-8").read().strip()
    if session:
        headers["Mcp-Session-Id"] = session
    context = None
    if url.startswith("https://"):
        if not os.environ.get("PROBE_CACERT"):
            sys.exit("mcp_client.py: https needs PROBE_CACERT")
        context = ssl.create_default_context(cafile=os.environ["PROBE_CACERT"])
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=60, context=context) as response:
            return response.status, response.headers, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read().decode("utf-8", "replace")
    except (TimeoutError, socket.timeout):
        return 0, {}, "timeout"
    except (urllib.error.URLError, OSError) as error:
        return 0, {}, "error-" + type(getattr(error, "reason", error)).__name__


def message(text):
    """The JSON-RPC message in a JSON or SSE body, or None."""
    for line in text.splitlines():
        if line.startswith("data:"):
            text = line[5:].strip()
            break
    try:
        return json.loads(text)
    except ValueError:
        return None


def session(url, token):
    code, headers, text = post(url, token, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "uk8s-real-tools-prove", "version": "1"}}})
    if code != 200:
        decision = {401: "authentication-failed", 403: "authorization-failed"}.get(code, (text or "-").split()[0][:60])
        return code, None, decision
    sid = headers.get("Mcp-Session-Id")
    post(url, token, {"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
    return code, sid, None


def shape(out, field):
    """Counts only: the GitLab proof records no repository content (evidence/gitlab-tool.md)."""
    try:
        data = json.loads(out)
    except ValueError:
        return f"shape=text entries=0 bytes={len(out.encode())}"
    items = data.get("items", data.get("diffs", data.get("changes"))) if isinstance(data, dict) else None
    entries = len(data) if isinstance(data, list) else len(items) if isinstance(items, list) else len(data) if isinstance(data, dict) else 0
    line = f"shape={type(data).__name__} entries={entries} bytes={len(out.encode())}"
    if field and isinstance(data, dict) and isinstance(data.get(field), (str, int, float, bool)):
        line += f" {field}={data[field]}"
    return line


def main(argv):
    pin()
    mode, url, token_file = argv[0], argv[1], argv[2]
    code, sid, decision = session(url, token_file)
    if decision:
        print(f"{code} {decision}")
        return 0
    if mode in ("list", "schema"):
        code, _, text = post(url, token_file, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, sid)
        msg = message(text) or {}
        tools = (msg.get("result") or {}).get("tools") or []
        if mode == "list":
            print(f"{code} " + ",".join(sorted(t["name"] for t in tools)))
        else:
            print(json.dumps(next((t.get("inputSchema") for t in tools if t["name"] == argv[3]), None)))
        return 0
    code, _, text = post(url, token_file, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                      "params": {"name": argv[3], "arguments": json.loads(argv[4])}}, sid)
    msg = message(text) or {}
    error = msg.get("error") or {}
    if code == 400 and error.get("code") == -32602 and "unknown resource" in str(error.get("message", "")):
        print("400 refused")
        return 0
    result = msg.get("result") or {}
    out = "\n".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
    state = "error" if (error or result.get("isError")) else "ok"
    print(f"{code} {state}")
    if mode == "count":
        print(shape(out, argv[5] if len(argv) > 5 else None))
        return 0
    body = out or json.dumps(error) or text
    print(body if argv[3] == "k8s_get_events" and state == "ok" else body[:4000])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
