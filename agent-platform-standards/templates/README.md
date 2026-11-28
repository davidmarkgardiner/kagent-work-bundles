# Templates

The [secure-by-default agent template](agent/README.md) is a starting set of manifests for one new agent: its namespace,
worker pool, harness, model, tool server, Agent, network policies and mesh policies, with placeholders for every
environment value. It has not run on any cluster; its README says what each control does and what is still unknown.

Each directory under `templates/` is checked as an agent set by `tools/check_manifests.py`.

Version-specific static references: [kagent 0.9](secure-0.9/README.md) and
[kagent 1.0](secure-1.0/README.md). These are comparison fixtures, not installation instructions.
