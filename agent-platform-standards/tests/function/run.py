#!/usr/bin/env python3
"""Function proof on its own: each deployed agent completes a real A2A task through the HTTPS front door with a JWT, and
each agent with tool grants is asked to call its own granted tool through agentgateway.

Usage: python3 tests/function/run.py   (writes evidence/function-proof.json; the full matrix run,
tests/connectivity/run.py, includes the same cells as P6). Exit 0 every cell PASS, 1 any FAIL, 3 otherwise, 2 refused.
"""

import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "connectivity"))
sys.path.insert(0, str(HERE))
import function_proof  # noqa: E402
import lab  # noqa: E402

# tests/connectivity/run.py by path: a plain "import run" found this file itself (HERE is first on sys.path), so the
# standalone function proof failed with "module 'run' has no attribute 'Matrix'" (fixed 2026-11-28, tests/test_rt01.py).
_spec = importlib.util.spec_from_file_location("connectivity_run", HERE.parent / "connectivity" / "run.py")
matrix = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(matrix)


def main():
    try:
        L = lab.Lab()
        L.memory_guard("function proof")
    except lab.Refused as error:
        print("function: refused: %s" % error)
        return 2
    M = matrix.Matrix(L)
    try:
        inv = matrix.inventory(L)
        L.open_front_door()
        tok = {a["ns"]: L.mint(L.s["JWT_ISSUER"], "api://%s" % a["agent"], a["caller"]) for a in inv["agents"]}
        rows = function_proof.run(L, M, inv, tok)
    finally:
        L.cleanup()
    total, _ = lab.tally(M.cells)
    out = {"generated": lab.now_iso(), "totals": total, "rows": rows, "cells": M.cells}
    (lab.ROOT / "evidence/function-proof.json").write_text(L.redact(json.dumps(out, indent=1)) + "\n", encoding="utf-8")
    print("function: PASS %d, FAIL %d, INCONCLUSIVE %d, SKIPPED %d" % tuple(total[k] for k in ("PASS", "FAIL", "INCONCLUSIVE", "SKIPPED")))
    return 1 if total["FAIL"] else (3 if total["INCONCLUSIVE"] or total["SKIPPED"] else 0)


if __name__ == "__main__":
    sys.exit(main())
