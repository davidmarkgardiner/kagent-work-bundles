#!/usr/bin/env bash
# Unit-test the alert rules with promtool (from PATH, or the Prometheus image via Docker).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d "$here/.rules.XXXX")"; trap 'rm -rf "$tmp"' EXIT
python3 -c 'import sys, yaml; print(yaml.safe_dump(yaml.safe_load(open(sys.argv[1]))["spec"]))' \
  "$here/../flux/monitor/rules.yaml" > "$tmp/rules.yml"
cp "$here/rules_test.yaml" "$tmp/"
if command -v promtool >/dev/null; then promtool test rules "$tmp/rules_test.yaml"
else docker run --rm -v "$tmp:/t:ro" --entrypoint promtool "${PROM_IMAGE:-prom/prometheus:v3.5.0}" test rules /t/rules_test.yaml; fi
