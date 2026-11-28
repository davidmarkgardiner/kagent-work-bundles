"""In-pod probe for tests/connectivity/run.py: one HTTP request, printed as one JSON line. Standard library only.

  python -I -c "$(cat pod_probe.py)" <METHOD> <URL> [<BODY_KIND>]
BODY_KIND: none (default), a2a (an A2A v1 SendMessage), mcp-init (an MCP initialize), mcp-call:<tool>.
Output: {"outcome": "http"|"reset"|"timeout"|"dns"|"refused"|"error", "status": <int or 0>, "body": <first 300 chars>,
"server": <server header>, "ms": <elapsed>}. A token is never sent: these probes model callers that hold none.
"""
import json
import socket
import sys
import time
import urllib.error
import urllib.request

method, url = sys.argv[1], sys.argv[2]
kind = sys.argv[3] if len(sys.argv) > 3 else "none"
headers = {"Accept": "application/json, text/event-stream"}
data = None
if kind == "a2a":
    data = {"jsonrpc": "2.0", "id": "1", "method": "SendMessage",
            "params": {"message": {"role": "ROLE_USER", "messageId": "uk8s-conn-%d" % time.time(),
                                   "parts": [{"text": "hello"}]}}}
    headers["A2A-Version"] = "1.0"
elif kind == "mcp-init":
    data = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "uk8s-conn", "version": "1"}}}
elif kind.startswith("mcp-call:"):
    data = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": kind[9:], "arguments": {}}}
if data is not None:
    data = json.dumps(data).encode()
    headers["Content-Type"] = "application/json"
start = time.time()
result = {"outcome": "error", "status": 0, "body": "", "server": ""}
try:
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=45 if kind == "a2a" else 6) as response:
        result.update(outcome="http", status=response.status, server=response.headers.get("server", ""),
                      body=response.read(300).decode("utf-8", "replace"))
except urllib.error.HTTPError as error:
    result.update(outcome="http", status=error.code, server=error.headers.get("server", ""),
                  body=error.read(300).decode("utf-8", "replace"))
except urllib.error.URLError as error:
    reason = error.reason
    if isinstance(reason, (ConnectionResetError, ConnectionAbortedError)):
        result["outcome"] = "reset"
    elif isinstance(reason, ConnectionRefusedError):
        result["outcome"] = "refused"
    elif isinstance(reason, (socket.timeout, TimeoutError)):
        result["outcome"] = "timeout"
    elif isinstance(reason, socket.gaierror):
        result["outcome"] = "dns"
    else:
        result["outcome"] = "error-" + type(reason).__name__
except (ConnectionResetError, ConnectionAbortedError):
    result["outcome"] = "reset"
except (socket.timeout, TimeoutError):
    result["outcome"] = "timeout"
except Exception as error:  # RemoteDisconnected, BadStatusLine: the peer closed without HTTP
    name = type(error).__name__
    result["outcome"] = "reset" if name in ("RemoteDisconnected", "BadStatusLine") else "error-" + name
result["ms"] = int((time.time() - start) * 1000)
print(json.dumps(result))
