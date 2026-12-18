# Addendum: the agent doctor

When an agent stops passing its health checks, the monitor opens a GitLab ticket and asks a second
agent, the **agent doctor**, to find out why. The Grafana alert still fires, independently.

```
monitor (checks every minute)
  agent fails for 5 minutes ──> Grafana alert (as before)
                            └─> GitLab ticket with the facts
                                  └─> asks the agent doctor (read-only: Kubernetes, Grafana, GitLab)
                                        └─> findings added to the ticket
  agent passes again ─────────> ticket commented and closed
```

## Who does what

- **The monitor opens, updates and closes the tickets**, and decides when an agent is fixed by running
  the same checks again. It is plain code (`monitor/incidents.py`), so a ticket still appears when the
  model, kagent or the doctor is the thing that broke.
- **The doctor only reads and answers.** It has no write access to the cluster, Grafana or GitLab. Its
  instructions are `flux/doctor/RUNBOOK.md`: how an agent is put together, what each failed check means,
  known faults, and the format of the answer (likely cause, evidence, ruled out, suggested fix). Add a
  line under "Known faults" each time you learn one.
- **It doesn't repair anything yet.** See "Next steps".

The doctor can be your existing central triage agent: set `DOCTOR_AGENT=namespace/name`, and give that
agent the runbook and the read-only tools.

## Rules built in

| Rule | Why |
|---|---|
| One open ticket per failing agent, found again after a monitor restart | No duplicates |
| 3 or more agents failing the same check together share one ticket | Usually one shared cause |
| At most 10 new tickets a day per cluster (`MAX_TICKETS_PER_DAY`); the alert still fires | A bad day doesn't flood the board |
| A ticket a person closes is not reopened while that failure lasts (a monitor restart forgets this) | That was their decision |
| If the doctor fails or takes over 10 minutes, the ticket says so and lists the first commands to run | Never a silent gap |
| The doctor isn't asked about itself | It can't answer |
| Known shapes of keys and tokens are removed before posting | Logs leak secrets. This is a safety net, not a guarantee: keep the project private |
| GitLab commands, mentions and images in log or model text are disabled | A log line containing `/close` would otherwise close the ticket. Confirmed on a real GitLab |

## Install

1. The monitor must be running: see `AGENT-MONITORING.md`. CI now also copies `monitor/incidents.py` into
   the release's `monitor/` folder.
2. **GitLab:** create a project access token for the ticket project only (Reporter role, `api` scope). Put
   it in the Secret `agent-monitor-gitlab`, key `GITLAB_TOKEN`, in the `kagent` namespace, the way you
   deliver other secrets. Set `CLUSTER_NAME`, `GITLAB_URL` and `GITLAB_PROJECT` in `monitor.env`. Without the Secret,
   the monitor only does metrics.
3. **Doctor:** set the `WORK:` values in `flux/doctor/`: the ModelConfig, and the names of your Grafana
   and GitLab MCP servers and their read-only tools. Then add the `agent-doctor` Kustomization from
   `flux/cluster.yaml`. Use a different model or route from the other agents if you can.
4. **Network:** the monitor needs to reach GitLab. MCP traffic should use your agentgateway routes.
5. **Run the drill** below.

`flux/doctor/k8s-tools.yaml` runs a separate Kubernetes tool server whose service account can't read
Secrets or change anything. kagent's default tool server is cluster-admin, so don't use it here. If you
already have a read-only Kubernetes MCP server, use that.

## The drill: a smoke test that fails on purpose

```sh
KUBE_CONTEXT=<non-prod> flux/drill/drill.sh break   # an agent that asks for a tool nobody offers
# after about 5 minutes: alert, ticket, findings
KUBE_CONTEXT=<non-prod> flux/drill/drill.sh fix     # ticket closes within a minute or two
```

Run it after installing, and after any change to the monitor, the doctor or GitLab. Remove the
`release-drill` agent afterwards.

## What was tested

On kind with kagent 0.10.7, a real GitLab 19.7 (a throwaway local one), the real Grafana MCP server, and
the read-only Kubernetes tool server. Tickets were set to open after 90 seconds to save time.

| Case | Result |
|---|---|
| Drill: break | Ticket opened with the failed check and error; the doctor called Kubernetes, Grafana and GitLab tools and its answer was posted |
| Drill: fix | Ticket commented and closed |
| Fixed one fault, but another remained (a bad model key) | Ticket correctly stayed open |
| The doctor's model was down | Ticket still opened, saying the doctor couldn't investigate and why |
| Three real faults at the same time | A ticket each |
| Hostile text (`/close`, `/title`) posted to a ticket | Without protection, GitLab closed and renamed the ticket. With it, nothing happened |
| Doctor's Kubernetes rights | `auth can-i`: logs yes; Secrets, patch and delete no |
| Logic (grouping, cap, restart, duplicates, secret removal) | Unit tests |

The wiring cases above used a scripted stand-in for the doctor's model. The next section used a real one.

Not tested: your GitLab MCP server (the lab used a small stand-in), agentgateway, network policies and a
work cluster.

## How good are the diagnoses?

Five faults, three runs each, on `glm-4.5-flash`, a small free model. **11 of 15 runs found the right
cause, 1 was half right, and 3 gave no answer within the 10-minute limit.**

| Fault | Right cause | Notes |
|---|---|---|
| Node restarted, `skills-init` stuck | 3 of 3 | Already listed in the runbook. Right fix each time |
| Skill version that doesn't exist | 3 of 3 | The error it was given didn't say why; it found the cause in the logs |
| Agent names a tool the server doesn't offer | 2 of 3 | 1 timed out. The error it was given names the tool |
| Wrong model address (a typo in the host name) | 2 of 3 | The third missed the typo and blamed a service that was down. Only 1 of 3 suggested an address that exists |
| Invalid model key | 1 of 3 | 2 timed out. The error it was given says the key is wrong |

- **Speed:** answers took 1.5 to 6.5 minutes, typically about 2.5.
- **The timeouts:** the doctor made 22 to 25 tool calls and never stopped to answer. It also ignored the
  12-call limit in 7 of the 12 runs that did answer. The ticket still opens, and says that the doctor
  didn't answer.
- **Wasted calls:** it often passed `kagent/release-drill` as an object's name, and kept retrying GitLab,
  which was switched off for these runs. Runbook steps 6 to 8 and the "only name a service, tool or
  version that you saw exists" rule were added because of this, **after** the scoring. They have not been scored.
- **Found and fixed first:** `k8s_get_events` returned 866 KB, more than the model could take in, and the
  first run failed. The doctor no longer has that tool; describing an object shows its own events.

This is 15 runs on one small model, judged by reading each answer against the known cause. Treat the
"Likely cause" as a good lead and check the "Suggested fix" before acting on it.

## For the work agent

1. Install on one non-prod cluster, after David approves.
2. Score the doctor with your own model before anyone relies on it. Cause each fault below, and compare its
   "Likely cause" and "Suggested fix" with the known answer. Run each three times, and record the results.

   | Fault to cause | Right answer |
   |---|---|
   | Agent names a tool the server doesn't offer (the drill) | That tool name is wrong or was removed |
   | ModelConfig with an invalid key | The model key is rejected (401) |
   | ModelConfig with a typo in the address | The address is misspelled, and what it should be |
   | Skill pointing at a version that doesn't exist | `skills-init` can't fetch that version |

3. Report how often it was right, how often it gave no answer, how long it took, and the tokens used.

## Next steps, not built

- **One safe repair:** restart a stuck agent once, with a limit, then let the checks decide. Only after the
  diagnosis has proved reliable.
- **Config fixes as merge requests** for a person to approve.
