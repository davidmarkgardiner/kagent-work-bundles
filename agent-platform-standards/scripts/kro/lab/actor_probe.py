#!/usr/bin/env python3
"""Ask one agent, through the gateway, to call one of its own tools, and print the task state and the agent's reply
(the tool call itself is made by the agent runtime, not by this probe). Lab only; scripts/kro/actor-tool-call.sh.
Usage: actor_probe.py <agent url> <token file> <text>"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import probe  # noqa: E402


def ask(url, token_file, text):
    body = {"jsonrpc": "2.0", "id": "1", "method": "SendMessage",
            "params": {"message": {"role": "ROLE_USER", "messageId": "uk8s-actor-%d-%d" % (time.time(), os.getpid()),
                                   "parts": [{"text": text}]}}}
    code, _, raw = probe.post(url, token_file, body, {"A2A-Version": "1.0"})
    if code != 200:
        return code, "", ""
    task = probe.message(raw).get("result", {}).get("task", {})
    parts = [p.get("text", "") for a in task.get("artifacts", []) for p in a.get("parts", [])]
    return code, task.get("status", {}).get("state", ""), " ".join(parts)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    probe.pin_resolution()
    code, state, reply = ask(*sys.argv[1:])
    print(json.dumps({"http": code, "state": state, "reply": reply[:2000]}))
