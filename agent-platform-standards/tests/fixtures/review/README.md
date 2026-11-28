# Review gate fixtures

Worked examples for [the review gate](../../../docs/REVIEW-GATE.md), applied to a temporary copy of the bundle by
`tests/test_review_gate.py`.

- `good/`: adds one owner request (`linkcheck.yaml`) and its reviewed row in `grant-rows.json`, merged into
  `examples/grant-matrix.json`; committed with the hooks installed, so the pre-commit hook regenerates the map.
- `bad/`: adds `ticket-reader.yaml` (wrong name, wildcard tool, missing audience, a credential value, state-changing
  grants for a read-only purpose) and deletes the files listed in `DELETE` (the support-triage mesh policy).
