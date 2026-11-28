#!/usr/bin/env python3
"""Add (or replace) one CoreDNS hosts entry: coredns.py HOST IP [EXTRA_HOST...] < configmap.json > configmap.json (proof
clusters only). Extra hosts (the per-server tool hosts, STACK-14) resolve to the same address."""
import ipaddress
import json
import re
import sys

MARK = "# uk8s-stack-app-host"


def patch(corefile, host, ip, extra=()):
    ipaddress.ip_address(ip)
    for name in (host, *extra):
        if not re.fullmatch(r"[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?", name):
            raise SystemExit("coredns.py: bad host")
    lines = [line for line in corefile.splitlines() if MARK not in line]
    names = " ".join((host, *extra))
    block = [f"    hosts {{ {MARK}", f"      {ip} {names} {MARK}", f"      fallthrough {MARK}", f"    }} {MARK}"]
    for index, line in enumerate(lines):
        if line.strip().startswith(".:53"):
            return "\n".join(lines[:index + 1] + block + lines[index + 1:]) + "\n"
    raise SystemExit("coredns.py: no .:53 server block")


def main(argv):
    host, ip, *extra = argv
    config = json.load(sys.stdin)
    config["data"]["Corefile"] = patch(config["data"]["Corefile"], host, ip, extra)
    for key in ("resourceVersion", "uid", "creationTimestamp", "managedFields"):
        config["metadata"].pop(key, None)
    json.dump(config, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
