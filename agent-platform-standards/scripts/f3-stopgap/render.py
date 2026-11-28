#!/usr/bin/env python3
"""Render the F3 lab-only stopgap: Substrate's egress gateway config (ConfigMap atenet-egress-agentgateway-config in
ate-system, installed by Substrate's Helm chart) with one agentgateway authorization rule added to the two internal
listener routes that carry actor traffic (HTTP and HTTPS).

The rule (CEL, `require`, so an evaluation error refuses): a request whose CONNECT destination port is the kagent
controller's 8083 must be `POST /kagent.runtime.v1.*` (TaskStoreService, BootstrapService: the runtime's own calls),
with no "..", and no "%" in the path. Everything else to 8083 (`/agents/*` A2A, `/api/*`, `/health`) is refused by
agentgateway with 403 `authorization failed` in the egress access log. Other destinations are unchanged, and
Substrate's own `substrateEgress` decision still runs on every request.

Usage: render.py BEFORE.yaml > AFTER.yaml   (BEFORE: the ConfigMap as recorded in evidence/f3-stopgap-before-configmap.yaml)
       render.py --check BEFORE.yaml         (exit 0 when BEFORE has exactly the two anchors and no stopgap yet)
Text insertion only: every other byte of config.yaml stays as Substrate wrote it, so rollback is a replace with BEFORE.
"""

import sys

import yaml

NAME = "atenet-egress-agentgateway-config"
MARKER = "uk8s-f3-stopgap"
CONTROLLER_PORT = 8083
RUNTIME_PREFIX = "/kagent.runtime.v1."
EXPR = ('destination.port != %d || (request.method == "POST" && request.path.startsWith("%s") '
        '&& !request.path.contains("..") && !request.path.contains("%%"))' % (CONTROLLER_PORT, RUNTIME_PREFIX))
ANCHOR = "      policies:\n        substrateEgress:\n"
BLOCK = ("      policies:\n"
         "        # %s (lab only, BACKLOG P1-18, F3): the kagent controller port admits only the runtime API.\n"
         "        # Undo: scripts/f3-stopgap/rollback.sh. Upstream fix: kagent-dev/kagent#3823, kagent-dev/substrate#196.\n"
         "        authorization:\n"
         "          rules:\n"
         "          - require: '%s'\n"
         "        substrateEgress:\n") % (MARKER, EXPR)


class Refused(Exception):
    pass


def patch_config(text):
    if MARKER in text:
        raise Refused("stopgap already present")
    if text.count(ANCHOR) != 2:
        raise Refused("expected exactly 2 internal listener routes with substrateEgress, found %d" % text.count(ANCHOR))
    return text.replace(ANCHOR, BLOCK)


def configmap(doc):
    """The ConfigMap from the recorded before file (a v1 List with one item, as kubectl prints it) or a bare ConfigMap."""
    if doc.get("kind") == "List" and len(doc.get("items", [])) == 1:
        return doc["items"][0]
    return doc


def render(cm):
    if cm.get("kind") != "ConfigMap" or cm.get("metadata", {}).get("name") != NAME:
        raise Refused("not the %s ConfigMap" % NAME)
    out = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": dict(cm["metadata"]),
           "data": {"config.yaml": patch_config(cm["data"]["config.yaml"])}}
    yaml.safe_load(out["data"]["config.yaml"])  # still YAML
    return out


def main(argv):
    check = argv[:1] == ["--check"]
    paths = argv[1:] if check else argv
    if len(paths) != 1:
        print(__doc__.strip().splitlines()[-3], file=sys.stderr)
        return 2
    with open(paths[0], encoding="utf-8") as f:
        cm = configmap(yaml.safe_load(f))
    try:
        out = render(cm)
    except Refused as error:
        print("f3-stopgap render: refused: %s" % error, file=sys.stderr)
        return 1
    if not check:
        sys.stdout.write(yaml.safe_dump(out, sort_keys=False, default_flow_style=False, width=1000))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
