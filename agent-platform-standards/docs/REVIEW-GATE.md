# Agent change review gate

David, 27 Nov 2026: "can the docs auto update as we add agents, and can agents give review using skills and repo best
practices, a security scan, when adding agents, to make sure everything is done properly before merge".

Three layers answer it. Every one is offline and static; none of them is a runtime or cluster result
(`work-unverified`, as are the rules [REV-001 to REV-007](../rules/review.md)).

| Layer | What runs | Blocks the merge? |
| --- | --- | --- |
| Deterministic gate | [`scripts/review-agent-change.sh BASE HEAD`](../scripts/review-agent-change.sh) (`tools/review/review.py`) | Yes, on any blocking finding (REV-001) |
| Reviewing agent | Any model following [`skills/review-agent-pr`](../skills/review-agent-pr/SKILL.md), writing `review.md` | Its REQUEST CHANGES is a human-read review; it can never approve a failing gate (REV-007) |
| Docs | The pre-commit hook and the gate's `scripts/sync.sh --check` ([REALTIME.md](REALTIME.md)) | Yes, when the generated docs are stale (REV-006) |

## What the gate checks

It exports HEAD with `git archive` (never your working tree), lists the files changed since BASE and keeps the agent
files: kro owner requests, kagent manifests, anything in a `gitops/` path, `rgd/` and
[`examples/grant-matrix.json`](../examples/grant-matrix.json). Then, on exactly those:

| Step | Reuses | Findings |
| --- | --- | --- |
| Render each owner request (every one under `examples/` when an RGD changed) | `tools/kro/render.py` | A rejected request is blocking: KRO-001 to KRO-004, NAM-001 for the name, KRO-007 otherwise |
| Purpose fit: a read-only description with a state-changing tool; other state-changing tools; more than ten tools | new, `tools/review/review.py` | REV-004, blocking for the first, advisory otherwise |
| Naming and schema on each rendered or changed manifest | `tools/check_naming.py`, `tools/check_schema.py` | NAM-001 to NAM-011, MAN-001, blocking |
| The agent-set check: security, encryption and mesh | `tools/check_manifests.py` | SEC, MSH, ENC and MAN rules, blocking |
| Readiness scan under the detected profile (`SecureAgent` and `api.kagent.dev/v1alpha3`: kagent 1.0; `ClassicSecureAgent` and `kagent.dev/v1alpha2`: kagent 0.9) | `tools/readiness/scan.py` with the profile's release pin from `templates/secure-*/release.yaml` | Advisory: the scan is static and reports gaps the other checks already decide |
| Grant drift against the approved matrix | `tools/drift/drift.py` (`matrix`, `agent_grants`, `backend_grants`) | SEC-002 (grants differ) and SEC-003 (gateway policy differs) blocking; a missing backend and a matrix edit (REV-005) advisory |
| Public safety over every changed file | `tools/check_bundle.py` scanner | PUB-001 and SEC-001, blocking; values are shown redacted |
| Generated docs | `scripts/sync.sh --check` | REV-006, blocking |

Output: `review.md` and `review.json` in `--out` (default `build/review`). Each finding has `rule_id`, `file`,
`line`, `severity`, `evidence` and `fix`, grouped as blocking, advisory and passed, under one verdict line
(REV-003). A rendered resource's finding points at the owner request's `kind` line and names the rendered line. Exit 0
when nothing blocks, 1 on a blocking finding, 2 on a usage error such as an unknown commit.

## Run it

```bash
bash scripts/review-agent-change.sh origin/main HEAD          # before you push
bash scripts/install-hooks.sh                                # once: pre-commit syncs the docs, pre-push runs the gate
```

CI runs the same command: `.github/workflows/agent-review.yml` on pull
requests and the `agent-review` job in `.gitlab-ci.yml` on merge requests, each only when agent
paths change, keeping the report as an artifact. Make that job a required check (GitHub) or turn on "Pipelines must
succeed" (GitLab) so a failing gate stops the merge.

The advisory job runs only when `REVIEW_AGENT_URL` is set (a GitHub repository variable or GitLab CI/CD variable;
`REVIEW_AGENT_TOKEN` is the optional secret). `tools/review/ask_reviewer.py` sends the reviewer agent a pointer only
(repository, change number, head commit, gate verdict and rule IDs) as one A2A `message/send`, keeps only a run
record, and never fails the change. With no endpoint it prints that it skipped and exits 0.

## Worked example

The fixtures are in [`tests/fixtures/review/`](../tests/fixtures/review/README.md); `tests/test_review_gate.py`
applies each to a temporary copy of the bundle and runs the gate.

**GOOD**: one new owner request, `examples/gitops/secure-agents/linkcheck.yaml` (a read-only link checker with two
read tools, its own audience and one caller), plus its row in the grant matrix, committed with the hooks installed.
The pre-commit hook regenerates the map, live map and graph; the gate exits 0:

```text
PASS: no blocking findings, 3 advisory
```

The advisories are the readiness scan's static SEC-008 notes on the rendered routes and REV-005 (the change edits the
grant matrix, so a grant reviewer other than the author approves that row).

**BAD**: adds `ticket-reader.yaml` and deletes the support-triage agent's `istio.yaml`. The gate exits 1:

```text
BLOCKED: 10 blocking and 8 advisory findings
blocking: REV-004: examples/gitops/secure-agents/ticket-reader.yaml:21: the description says the agent only reads, but it is granted 'delete_ticket', which changes state
blocking: REV-004: examples/gitops/secure-agents/ticket-reader.yaml:22: the description says the agent only reads, but it is granted 'update_ticket', which changes state
blocking: NAM-001: examples/gitops/secure-agents/ticket-reader.yaml:6: owner request rejected: metadata.name: should match "^uk8s-[a-z][a-z0-9]*(-[a-z0-9]+)+$"
blocking: KRO-002: examples/gitops/secure-agents/ticket-reader.yaml:16: owner request rejected: spec.tools[0].tools[0]: should match "^[A-Za-z0-9_.-]{1,128}$"
blocking: KRO-003: examples/gitops/secure-agents/ticket-reader.yaml:23: owner request rejected: spec.audience: should match "^api://uk8s-[a-z0-9]+(-[a-z0-9]+)*$"
blocking: MSH-002: examples/gitops/agents/support-triage:1: AuthorizationPolicy -: no allow-nothing AuthorizationPolicy
blocking: MSH-001: examples/gitops/agents/support-triage:1: PeerAuthentication -: no namespace-wide STRICT PeerAuthentication
blocking: SEC-001: examples/gitops/secure-agents/ticket-reader.yaml:14: sk-prefixed-key (secret pattern), shown redacted as sk-s…
blocking: SEC-001: examples/gitops/secure-agents/ticket-reader.yaml:14: credential-assignment (secret pattern), shown redacted as api_…
blocking: REV-006: docs/agent-map:1: generation failed: agent-map: secure-agents/ticket-reader.yaml:3: KRO-007: ...
```

Wildcard tool (KRO-002), a chosen wildcard audience (KRO-003), no mesh policy (MSH-001, MSH-002), a secret value (SEC-001), wrong
name (NAM-001) and over-broad grants for a read-only purpose (REV-004): each is named with its file and line.

## Limits

- The gate runs the checker code of the checkout that invokes it. In CI that is the change's own code, so a change to
  `tools/` or `scripts/` deserves a human reviewer who reads that code; CODEOWNERS on those paths is the usual answer.
- REV-004 is a name heuristic. A tool that sends or posts without a write verb in its name passes it; the reviewing
  agent reads every grant against the purpose.
- The drift grant comparison reads `api.kagent.dev/v1alpha3` only, so kagent 0.9 agents get an advisory, not a check.
- Readiness findings are advisory because the scan reads static declarations only; on rendered kro output it still
  reports SEC-008 for routes whose policies the manifest check accepts. That disagreement is recorded, not hidden.
- Nothing here has run on GitHub or GitLab, and no reviewer endpoint was called except a local test stub.
