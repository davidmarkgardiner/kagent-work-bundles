# Repository rules

## REP-001: Skill format

- **MUST:** every skill MUST be `skills/<name>/SKILL.md` with front matter `name` equal to `<name>` and a `description` that says when to use it ("Use when ..."), and MUST cite at least one existing rule ID.
- **Check:** the `skills` check in `tools/check_bundle.py`.
- **Status:** upstream-recommended
- **Source:** Agent Skills specification, https://agentskills.io/specification (repository `agentskills/agentskills` commit `83021e2be457`), checked 2026-11-26.
- **Specialist:** Agent-friendly repository
