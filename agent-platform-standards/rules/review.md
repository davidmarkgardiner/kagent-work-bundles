# REV rules

The rules for reviewing a change that adds or edits agents, before it merges: the deterministic gate
[`scripts/review-agent-change.sh`](../scripts/review-agent-change.sh) (`tools/review/review.py`), and the
[`review-agent-pr` skill](../skills/review-agent-pr/SKILL.md) for the reviewing agent that reads its report. The design
and a worked example are in [docs/REVIEW-GATE.md](../docs/REVIEW-GATE.md). The CI jobs have not run on either platform:
every rule is `work-unverified`.

## REV-001: Agent changes do not merge on a failing gate

- **MUST:** A change that adds or edits an agent file MUST run `scripts/review-agent-change.sh BASE HEAD` as a required merge check, and MUST NOT merge while the gate reports a blocking finding; no reviewer, human or agent, overrides a failing gate.
- **Why:** The gate is only a control if the platform enforces it; a report nobody must read changes nothing.
- **Check:** `tools/review/review.py` (exit 1 on a blocking finding), run by the `agent-review` jobs in `.github/workflows/agent-review.yml` and `.gitlab-ci.yml` and by `.githooks/pre-push`
- **Status:** upstream-recommended, work-unverified
- **Source:** GitHub Docs "About protected branches", https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches (checked 2026-11-27): "After enabling required status checks, all required status checks must pass before collaborators can merge changes into the protected branch."; GitLab Docs "Auto-merge", https://docs.gitlab.com/user/project/merge_requests/auto_merge/ (checked 2026-11-27): "You can configure your project to require a complete and successful pipeline before merge."
- **Specialist:** GitOps and naming

## REV-002: The gate reviews exactly the changed agent files, rendered first

- **MUST:** The gate MUST select the owner requests, kagent manifests, files in any GitOps path, RGDs and grant matrix changed between BASE and HEAD, MUST render each owner request with `tools/kro/render.py` before checking it, and MUST run the naming, schema and manifest checks (the SEC, MSH, ENC and MAN rules) and the readiness scan for the detected kagent profile on each changed agent set; a changed RGD MUST re-render every owner request under `examples/`.
- **Why:** Reviewing the rendered resources is reviewing what kro would install; reviewing only the changed sets keeps the report about this change.
- **Check:** `tools/review/review.py` and `tests/test_review_gate.py`
- **Status:** upstream-recommended, work-unverified
- **Source:** kro v0.10.0 "Schema Definition", https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/docs/concepts/rgd/02-schema.md (checked 2026-11-27): "Invalid instances are rejected immediately"; OpenGitOps Principles v1.0.0, https://opengitops.dev/ (commit `747050b51302`, checked 2026-11-27): desired state is declarative, versioned and immutable.
- **Specialist:** GitOps and naming

## REV-003: Every finding names its rule, file, line, severity, evidence and fix

- **MUST:** The gate MUST write its report as Markdown and JSON, give every finding a rule ID, file, line, severity, evidence and fix, group findings as blocking, advisory and passed under a one-line verdict, never print a secret value, and exit non-zero only on a blocking finding (2 on a usage error).
- **Why:** A reviewer, human or agent, can act on a finding only when it says where, why and what to change.
- **Check:** `tools/review/review.py` and `tests/test_review_gate.py`
- **Status:** upstream-recommended, work-unverified
- **Source:** OASIS SARIF v2.1.0, https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html (checked 2026-11-27): a result is a "reporting item that describes a condition present in an artifact", carrying `ruleId`, `level` and a `physicalLocation` with a `region` `startLine`.
- **Specialist:** Agent-friendly repository

## REV-004: Tool grants fit the stated purpose

- **MUST:** An agent whose description or prompt says it only reads MUST NOT be granted a tool whose name carries a state-changing verb (blocking); any other state-changing grant, and more than ten granted tools, MUST be reported for review (advisory).
- **Why:** The grant list is the agent's real power; a read-only claim with a delete tool is the gap an outside analyst finds first. The verb list is a heuristic, so the reviewing agent still reads every grant (REV-007).
- **Check:** `tools/review/review.py` and `tests/test_review_gate.py`
- **Status:** upstream-recommended, work-unverified
- **Source:** OWASP GenAI Security Project "LLM06:2025 Excessive Agency", https://genai.owasp.org/llmrisk/llm062025-excessive-agency/ (checked 2026-11-27): "Limit the extensions that LLM agents are allowed to call to only the minimum necessary" and "Limit the permissions that LLM extensions are granted to other systems to the minimum necessary."
- **Specialist:** kagent, Substrate and agentgateway

## REV-005: Grants match the approved grant matrix

- **MUST:** The MCP grants of each reviewed Agent MUST equal its rows in `examples/grant-matrix.json`, and each approved gateway backend in the set MUST enforce exactly the approved subject and tools (the drift comparison of SEC-002 and SEC-003); a change to the matrix MUST be approved by a grant reviewer other than its author.
- **Why:** The matrix is the approval; an agent that grants itself more than the matrix approves fails review, and the matrix change itself is visible in the same diff.
- **Check:** `tools/review/review.py` (reusing `tools/drift/drift.py`) and `tests/test_review_gate.py`
- **Status:** upstream-recommended, work-unverified
- **Source:** kagent v1.0.1 AgentTemplate MCP grant types, https://github.com/kagent-dev/kagent/blob/v1.0.1/go/api/v1alpha3/agenttemplate_types.go (tag commit `558e3d761d8e`, checked 2026-11-27); agentgateway v1.7.0 MCP tool access, https://agentgateway.dev/docs/kubernetes/latest/documentation/mcp/tool-access/ (checked 2026-11-27); OWASP GenAI Security Project "LLM06:2025 Excessive Agency", https://genai.owasp.org/llmrisk/llm062025-excessive-agency/ (checked 2026-11-27): "Limit the extensions that LLM agents are allowed to call to only the minimum necessary" and "Limit the permissions that LLM extensions are granted to other systems to the minimum necessary."
- **Specialist:** kagent, Substrate and agentgateway

## REV-006: The generated docs are regenerated in the same change

- **MUST:** `scripts/sync.sh --check` MUST pass on HEAD: the committed agent map, live map example and connection graph MUST match a fresh generation from the changed agents.
- **Why:** The docs then show every agent the change adds; the pre-commit hook makes this a no-step for the author.
- **Check:** `tools/review/review.py` and `tests/test_review_gate.py`
- **Status:** upstream-recommended, work-unverified
- **Source:** OpenGitOps Principles v1.0.0, https://opengitops.dev/ (commit `747050b51302`, checked 2026-11-27): desired state is declarative, versioned and immutable.
- **Specialist:** Documentation and visual design

## REV-007: The reviewing agent never approves a failing gate and never over-claims

- **MUST:** A reviewing agent MUST write REQUEST CHANGES whenever the gate exits non-zero, MUST cite a rule ID and a file and line for every point, and MUST NOT describe a control as proven unless its rule's status contains `lab-proven`, and never for the work cluster.
- **Why:** An agent's review adds judgement the scripts lack (least privilege against purpose, prompt safety, missing controls); it must not add confidence the evidence does not support.
- **Check:** Reviewer: Agent-friendly repository, using `skills/review-agent-pr/SKILL.md`
- **Status:** upstream-recommended, work-unverified
- **Source:** OWASP GenAI Security Project "LLM09:2025 Misinformation", https://genai.owasp.org/llmrisk/llm092025-misinformation/ (checked 2026-11-27): "Implement human oversight and fact-checking processes, especially for critical or sensitive information" and "Ensure that human reviewers are properly trained to avoid overreliance on AI-generated content."
- **Specialist:** Agent-friendly repository

## REV-008: Every change is checked against the roadmap

- **MUST:** Before a pull or merge request is approved, `tools/review/roadmap_check.py BASE HEAD` MUST pass: `ROADMAP.md` parses, every stage marked `done` links evidence that exists, and the committed map is current. The reviewing agent MUST copy its "Roadmap moves" and "Roadmap items this change touches" into the review, and MUST ask the author to move a stage in the same change when the change completes it.
- **Why:** Engineers should not have to update docs, the map or the roadmap by hand; the review asks the three questions for them, so what is on the roadmap stays true at every merge.
- **Check:** `tools/review/roadmap_check.py` and `tests/test_roadmap_check.py`
- **Status:** upstream-recommended, work-unverified
- **Source:** Write the Docs "Docs as Code", https://www.writethedocs.org/guide/docs-as-code/ (checked 2026-11-28): documentation written and reviewed with the same tools and workflow as the code.
- **Specialist:** Documentation and visual design
