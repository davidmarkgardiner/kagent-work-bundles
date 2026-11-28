"""Gateway probes for scripts/kro/prove.sh. Standard library only; a token is read from a file and never printed.

  python3 -I probe.py a2a <URL> <TOKEN_FILE|none>              -> "<http status> <task state | gateway decision | ->"
  python3 -I probe.py mcp-call <URL> <TOKEN_FILE|none> <TOOL>  -> "<http status> ok|refused|<detail>"

A refusal is reported only when the answer is the gateway's own decision (Sol A4): for A2A, 401 with the body
"authentication failed" (authentication-failed) or 403 with "authorization failed" (authorization-failed); for an MCP
tool call, agentgateway's MCP authorization answer for a tool outside the grant, HTTP 400 with JSON-RPC error -32602
"unknown resource" (refused). Any other error (the tool server's own error, a 5xx, a timeout or a broken forward) is
reported as itself, "000 timeout" or "000 error-<reason>" for no HTTP answer, and never counts as a refusal.
  python3 -I probe.py mcp-list <URL> <TOKEN_FILE>              -> "<http status> <comma-separated tool names>"

The Host header comes from $PROBE_HOST. For an https:// URL the server certificate is verified against the CA file in
$PROBE_CACERT (required: there is no unverified mode), and $PROBE_RESOLVE, if set, is the address the URL's host name
connects to (like curl --resolve), so the name check runs against the real host name over a port-forward. A2A v1 (SendMessage, A2A-Version 1.0) is what kagent 1.0.1 serves; MCP is
streamable HTTP (initialize, notifications/initialized, then the request), with JSON or SSE responses.
"""
import json
import os
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request


def tls_context():
    """A verifying TLS context for the lab CA in $PROBE_CACERT; None for plain http."""
    cafile = os.environ.get("PROBE_CACERT")
    if not cafile:
        return None
    return ssl.create_default_context(cafile=cafile)


def pin_resolution():
    """Send connections for $PROBE_HOST to $PROBE_RESOLVE (a port-forward), keeping the host name for TLS checks."""
    host, address = os.environ.get("PROBE_HOST"), os.environ.get("PROBE_RESOLVE")
    if not (host and address):
        return
    real = socket.getaddrinfo

    def getaddrinfo(name, *args, **kwargs):
        return real(address if name == host else name, *args, **kwargs)

    socket.getaddrinfo = getaddrinfo


def post(url, token_file, body, extra=None):
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if os.environ.get("PROBE_HOST"):
        headers["Host"] = os.environ["PROBE_HOST"]
    if token_file != "none":
        headers["Authorization"] = "Bearer " + open(token_file, encoding="utf-8").read().strip()
    headers.update(extra or {})
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        if url.startswith("https://") and tls_context() is None:
            sys.exit("probe.py: https needs PROBE_CACERT (no unverified TLS)")
        with urllib.request.urlopen(request, timeout=240, context=tls_context()) as response:
            return response.status, response.headers, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read().decode("utf-8", "replace")
    except (TimeoutError, socket.timeout):
        return 0, {}, "timeout"
    except (urllib.error.URLError, OSError) as error:
        reason = getattr(error, "reason", error)
        return 0, {}, "error-" + ("timeout" if isinstance(reason, (TimeoutError, socket.timeout))
                                  else type(reason).__name__)


GATEWAY_DECISIONS = {(401, "authentication failed"): "authentication-failed",
                     (403, "authorization failed"): "authorization-failed"}


def no_answer(code, text):
    """'000 timeout' or '000 error-<reason>' when no HTTP answer came back, else None."""
    if code == 0:
        return "000 " + (text if text.startswith(("timeout", "error-")) else "error")
    return None


def mcp_refused(code, text):
    """True only for agentgateway's MCP authorization refusal of a tool outside the grant."""
    if code != 400:
        return False
    try:
        error = message(text).get("error") or {}
    except ValueError:
        return False
    return error.get("code") == -32602 and error.get("message") == "unknown resource"


def message(text):
    """The JSON-RPC message in a JSON or SSE body."""
    text = text.strip()
    if text.startswith("{"):
        return json.loads(text)
    for line in text.splitlines():
        if line.startswith("data:") and line[5:].strip().startswith("{"):
            return json.loads(line[5:].strip())
    return {}


def a2a(url, token_file):
    body = {"jsonrpc": "2.0", "id": "1", "method": "SendMessage",
            "params": {"message": {"role": "ROLE_USER", "messageId": "uk8s-prove-%d-%d" % (time.time(), os.getpid()),
                                   "parts": [{"text": "hello"}]}}}
    code, _, text = post(url, token_file, body, {"A2A-Version": "1.0"})
    if no_answer(code, text):
        return no_answer(code, text)
    state = GATEWAY_DECISIONS.get((code, text.strip()), "-")
    if code == 200:
        result = message(text).get("result", {})
        state = (result.get("task") or result).get("status", {}).get("state", "-")
    return "%d %s" % (code, state)


def mcp_session(url, token_file):
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "uk8s-prove", "version": "1"}}}
    code, headers, text = post(url, token_file, init)
    if code != 200:
        return (no_answer(code, text) or "%d %s" % (code, GATEWAY_DECISIONS.get((code, text.strip()), "-"))), None
    session = headers.get("Mcp-Session-Id")
    extra = {"Mcp-Session-Id": session} if session else {}
    post(url, token_file, {"jsonrpc": "2.0", "method": "notifications/initialized"}, extra)
    return code, extra


def mcp_call(url, token_file, tool):
    answer, extra = mcp_session(url, token_file)
    if extra is None:
        return answer
    code, _, text = post(url, token_file, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                          "params": {"name": tool, "arguments": {}}}, extra)
    if no_answer(code, text):
        return no_answer(code, text)
    if mcp_refused(code, text):
        return "%d refused" % code
    if code != 200:
        return "%d error" % code
    reply = message(text)
    if "error" in reply or reply.get("result", {}).get("isError"):
        return "%d tool-error" % code
    return "%d ok" % code


def mcp_list(url, token_file):
    answer, extra = mcp_session(url, token_file)
    if extra is None:
        return answer
    code, _, text = post(url, token_file, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, extra)
    names = sorted(t.get("name", "") for t in message(text).get("result", {}).get("tools", []))
    return "%d %s" % (code, ",".join(names) or "-")


if __name__ == "__main__":
    commands = {"a2a": (a2a, 4), "mcp-call": (mcp_call, 5), "mcp-list": (mcp_list, 4)}
    if len(sys.argv) < 2 or sys.argv[1] not in commands or len(sys.argv) != commands[sys.argv[1]][1]:
        sys.exit(__doc__)
    pin_resolution()
    print(commands[sys.argv[1]][0](*sys.argv[2:]))
