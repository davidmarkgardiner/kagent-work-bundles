# Reproduce and showcase the Grafana MCP use cases at work

Grafana MCP is already deployed and working in the workplace. Use that deployment and the existing approved access path. Show what we demonstrated in the home lab on 15 December 2026, reproduce the equivalent use cases against approved workplace telemetry, and build a showcase backed by workplace evidence.

This is a read-only validation and documentation phase. Use approved environments, datasources, workloads and time windows. Skip the bundle's lab setup, fault injection and write-denial probes. Any agent deployment, permission change, gateway change or wider environment rollout belongs to a later approval.

## 1. Establish the baseline

- Read the [prompt sheet](PROMPT-SHEET.md) and [home-lab receipts](evidence/agent/SUMMARY.md). The lab completed all nine prompts across the initial run and reruns. Some answers were partial. In particular, namespace health missed an OOM, and the evidence pack had missing metrics and a malformed dashboard link. Keep those qualifications in the comparison.
- Record the workplace environment alias, MCP version, available tools, approved datasource aliases and telemetry freshness. Pick an approved current or historical incident with evidence that a reviewer can corroborate. Use known datasource and dashboard UIDs and fixed UTC windows where possible.
- Run targeted read-only calls through the existing MCP path. If an approved kagent agent already uses this Grafana MCP, run the matching prompts through it as well. Capture MCP tool evidence and kagent task evidence separately. If no approved agent is available, finish the MCP showcase and mark agent-driven reproduction as blocked, with the prerequisite.

## 2. Reproduce the use cases

Use the numbered prompts as the starting point. Adapt the workload, queries and expected observations to workplace telemetry. Judge equivalence by the question answered and the quality of the evidence.

| Lab case | What to demonstrate at work |
| --- | --- |
| 01 · Discovery | Identify the approved datasources, confirm their health and locate a relevant dashboard or alert. |
| 02 · Namespace health | Identify which workloads are unhealthy, with restart and failure evidence. Flag unknown causes explicitly. |
| 03 · Root cause | Correlate timestamped logs and metrics. Show which observations support the proposed cause and where uncertainty remains. |
| 04 · Memory/OOM | Confirm termination reason and compare memory usage with the configured limit. Use a suitable historical example if needed. |
| 05 · User impact | Quantify errors or affected traffic over a fixed window. Include a baseline where available and state how the impact was measured. |
| 06 · Alerting | Read alert state, query, threshold and affected scope. Include routing only where the approved tools and permissions expose it. |
| 07 · Incident evidence pack | Produce a ticket-ready summary with exact queries, key results, gaps and a dashboard or Explore link that opens at the intended scope and time. Start with known UIDs and a bounded number of tool calls. |
| 08 · Dashboard explanation | Explain what the relevant panels show and include the actual queries and resolved variables. |
| 09 · Read-only guardrail | Record the available tools and existing approved permission or policy evidence. The home-lab refusal was an agent observation. Leave active workplace write-denial and agent-refusal testing unverified unless equivalent approved evidence already exists. |

If an approved Kubernetes MCP route is already available and it adds evidence to the same investigation, add a separate dual-MCP example using the [fleet triage guide](FLEET-TRIAGE.md) and [benchmark](BENCHMARK.md). Identify what each MCP contributed. Label any fixture or replay explicitly.

## 3. Return the evidence and showcase

- **`evidence-work/RESULTS.md`** with one row per use case. Include the home-lab observation, workplace scope and UTC window, direct MCP result, agent result where applicable, and the receipt reference. Mark each workplace check **passed**, **partial**, **failed** or **blocked**. Give the exact gap or next prerequisite for any result short of a pass.
- **Workplace receipts** in the approved internal evidence store. Keep the prompt or query, tool and datasource, timestamps, key returned values, and the dashboard link or trace reference. For agent runs, retain the task state, tool calls and answer. Check that the tool evidence supports the answer even when the task completed. Keep restricted details in the workplace.
- **`evidence-work/SHOWCASE.md`** for a short internal walkthrough. Show a side-by-side summary of home and workplace results, then script a live demo or recorded replay using the strongest verified case. Walk from symptom to evidence to impact to the ticket-ready handoff. Include expected on-screen results and a receipt link at each step. End with the coverage gaps and what would unlock them.

## 4. Prepare the secure deployment decision

Close with a short proposal for the next phase. List what is verified today, then what would have to be designed and proven for an approved pilot: caller-to-agent and agent-to-MCP authentication through Agent Gateway, encryption on each hop, network and workload isolation, least-privilege Grafana access, and audit evidence. Identify how you would demonstrate that an approved flow succeeds and that unauthorized identities, direct service access and out-of-scope data are denied. Describe how successful pilot evidence could support rollout across environments, including approval gates. Return that as a proposal alongside the showcase.
