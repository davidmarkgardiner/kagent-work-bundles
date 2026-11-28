---
name: secure-agent-via-kro
description: "Use when a team asks for a new agent, or to change one, through a SecureAgent or ClassicSecureAgent owner request"
---

# Secure agent via kro

The rules are in [rules/kro.md](../../rules/kro.md) (KRO-001 to KRO-008), and the design in
[docs/KRO.md](../../docs/KRO.md). This skill writes and checks owner requests offline; it never applies anything to a
cluster.

## Steps

1. Pick the RGD: `SecureAgent` for kagent 1.x on Agent Substrate, `ClassicSecureAgent` for the kagent 0.9 estate.
2. Copy the closest example: [hello](../../examples/gitops/secure-agents/hello.yaml) has no tools,
   [lookout](../../examples/gitops/secure-agents/lookout.yaml) has one tool server and a skill, and
   [examples/kro/classic/](../../examples/kro/classic/hello.yaml) has the 0.9 form.
3. Name it `uk8s-<team>-<purpose>` and set `team` and `purpose` to match (NAM-010).
4. Grant tools by name only: one entry per tool server, only the tools the job needs. Write `tools: []` for none;
   never leave the field out, never write `*` (KRO-001, KRO-002, SEC-002).
5. Give the agent its own `audience` and list each caller subject in `callers` (KRO-003, SEC-008).
6. Leave `podSecurity` out: it is `restricted` and nothing else is accepted (KRO-004, SEC-010).
7. Put each skill under `skills/<name>/SKILL.md` in the GitOps repository (MAP-002).
8. Render it and read the result:

   ```bash
   python3 tools/kro/render.py rgd/uk8s-secure-agent.yaml <REQUEST_FILE>
   ```

   Exit 1 lists every reason the API server would refuse the request.
9. Commit it under the GitOps path and run `bash scripts/verify.sh`: the `kro` check renders it and runs the naming,
   schema and manifest checks on the result (KRO-005, KRO-007), and the agent map shows it.

Never claim a request works on a cluster from a clean render: that needs `scripts/kro/prove.sh` on the lab and
the work cluster separately.
