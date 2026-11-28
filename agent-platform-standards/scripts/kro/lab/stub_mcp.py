import json
import os
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SERVER = os.environ["SERVER"]
TOOLS = [name for name in os.environ["TOOLS"].split(",") if name]


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, obj=None, session=None):
        body = b"" if obj is None else json.dumps(obj).encode()
        self.send_response(code)
        if obj is not None:
            self.send_header("Content-Type", "application/json")
        if session:
            self.send_header("Mcp-Session-Id", session)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/healthz":
            return self.reply(200, {"ok": True})
        return self.reply(405, {"error": "use POST"})

    def do_DELETE(self):
        return self.reply(200, {})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        msg = json.loads(self.rfile.read(length) or b"{}")
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:
            return self.reply(202)
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                      "serverInfo": {"name": SERVER, "version": "0.0.1"}}
            return self.reply(200, {"jsonrpc": "2.0", "id": mid, "result": result}, session=uuid.uuid4().hex)
        if method == "ping":
            return self.reply(200, {"jsonrpc": "2.0", "id": mid, "result": {}})
        if method == "tools/list":
            tools = [{"name": t, "description": "lab stub " + t, "inputSchema": {"type": "object"}} for t in TOOLS]
            return self.reply(200, {"jsonrpc": "2.0", "id": mid, "result": {"tools": tools}})
        if method == "tools/call" and params.get("name") in TOOLS:
            text = "lab stub " + SERVER + " ran " + params["name"]
            return self.reply(200, {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}]}})
        return self.reply(200, {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "unknown method or tool"}})

    def log_message(self, *args):
        pass


ThreadingHTTPServer(("", 8080), Handler).serve_forever()
