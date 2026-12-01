# Managed kagent Agent proof

Observed on 1 December 2026 in the disposable kind cluster. The excerpts below preserve the actual skill fetch checks, Deployment mount, A2A result, and runtime-tool witness. Fixture network addresses and unrelated HTTP logs are omitted.

## Fetch through Agent Gateway v1.8.1

```text
PASS gateway advertises MCP Skills
PASS listed reviewed skill grafana-chaos-incident-triage
PASS skill metadata, fetched bytes and reviewed SHA-256 agree
PASS prepared mounted-skills/grafana-chaos-incident-triage/SKILL.md
```

## Read-only mount on the managed Agent

```json
{
  "image": "ghcr.io/kagent-dev/kagent/app:0.10.1",
  "skillsFolder": "/skills",
  "mount": {
    "mountPath": "/skills",
    "name": "mcp-verified-skill",
    "readOnly": true
  }
}
```

## Terminal A2A result

```json
{
  "agent": "mcp-skills-proof",
  "ok": true,
  "text": "SKILL_MOUNT_PROVED: grafana-chaos-incident-triage",
  "reply_source": "artifact",
  "elapsed_ms": 1000
}
```

## Model fixture witness

```text
REQUEST runtime tool skills for grafana-chaos-incident-triage
PASS model received full reviewed skill in tool result sha256=564df2daaeb0f05dbc547e7bd4e9c24e1173b11aafdb75f2d303d4bba7761dad
PASS mounted /skills content matches the MCP-fetched digest 564df2daaeb0f05dbc547e7bd4e9c24e1173b11aafdb75f2d303d4bba7761dad
PASS real kagent invocation called the native skill tool and returned the reviewed contents to the model fixture.
```
