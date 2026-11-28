"""Helpers for cluster/rebuild.sh, smoke.sh and destroy.sh. Standard library only; run with python3 -I.

  pin LOCK COMPONENT [FIELD]       print one field (default version) of versions.lock.json; exit 1 if missing
  setting FILE KEY [DEFAULT]       print a KEY=VALUE setting from FILE (never sourced as shell)
  placeholders FILE KEY...         print the KEYs whose value is missing or still a <PLACEHOLDER>
  render TEMPLATE FILE [KEY=VALUE...]
                                   print TEMPLATE with each <KEY> replaced from FILE, then the KEY=VALUE overrides;
                                   exit 2 if any <KEY> outside a comment line stays unfilled
  kro-settings DEST SOURCE...
                                   merge sources and KEY=VALUE overrides from stdin into DEST (mode 600)
"""

import ipaddress
import json
import os
import re
import sys
import tempfile
from pathlib import Path

PLACEHOLDER = re.compile(r"<([A-Z][A-Z0-9_]*)>")
# Keys that hold the NAME of a Kubernetes Secret end in _SECRET_NAME (a public scanner read KEY_SECRET=value as a
# secret). The old spellings are read for one release with a deprecation note on stderr; the new key wins when both are set.
DEPRECATED_KEYS = {
    "APP_GATEWAY_TLS_SECRET": "APP_GATEWAY_TLS_SECRET_NAME",
    "PUBLIC_AGENT_TLS_SECRET": "PUBLIC_AGENT_TLS_SECRET_NAME",
    "AGENT_LISTENER_CA_SECRET": "AGENT_LISTENER_CA_SECRET_NAME",
    "GITLAB_TOKEN_SECRET": "GITLAB_TOKEN_SECRET_NAME",
}


def migrate_keys(settings, source="settings"):
    """Map each deprecated *_SECRET key to its *_SECRET_NAME spelling (one release of backward compatibility)."""
    for old, new in DEPRECATED_KEYS.items():
        if old in settings:
            print(f"helpers.py: deprecated key {old} in {source}; rename it to {new} (the old key is read until the "
                  "next release)", file=sys.stderr)
            settings.setdefault(new, settings.pop(old))
    return settings


def load(path):
    settings = {}
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, _, value = line.partition("=")
                    settings[key.strip()] = value.strip()
    return migrate_keys(settings, path or "settings")


def pairs(items):
    out = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep:
            sys.exit(f"helpers.py: not KEY=VALUE: {key}")
        out[key] = value
    return out


def main(argv):
    if not argv:
        sys.exit(__doc__)
    command, args = argv[0], argv[1:]
    if command == "pin":
        with open(args[0], encoding="utf-8") as handle:
            lock = json.load(handle)
        field = args[2] if len(args) > 2 else "version"
        value = lock.get("components", {}).get(args[1], {}).get(field)
        if not isinstance(value, str) or not value:
            print(f"helpers.py: no {field} for {args[1]} in {args[0]}", file=sys.stderr)
            return 1
        print(value)
        return 0
    if command == "setting":
        value = load(args[0]).get(args[1], args[2] if len(args) > 2 else "")
        print(value)
        return 0
    if command == "placeholders":
        settings = load(args[0])
        bad = [key for key in args[1:] if not settings.get(key) or PLACEHOLDER.fullmatch(settings[key])]
        print(" ".join(bad))
        return 0
    if command == "render":
        settings = {**load(args[1]), **migrate_keys(pairs(args[2:]), "arguments")}
        with open(args[0], encoding="utf-8") as handle:
            lines = handle.read().splitlines(keepends=True)
        out, missing = [], set()
        for line in lines:
            if line.lstrip().startswith("#"):
                out.append(line)
                continue
            for key in PLACEHOLDER.findall(line):
                if not settings.get(key) or PLACEHOLDER.fullmatch(settings[key]):
                    missing.add(key)
            out.append(PLACEHOLDER.sub(lambda m: settings.get(m.group(1), m.group(0)), line))
        if missing:
            print("helpers.py: unfilled placeholders in " + args[0] + ": " + ", ".join(sorted(missing)), file=sys.stderr)
            return 2
        sys.stdout.write("".join(out))
        return 0
    if command == "kro-settings":
        dest, sources = Path(args[0]), args[1:]
        settings = {}
        for source in sources:
            if not os.path.isfile(source):
                sys.exit(f"helpers.py: settings file not found: {source}")
            settings.update(load(source))
        # Computed overrides arrive on stdin, which keeps values out of argv.
        settings.update(pairs(sys.stdin.read().splitlines()))
        content = "".join(f"{key}={value}\n" for key, value in sorted(settings.items()))
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not dest.is_symlink() and dest.is_file() and dest.stat().st_mode & 0o777 == 0o600:
            if dest.read_text(encoding="utf-8") == content:
                return 0
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=dest.parent, delete=False) as handle:
            handle.write(content)
        os.replace(handle.name, dest)
        return 0
    if command == "private-state":
        state, repo = map(lambda path: Path(path).resolve(), args)
        return int(state.is_relative_to(repo))
    if command == "registry-ip":
        try:
            ip = ipaddress.IPv4Address(args[0])
        except ipaddress.AddressValueError:
            return 1
        # RFC1918 prefixes, expressed as network integers.
        private_ranges = ((0x0A000000, 8), (0xAC100000, 12), (0xC0A80000, 16))
        return int(not any(ip in ipaddress.IPv4Network(net) for net in private_ranges))
    if command == "required":
        settings = load(args[0])
        keys = set()
        for filename in args[1:]:
            for line in Path(filename).read_text(encoding="utf-8").splitlines():
                if not line.lstrip().startswith("#"):
                    keys.update(PLACEHOLDER.findall(line))
        print(" ".join(sorted(key for key in keys if not settings.get(key) or PLACEHOLDER.search(settings[key]))))
        return 0
    sys.exit(f"helpers.py: unknown command {command}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
