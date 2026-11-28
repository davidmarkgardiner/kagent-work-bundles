"""uk8s-hello: a deterministic A2A test agent for the replica smoke.

It answers the A2A JSON-RPC method message/send with a Task whose status is
"completed", and reports the mesh peer identity that its Istio sidecar passed
in X-Forwarded-Client-Cert. It calls no model. A2A protocol v0.3.0,
https://a2a-protocol.org/v0.3.0/specification/ (checked 2026-11-27).
Standard library only.
"""
import json
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CARD = {
    "name": "uk8s-hello",
    "description": "Deterministic replica test agent",
    "url": "/",
    "version": "1.0.0",
    "protocolVersion": "0.3.0",
    "capabilities": {},
    "defaultInputModes": ["text/plain"],
    "defaultOutputModes": ["text/plain"],
    "skills": [{"id": "hello", "name": "hello", "description": "Says hello", "tags": ["test"]}],
}


def peer_identity(xfcc):
    """The URI= SPIFFE identity of the last element of an XFCC header."""
    for field in (xfcc or "").split(",")[-1].split(";"):
        if field.startswith("URI="):
            return field[4:]
    return ""


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/.well-known/agent-card.json":
            self.reply(200, CARD)
        elif self.path == "/healthz":
            self.reply(200, {"ok": True})
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                raise ValueError
            request = json.loads(self.rfile.read(size))
            if request.get("method") != "message/send":
                raise ValueError
            message = request["params"]["message"]
        except (ValueError, KeyError, TypeError):
            self.reply(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}})
            return
        task = {
            "kind": "task",
            "id": str(uuid.uuid4()),
            "contextId": message.get("contextId") or str(uuid.uuid4()),
            "status": {"state": "completed"},
            "artifacts": [{"artifactId": str(uuid.uuid4()), "parts": [{"kind": "text", "text": "hello from uk8s-hello"}]}],
            "metadata": {"meshPeer": peer_identity(self.headers.get("X-Forwarded-Client-Cert"))},
        }
        self.reply(200, {"jsonrpc": "2.0", "id": request.get("id"), "result": task})

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("", 8080), Handler).serve_forever()
