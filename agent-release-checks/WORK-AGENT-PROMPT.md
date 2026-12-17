# Prompt for the work agent

You are adding release checks for the kagent agents we deploy with Flux (kagent 0.10.7).
Read `README.md` in this folder first.

1. In our agents repo, run `eval/gen_checks.py` against the prod overlay to create one
   `checks/<agent>.yaml` per agent. Commit them.
2. For each file, fill in every `TODO`:
   - one question per skill that only that working skill answers well, with phrases to expect
     and phrases that mean the skill was missing;
   - one read-only question per tool, with `expect_tool_call: <tool>`. Never a question that
     would make the agent change anything.
   Keep `ping.expect_exact` only if the agent's prompt lets it answer with one word.
3. Run `eval/agent_eval.py` against pre-prod (port-forward the controller). Fix questions until
   every agent passes, and note any agent whose answers vary.
4. Add the smoke Job to the release as described in README step 3, apply
   `flux/platform/smoke-rbac.yaml`, and add the `agent-checks` Kustomization to each cluster.
   Replace every `WORK:` value. Run it once and send back the Job log.
5. Report: agents covered, any skill or tool with no good question, and anything that differed
   from 0.10.7 behaviour described in README.

Do not put credentials, internal hostnames or ticket numbers in this repo's files.
