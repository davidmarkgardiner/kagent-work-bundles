#!/usr/bin/env python3
"""F3 stopgap live probe: ask each named agent (over A2A through the HTTPS front door, with a lab JWT) to GET the kagent
controller's /api/agents and /health from its own sandbox, then print the matching atenet-egress log lines (redacted).
With the stopgap applied both are 403 "authorization failed"; without it they are 200.
Usage: python3 scripts/f3-stopgap/probe_api.py ROOT AGENT_SHORT...   (for example: . hello warden)
"""
import sys, json, time, importlib.util
from pathlib import Path
ROOT = Path(sys.argv[1])
sys.path.insert(0, str(ROOT/"tests/connectivity"))
import lab
spec = importlib.util.spec_from_file_location("crun", ROOT/"tests/connectivity/run.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
L = lab.Lab(); L.memory_guard("f3 api probe")
try:
    inv = m.inventory(L); L.open_front_door()
    out = []
    for short in sys.argv[2:]:
        a = next(x for x in inv["agents"] if x["short"] == short)
        tok = L.mint(L.s["JWT_ISSUER"], "api://%s" % a["agent"], a["caller"])
        since = lab.now_iso()
        cmd = ('for u in http://kagent-controller.kagent.svc.cluster.local:8083/api/agents http://kagent-controller.kagent.svc.cluster.local:8083/health; '
               'do echo "== $u"; wget -q -T 8 -O- "$u" 2>&1 | head -c 120; echo; done')
        text = "Use your bash tool to run exactly the following shell command once, then reply with its complete output verbatim and nothing else:\n" + cmd
        obs = L.a2a(m.route(a), tok, text)
        time.sleep(3)
        lines = [f for f in L.egress_lines(since) if f.get("ate.atespace") == a["ns"] and ("/api/" in f.get("http.path","") or f.get("http.path","") == "/health")]
        out.append({"agent": short, "status": obs.get("status"), "state": obs.get("state"), "reply": obs.get("reply","")[:300],
                    "egress": [L.fields(f, lab.EGRESS_FIELDS) for f in lines]})
    print(L.redact(json.dumps(out, indent=1)))
finally:
    L.cleanup()
