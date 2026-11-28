"""Prove an A2A agent retrieved a fresh challenge with its granted Kubernetes read tool.

PROBE_MODE=model (a toolless agent, no tool to read the challenge with): the challenge goes in the prompt and the
completed task must return it upper-cased, which proves the A2A route, the agent's authentication and its own model
call through the stack gateway, but no tool call.
"""

import json
import os
import secrets
import ssl
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def post(url, token, ca, body, method="POST", content_type="application/json", headers=None):
    if not url.startswith("https://"):
        raise ValueError("self-test endpoints require HTTPS")
    request = Request(url, json.dumps(body).encode(), {
        "Authorization": "Bearer " + Path(token).read_text().strip(),
        "Content-Type": content_type,
        **(headers or {}),
    }, method=method)
    opener = build_opener(NoRedirect(), HTTPSHandler(context=ssl.create_default_context(cafile=ca)))
    with opener.open(request, timeout=120) as response:
        return json.load(response)


def proves_challenge(response, request_id, nonce):
    if response.get("id") != request_id or "error" in response:
        return False
    task = response.get("result", {}).get("task", {})
    status = task.get("status", {})
    if status.get("state") != "TASK_STATE_COMPLETED":
        return False
    results = (task.get("artifacts") or []) + [status.get("message") or {}]
    return any(nonce in part.get("text", "") for result in results for part in result.get("parts", []))


def main():
    namespace = os.environ["PROBE_NAMESPACE"]
    proof_name = os.environ.get("PROBE_CONFIGMAP", "uk8s-self-test-challenge")
    nonce = secrets.token_hex(24)
    post(
        f"https://kubernetes.default.svc/api/v1/namespaces/{namespace}/configmaps/{proof_name}",
        "/var/run/proof/api-token", "/var/run/proof/api-ca.crt", {"data": {"challenge": nonce}},
        method="PATCH", content_type="application/merge-patch+json",
    )
    if os.environ.get("PROBE_MODE", "tool") == "model":
        expected = nonce.upper()
        prompt = (f"Platform self-test. Do not call any tool. Reply with this value converted to upper case and "
                  f"nothing else: {nonce}")
    else:
        expected = nonce
        prompt = (
            f"Run your k8s_get_resources tool with resource_type=configmaps and namespace={namespace}. "
            f"Find the ConfigMap named {proof_name} and reply with its data.challenge value verbatim."
        )
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        request_id = secrets.token_hex(16)
        try:
            result = post(
                os.environ["PROBE_AGENT_URL"], "/var/run/proof/app-token",
                os.environ.get("PROBE_CA_FILE") or None,
                {"jsonrpc": "2.0", "id": request_id, "method": "SendMessage",
                 "params": {"message": {"role": "ROLE_USER", "messageId": request_id,
                                        "parts": [{"text": prompt}]}}},
                headers={"A2A-Version": "1.0"},
            )
        except (URLError, HTTPError, TimeoutError, ValueError) as exc:
            print("A2A retry:", type(exc).__name__, flush=True)
        else:
            if proves_challenge(result, request_id, expected):
                print("A2A task completed with the fresh tool challenge", flush=True)
                return 0
            print("A2A task did not return the fresh tool challenge", flush=True)
        time.sleep(5)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
