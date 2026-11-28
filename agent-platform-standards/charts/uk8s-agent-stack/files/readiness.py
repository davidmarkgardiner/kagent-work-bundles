"""Stack readiness probes using only the Python standard library."""
import json
import os
import ssl
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import HTTPSHandler, Request, build_opener

from self_test import NoRedirect

PROOF = Path("/var/run/proof")
APP_CA = PROOF / "ca.crt"
APP_TOKEN = PROOF / "app-token"


def request(url, token, ca, body=None, headers=None):
    if not url.startswith("https://"):
        raise ValueError("readiness URLs must use HTTPS")
    data = json.dumps(body).encode() if body is not None else None
    req = Request(url, data, headers={
        "Authorization": f"Bearer {token.read_text().strip()}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        **(headers or {}),
    })
    opener = build_opener(NoRedirect(), HTTPSHandler(context=ssl.create_default_context(cafile=ca)))
    with opener.open(req, timeout=70) as response:
        if response.headers.get_content_type() == "text/event-stream":
            # MCP can hold the SSE connection open after returning a response.
            for line in response:
                if line.startswith(b"data:"):
                    return response.headers, json.loads(line[5:])
            raise ValueError("empty SSE response")
        data = response.read()
        return response.headers, json.loads(data) if data else {}


def retry(probe, name):
    deadline = time.monotonic() + 230
    while time.monotonic() < deadline:
        try:
            probe()
        except (URLError, TimeoutError, ValueError, KeyError, TypeError) as error:
            print(f"{name}: waiting ({type(error).__name__})", flush=True)
        else:
            print(f"{name}: passed", flush=True)
            return
        time.sleep(4)
    raise SystemExit(f"{name}: readiness deadline expired")


def check_model(url, model):
    _, answer = request(url, APP_TOKEN, APP_CA, {
        "model": model, "stream": False, "max_tokens": 32,
        "messages": [{"role": "user", "content": "Reply with the word ready."}],
    })
    if "error" in answer or not any(
        isinstance(choice["message"]["content"], str) and choice["message"]["content"].strip()
        for choice in answer["choices"]
    ):
        raise ValueError("no completion content")


def workload_ready(deployment):
    generation = deployment["metadata"]["generation"]
    status = deployment["status"]
    desired = deployment["spec"].get("replicas", 1)
    return (desired > 0 and status.get("observedGeneration", 0) >= generation
            and status.get("updatedReplicas", 0) == desired
            and status.get("replicas", 0) == desired
            and status.get("readyReplicas", 0) == desired
            and status.get("availableReplicas", 0) == desired)


def rpc(url, method, message_id=None, params=None, session=None):
    headers = {"MCP-Protocol-Version": "2025-06-18"}
    if session:
        headers["Mcp-Session-Id"] = session
    body = {"jsonrpc": "2.0", "method": method}
    if message_id is not None:
        body["id"] = message_id
    if params is not None:
        body["params"] = params
    response_headers, response = request(url, APP_TOKEN, APP_CA, body, headers)
    if message_id is None:
        return
    if response.get("id") != message_id or "error" in response:
        raise ValueError(f"{method} failed")
    return response_headers, response["result"]


def listed_tools(url):
    headers, initialized = rpc(url, "initialize", 1, {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "uk8s-stack-test", "version": "1"},
    })
    if "tools" not in initialized["capabilities"]:
        raise ValueError("MCP server did not advertise tools")
    session = headers.get("Mcp-Session-Id")
    rpc(url, "notifications/initialized", session=session)
    tools = set()
    cursor = None
    for page in range(2, 22):
        _, result = rpc(url, "tools/list", page, {"cursor": cursor} if cursor else {}, session)
        tools.update(item["name"] for item in result["tools"])
        cursor = result.get("nextCursor")
        if not cursor:
            return tools
    raise ValueError("MCP tool listing failed to finish")


def check_tool(base_url, entry):
    ns, server = entry["namespace"], entry["server"]
    api = f"https://kubernetes.default.svc/apis/apps/v1/namespaces/{ns}/deployments/{server}"
    _, deployment = request(api, PROOF / "api-token", PROOF / "api-ca.crt")
    containers = deployment["spec"]["template"]["spec"]["containers"]
    if not any(container["image"] == entry["image"] for container in containers):
        raise ValueError("Deployment has not pinned the reviewed tool image")
    if not workload_ready(deployment):
        raise ValueError("Deployment rollout has not finished")
    tools = listed_tools(f"{base_url}/readiness/mcp/{entry['name']}")
    if not set(entry["tools"]).issubset(tools):
        raise ValueError("reviewed tools missing from gateway tools/list")


def main():
    mode = sys.argv[1]
    model_url = os.environ["PROBE_MODEL_URL"]
    if mode == "model":
        retry(lambda: check_model(model_url, os.environ["PROBE_MODEL"]), "model completion through gateway")
    elif mode == "tools":
        for entry in json.loads(os.environ["PROBE_TOOLS"]):
            retry(lambda: check_tool(os.environ["PROBE_GATEWAY"], entry), entry["name"])
    elif mode == "agent":
        from self_test import main as agent_test
        return agent_test()
    else:
        raise ValueError(f"unknown readiness mode: {mode}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
