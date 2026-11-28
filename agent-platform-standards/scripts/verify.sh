#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
python3 -B -m unittest discover -s tests -v
# The bundle checker arrives with s1 task t1; run it whenever it exists.
if [ -f tools/check_bundle.py ]; then
  python3 -B tools/check_bundle.py
fi
