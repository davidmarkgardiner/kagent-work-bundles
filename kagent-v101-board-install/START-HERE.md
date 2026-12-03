# Work-agent handoff for the kagent v1.0.1 board review

**Goal.** Verify the exact Go-only v1.0.1 and Agent Substrate v1.0.0 deployment proposed for private AKS. Return evidence the board can use to approve an image import and a scoped nonproduction pilot.

1. Read the [board brief](README.md), [image register](IMAGE-REGISTER.csv), [security review](SECURITY-REVIEW.md), and [lab evidence](LAB-EVIDENCE.md). Select the approved PostgreSQL and S3-compatible storage path first. Record the service and support owner for each. The 11-image candidate assumes both external services and a pre-created bucket.
2. Render the pinned charts in the work environment. Record additional images from hooks, init containers, generated WorkerPools and runtime-selected Actors. Resolve the architecture-specific manifest to a digest across each internal import. Also inventory the Helm artifacts, node runtime assets such as gVisor, CRDs, and any add-on images outside the application count.
3. Run Wiz on the exact imported digests. Compare Critical and High results with [the public scan evidence](HIGH-CRITICAL-FINDINGS.csv). Record the vendor fix, affected path, compensating control, residual impact and likelihood, owner, expiry, and approval status for each outstanding finding. Keep internal evidence inside the workplace.
4. Start with read-only checks on AKS. Use a change-approved nonproduction deployment for active validation. Confirm installer and certificate API compatibility, then exercise one Go Actor through create, Ready, invoke, suspend and resume. Prove the session survives a snapshot round trip through the approved object store. Check that the controller, database and object store remain reachable through their intended paths under default-deny policies.
5. Verify isolation. Only approved identities can use the controller and AgentGateway routes. Approved agents can call approved MCP tools, and direct or unauthorized access is rejected. Verify effective destination rules after resolution and, where redirects are followed, on each new destination. Review the exact certificate, secret and node-privilege requirements on the rendered v1.0.1 workloads. Confirm the workplace Istio mode and policy coverage at each hop, including the Actor egress gateway.
6. Return an approval pack with status **Passed**, **Failed**, or **Unverified** for each gate, plus the installed digests, route and policy revisions, allowed and denied test results, and a rollback decision. Retain the existing 0.x installation and its database until the fresh v1.0.1 pilot passes. Scope any later cutover separately.

## Read-only discovery starting point

Use an explicitly selected context and verify the display matches the intended AKS cluster.

```bash
CTX=your-approved-aks-context
kubectl --context "$CTX" version
kubectl --context "$CTX" api-resources --api-group=certificates.k8s.io
kubectl --context "$CTX" get crd
kubectl --context "$CTX" get daemonsets,deployments,sts,jobs -A
kubectl --context "$CTX" get networkpolicy -A
```

Check completed Jobs as well as long-running workloads. Inspect the image digests from the actual pod status and the Actor/runtime configuration. Actor images can be absent from the pod image list. [Upstream installation guide](https://kagent.dev/docs/kagent/latest/setup/installation/) · [Upstream 0.x migration guidance](https://www.kagent.dev/docs/kagent/latest/operations/upgrade-from-0x/)
