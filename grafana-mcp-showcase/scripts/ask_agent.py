#!/usr/bin/env python3
"""Ask a kagent agent one question over A2A and save the full receipt as evidence.

kagent 0.x (incl. 0.9):  --protocol 0x --base http://127.0.0.1:8083/api/a2a/kagent
kagent 1.x:              --protocol 1x --base http://127.0.0.1:8083/agents/kagent

Prints one JSON line: state, the MCP tools the agent called, and the start of the answer.
Writes <out>.json (raw A2A response) and <out>.md (the answer text plus the tool calls).
Each call uses a fresh contextId: kagent binds a contextId to the first agent that uses it.
kagent returns run failures inside an HTTP 200, so the state is read from the body, never the status code.
"""
import argparse, json, sys, time, urllib.error, urllib.request, uuid
from pathlib import Path


def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)


def tool_calls(resp):
    """MCP tool calls in order, with a short preview of each result.

    kagent marks parts with metadata kagent.dev/a2a/part-type = function_call / function_response
    (0.x and 1.x). Results are matched to calls by id."""
    calls, by_id = [], {}
    for d in walk(resp):
        parts = d.get("parts")
        if not isinstance(parts, list):
            continue
        for p in parts:
            if not isinstance(p, dict):
                continue
            kind = (p.get("metadata") or {}).get("kagent.dev/a2a/part-type") or (p.get("metadata") or {}).get("adk_type")
            data = p.get("data") if isinstance(p.get("data"), dict) else {}
            cid = data.get("id")
            if kind == "function_call" and data.get("name"):
                if cid and cid in by_id:
                    continue
                c = {"name": data["name"], "args": data.get("args") or {}, "id": cid, "result_preview": None}
                calls.append(c)
                if cid:
                    by_id[cid] = c
            elif kind == "function_response" and cid in by_id:
                r = data.get("response")
                txt = r.get("output", r) if isinstance(r, dict) else r
                by_id[cid]["result_preview"] = (txt if isinstance(txt, str) else json.dumps(txt))[:300]
    return calls


def final_text(resp):
    r = resp.get("result") or {}
    task = r.get("task") or r
    st = task.get("status") or {}
    parts = (st.get("message") or {}).get("parts", [])
    text = " ".join(p.get("text", "") for p in parts if p.get("text"))
    if not text:
        text = "\n".join(p.get("text", "") for a in task.get("artifacts", []) for p in a.get("parts", []) if p.get("text"))
    return st.get("state"), text.strip()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True)
    ap.add_argument("--agent", required=True)
    ap.add_argument("--text", required=True)
    ap.add_argument("--out", required=True, help="output path without extension")
    ap.add_argument("--protocol", choices=["0x", "1x"], default="0x")
    ap.add_argument("--wait", type=int, default=180, help="1x only: wait while the session is not ready yet")
    a = ap.parse_args()

    if a.protocol == "0x":
        url = f"{a.base.rstrip('/')}/{a.agent}/"
        body = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "message/send",
                "params": {"message": {"kind": "message", "role": "user", "messageId": str(uuid.uuid4()),
                                       "contextId": f"showcase-{uuid.uuid4().hex[:12]}",
                                       "parts": [{"kind": "text", "text": a.text}]}}}
        headers = {"content-type": "application/json"}
    else:
        url = f"{a.base.rstrip('/')}/{a.agent}"
        body = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "SendMessage",
                "params": {"message": {"messageId": str(uuid.uuid4()), "role": "ROLE_USER", "parts": [{"text": a.text}]}}}
        headers = {"content-type": "application/json", "A2A-Version": "1.0"}

    t0, deadline = time.time(), time.time() + a.wait
    while True:
        req = urllib.request.Request(url, json.dumps(body).encode(), headers)
        try:
            resp = json.loads(urllib.request.urlopen(req, timeout=600).read())
        except urllib.error.HTTPError as e:
            resp = {"error": {"http": e.code, "body": e.read(600).decode("utf-8", "replace")}}
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, ValueError) as e:
            resp = {"error": {"transport": str(e)}}
        if "KAGENT_SEND_NOT_ACCEPTED" not in json.dumps(resp) or time.time() > deadline:
            break
        time.sleep(3)
    secs = round(time.time() - t0, 1)

    state, text = final_text(resp)
    calls = tool_calls(resp)
    ok = str(state).lower().endswith("completed") and bool(text)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps(resp, indent=1))
    md = [f"# {a.agent}: {out.name}", "", f"- state: `{state}`  ", f"- wall time: {secs}s  ",
          f"- MCP tool calls ({len(calls)}): " + ", ".join(f"`{c['name']}`" for c in calls), "",
          "## Prompt", "", "```text", a.text, "```", "", "## Tool calls", ""]
    for c in calls:
        md.append(f"- `{c['name']}` `{json.dumps(c['args'])[:400]}`")
        if c.get("result_preview"):
            md.append(f"  - returned: `{c['result_preview'][:240]}`")
    md += ["", "## Answer", "", text or f"(no answer) `{json.dumps(resp.get('error') or resp)[:600]}`", ""]
    out.with_suffix(".md").write_text("\n".join(md))
    print(json.dumps({"agent": a.agent, "state": state, "secs": secs, "tools": [c["name"] for c in calls],
                      "answer": (text or json.dumps(resp.get("error")))[:200]}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
