#!/usr/bin/env python3
"""Compare the live atenet-egress-agentgateway-config (JSON on stdin, from kubectl get -o json) with the recorded state.

Usage: kubectl ... get configmap atenet-egress-agentgateway-config -o json | state.py BEFORE.yaml before|after
  before: exit 0 when the live data equals BEFORE's data exactly
  after:  exit 0 when the live data equals render.py's output for BEFORE exactly
Prints which state the live ConfigMap is in (before, after, other). Exit 1 otherwise, 2 usage.
"""

import importlib.util
import json
import sys
from pathlib import Path

import yaml

# By path under a unique name: other scripts in this repo have a module called render too.
_spec = importlib.util.spec_from_file_location("f3_stopgap_render", Path(__file__).resolve().parent / "render.py")
render = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(render)


def state(live, before):
    if live.get("data") == before["data"]:
        return "before"
    if live.get("data") == render.render(before)["data"]:
        return "after"
    return "other"


def main(argv):
    if len(argv) != 2 or argv[1] not in ("before", "after"):
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    before = render.configmap(yaml.safe_load(Path(argv[0]).read_text(encoding="utf-8")))
    got = state(json.load(sys.stdin), before)
    print("f3-stopgap: live ConfigMap is in the %s state" % got)
    return 0 if got == argv[1] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
