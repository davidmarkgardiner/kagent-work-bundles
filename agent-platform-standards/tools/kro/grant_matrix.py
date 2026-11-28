#!/usr/bin/env python3
"""The reviewed grant matrix (examples/grant-matrix.json) as the ConfigMap the admission policy reads.

policies/kro/uk8s-grant-matrix.yaml refuses a SecureAgent CREATE or UPDATE whose team, owner contact, caller subjects
or server/tool grants are not exactly in this ConfigMap (Sol 1, scan-fixes 2026-11-28). A CEL admission policy cannot
parse JSON, so the matrix is flattened into ConfigMap keys:

  <agent>.team            the owning team (spec.team must equal it)
  <agent>.owner           the owner contact (spec.ownerContact must equal it)
  <agent>.callers         comma-separated caller subjects (every spec.callers entry must be one of them)
  <agent>.server.<server> comma-separated tools (every granted tool on that server must be one of them)
  <agent>.namespace.<server> the server's namespace (RT-01: the grant's spec.tools[].namespace, or the platform tool
                          namespace when absent, must equal it)
  default.namespace       the platform tool namespace (TOOL_NAMESPACE), the RGD's default for a grant with no namespace

<agent> is the SecureAgent name (uk8s-<team>-<purpose>, the agent namespace). A server with no key is not granted.

Usage:
  grant_matrix.py configmap [--matrix PATH] [--settings FILE]   print the ConfigMap as JSON (kubectl apply -f -)
  grant_matrix.py check INSTANCE.yaml [--matrix PATH] [--settings FILE]   the same rules offline; exit 1 on a problem
Standard library only; never contacts a cluster.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MATRIX = ROOT / "examples" / "grant-matrix.json"
NAMESPACE = "uk8s-platform-policy"
NAME = "uk8s-grant-matrix"
SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:._@/<>-]*$")  # <> only for an owner contact's unfilled <EMAIL_DOMAIN>
PLACEHOLDER = re.compile(r"^<[A-Z][A-Z0-9_]*>$")  # an unfilled <TOOL_NAMESPACE> (offline, no settings file)


def settings_file(path):
    values = {}
    if path and Path(path).is_file():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip()
    return values


def fill(text, settings):
    return re.sub(r"<([A-Z][A-Z0-9_]*)>", lambda m: settings.get(m.group(1), m.group(0)), text)


def data(matrix, settings=None):
    """The flattened ConfigMap data. Refuses wildcards and list separators inside values."""
    settings = settings or {}
    out = {"default.namespace": fill("<TOOL_NAMESPACE>", settings)}
    for name, agent in sorted(matrix.get("agents", {}).items()):
        out[name + ".team"] = agent["team"]
        out[name + ".owner"] = fill(agent["ownerContact"], settings)
        out[name + ".callers"] = ",".join(agent["callers"])
    for grant in matrix.get("grants", []):
        if grant["namespace"] not in matrix.get("agents", {}):
            continue  # a GitOps-only grant row (classic profile); no SecureAgent may use it
        out[grant["namespace"] + ".server." + grant["server"]] = ",".join(sorted(grant["tools"]))
        if not grant.get("server_namespace"):
            raise ValueError("grant matrix row %s/%s does not name its server_namespace (RT-01)"
                             % (grant["namespace"], grant["server"]))
        out[grant["namespace"] + ".namespace." + grant["server"]] = fill(grant["server_namespace"], settings)
    for key, value in out.items():
        items = [value] if key.endswith((".team", ".owner")) or ".namespace." in key or key == "default.namespace" \
            else value.split(",")
        for item in items:
            namespace_key = ".namespace." in key or key == "default.namespace"
            if "*" in item or not (SAFE.match(item) or (namespace_key and PLACEHOLDER.match(item))):
                raise ValueError("grant matrix value for %s is not an exact name: %r" % (key, item))
    return out


def configmap(matrix, settings=None):
    return {"apiVersion": "v1", "kind": "ConfigMap",
            "metadata": {"name": NAME, "namespace": NAMESPACE,
                         "labels": {"app.kubernetes.io/name": NAME, "app.kubernetes.io/part-of": "uk8s-kro"},
                         "annotations": {"uk8s.io/source": "examples/grant-matrix.json"}},
            "data": data(matrix, settings)}


def check(instance, d):
    """The policy's rules in Python (the API server evaluates the CEL; this is the offline mirror)."""
    name = instance.get("metadata", {}).get("name", "")
    spec = instance.get("spec", {})
    problems = []
    if name + ".team" not in d:
        return ["%s is not in the reviewed grant matrix" % name]
    if spec.get("team") != d[name + ".team"]:
        problems.append("spec.team %r is not the matrix owner team %r" % (spec.get("team"), d[name + ".team"]))
    if spec.get("ownerContact") != d.get(name + ".owner"):
        problems.append("spec.ownerContact is not the matrix owner contact")
    allowed = d.get(name + ".callers", "").split(",")
    problems += ["caller %s is not in the matrix" % c for c in spec.get("callers", []) if c not in allowed]
    for grant in spec.get("tools", []):
        key = name + ".server." + grant.get("server", "")
        if key not in d:
            problems.append("server %s is not granted to %s in the matrix" % (grant.get("server"), name))
            continue
        tools = d[key].split(",")
        problems += ["tool %s on %s is not in the matrix" % (t, grant["server"])
                     for t in grant.get("tools", []) if "*" in t or t not in tools]
        namespace = grant.get("namespace", d.get("default.namespace"))
        if namespace != d.get(name + ".namespace." + grant["server"]):
            problems.append("server %s namespace %s is not the matrix server_namespace %s"
                            % (grant["server"], namespace, d.get(name + ".namespace." + grant["server"])))
    return problems



def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["configmap", "check"])
    parser.add_argument("instance", nargs="?")
    parser.add_argument("--matrix", default=str(MATRIX))
    parser.add_argument("--settings", default=os.environ.get("KRO_SETTINGS", ""))
    args = parser.parse_args(argv)
    matrix = json.loads(Path(args.matrix).read_text(encoding="utf-8"))
    settings = settings_file(args.settings)
    if args.command == "configmap":
        print(json.dumps(configmap(matrix, settings), indent=2, sort_keys=True))
        return 0
    if not args.instance:
        parser.error("check needs an instance file (JSON)")
    instance = json.loads(Path(args.instance).read_text(encoding="utf-8"))
    problems = check(instance, data(matrix, settings))
    for problem in problems:
        print("refused: " + problem)
    return int(bool(problems))


if __name__ == "__main__":
    raise SystemExit(main())
