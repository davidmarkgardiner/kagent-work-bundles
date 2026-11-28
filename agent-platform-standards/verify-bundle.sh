#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
export PYTHONDONTWRITEBYTECODE=1
python3 -B -I tools/export_bundle.py verify .
python3 -B tools/check_bundle.py
PYTHONPATH=tests python3 -B -m unittest \
  test_check_bundle test_convention test_template \
  test_readiness_compare test_readiness_scan.ScanTests test_readiness_close
