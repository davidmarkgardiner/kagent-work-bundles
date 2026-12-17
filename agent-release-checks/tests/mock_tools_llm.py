"""OpenAI-compatible mock that makes one real tool call, for testing checks."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

def reply(body):
    msgs = body.get("messages", [])
    last = msgs[-1] if msgs else {}
    if last.get("role") == "tool":
        return {"role": "assistant", "content": "Here is what the cluster returned: " + str(last.get("content"))[:200]}
    text = json.dumps(last).lower()
    if "list the pods" in text and body.get("tools"):
        return {"role": "assistant", "content": None, "tool_calls": [{"id": "call_1", "type": "function",
                "function": {"name": "k8s_get_resources",
                             "arguments": json.dumps({"resource_type": "pods", "namespace": "kagent"})}}]}
    if "fleet health check" in text:
        sk = "fleet-check.sh" if "fleet-health" in json.dumps(body).lower() else "no instructions"
        return {"role": "assistant", "content": f"Run scripts/{sk} from the repo root." if sk.endswith(".sh") else "I don't have instructions for that."}
    if "pong" in text:
        return {"role": "assistant", "content": "PONG"}
    return {"role": "assistant", "content": "ok"}

class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        msg = reply(body)
        out = {"id": "x", "object": "chat.completion", "model": body.get("model"), "created": 0,
               "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls" if msg.get("tool_calls") else "stop"}],
               "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
        data = json.dumps(out).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def log_message(self, *a): pass

HTTPServer(("", 8000), H).serve_forever()
