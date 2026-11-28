# Production readiness: local comparison

This TEST-mode tool reads current local files, without rendering or contacting a cluster. It compares declared controls
with the cited versioned profiles; it cannot attest that anything is ready to deploy. David approved the naming convention on 27 Nov 2026.

From the repository root, use a separate existing output directory:

```sh
mkdir -p build/readiness-output
python3 tools/readiness/compare.py templates/secure-0.9
python3 tools/readiness/scan.py templates/secure-0.9 --out build/readiness-output
```

The comparator accepts the exact supported Flux and Argo declarations for kagent 0.9.0 and 1.0.1, with compatible
Agent APIs and declared Deployment or Substrate runtime. Unreadable, malformed, ambiguous and unsupported inputs are
incomplete. The output directory must be outside the target and cannot traverse links; reports are written only there.

The scanner writes `gap-report.json` and `gap-report.md` with the same ordered findings, including rule, relative file,
line, severity, evidence, fix and classification. `additive-safe` is reserved for additions that cannot change access
or identity; `breaking` requires a change to enforcement or identity; `needs-a-human` needs owner triage. No changes
are made to the target. Exit 0 means a bounded scan with no findings, 1 means findings, and 2 means incomplete or error.
Incomplete inputs with a safe output path produce an incomplete report; an unsafe output path is refused.

Coverage and unknowns appear alongside findings. Effective authorization, admission, controller behavior, CNI
implementation, encryption, peer validation, plaintext rejection and token validation remain work-unverified. A JWT
policy is not TLS, and an HTTP application URL does not alone prove plaintext transport. Refer to the
<a href="skills/production-readiness/SKILL.html">production-readiness skill</a> for the ordered phases and see [Close, review and promote](readiness-close.md)
for the local close command, worked fixtures and promotion handoff.

This static interpretation uses [Istio API 1.31.4](https://github.com/istio/api/blob/1.31.4/security/v1beta1/peer_authentication.proto)
and [agentgateway v1.7.0](https://github.com/agentgateway/agentgateway/blob/v1.7.0/controller/api/v1alpha1/agentgateway/agentgateway_policy_types.go),
checked 2026-11-27 by Kubernetes security and encryption, Istio and mesh, and kagent specialists. These sources do not
establish runtime evidence for any target.
