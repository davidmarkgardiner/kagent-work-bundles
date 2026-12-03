# kagent v0.9.11 policy and exposure summary

**Approval position.** The proposed controls restrict who can reach the kagent controller and can close the three inbound HTTP/2 findings on the controller and Go agent. The work cluster still needs to demonstrate those controls. **CVE-2026-39821 remains open on both images** until outbound destination enforcement is verified or patched images are deployed.

Scope is the Go-only kagent deployment on private AKS, with the UI and bundled kagent tools omitted, approved PostgreSQL, and AgentGateway using JWTs or Microsoft Entra workload identities. These are proposed work controls. The verification below reflects the home lab and local dry-runs.

See the [v1.0.1 upgrade comparison](KAGENT-V1.0.1-UPGRADE-COVERAGE.md) for what the upgrade covers and the remaining approval scope.

## What each policy blocks and what stays open

| Control | What it blocks or enforces | What stays open or still needs checking |
|---|---|---|
| [Controller NetworkPolicy](policies/controller-ingress.yaml) | Allows TCP traffic to the selected controller pods on the API port from the exact approved proxy pods. Other pod traffic is denied when no other matching policy permits it. | The authenticated operator path via the proxy stays open. Check overlapping policies, direct Service and pod paths, and privileged access such as port-forward separately. |
| [Optional agent exception](policies/controller-agent-exception.yaml) | Opens the controller API only to the selected agent pods in the approved namespace. | Apply only for a verified direct callback. Those pods gain a direct path, so verify callback authentication and restrict who can deploy or relabel workloads with access. |
| [Istio mTLS and authorization](policies/istio-controller.yaml) | Requires mesh mTLS and admits only the listed Kubernetes service accounts on the controller port, subject to effective Istio policy. | The listed identities can still connect. Check injection and policy scope on the actual path. AgentGateway continues to authenticate and authorize application callers separately. |
| [Istio and AgentGateway backend protocol](policies/istio-controller.yaml) | Where Istio Envoy makes the upstream connection, the Service declares `appProtocol: http` and the DestinationRule disables HTTP/2 upgrades and protocol forwarding. Where AgentGateway makes the connection, its optional policy pins the backend to `HTTP1`. | HTTP/2 may stay enabled on the front door when it terminates there. Check alternate backend listeners and direct paths. Keep genuine gRPC traffic on separate required ports. [AgentGateway policy](policies/agentgateway-controller-http1.yaml) |
| [Kyverno Service guardrail](policies/kyverno-controller-service.yaml) | Checks that the named controller Service is `ClusterIP` and its controller port declares `appProtocol: http`. Audit reports drift. Enforce can reject invalid changes after validation. | The rule checks configuration at admission. Verify the actual application-facing protocol separately. |
| Egress and destination enforcement | The proposed deny-by-default egress design allows only required destinations. An approved proxy must enforce the final destination, including after redirects. | The controller templates cover ingress. Work must verify its effective egress policy and final destination enforcement for approved dependencies. [Egress guidance](AKS-CONTROLLER-CONTROLS.md) |

## Which Wiz findings can go green

| Status | Finding | Evidence needed at work |
|---|---|---|
| 🟢 **Covered on tested home-lab listeners** | **CVE-2026-78663** (Wiz Critical), **CVE-2026-78659**, and **CVE-2026-97032** | Verify the deployed digests and that the application-facing path and reachable alternate listeners on both images cannot negotiate the affected inbound HTTP/2. Test through the real gateway and check direct paths. Leave a reachable affected listener open for remediation. |
| 🔴 **Open on both images** | **CVE-2026-39821** (Wiz Critical) | Verify that the workload and any approved proxy enforce the same canonical destination at connection time, including redirects, or deploy patched images. Inbound HTTP/1.1 and caller identity do not address this outbound check. |
| 🔴 **Open pending individual review** | Other Wiz rows, including HTTP/2 client or reverse proxy behavior, gRPC and parsers, and build provenance | Confirm whether the affected feature is reachable in the deployed images or used in the build, then record the applicable control or fix per row. An approved caller or upstream remains a possible source of input. |
| ⬜ **Outside the proposed deployment** | UI and bundled tool image findings | Confirm the workloads and alternate routes are absent. Inventory any independently deployed NGINX separately. |

The [Wiz matrices](KAGENT-V0.9.11-WIZ-RISK-MATRICES.md) retain all 37 findings. The two controller NetworkPolicies and the AgentGateway policy passed server dry-run on local Kind. Workplace traffic, installed Istio and Kyverno schemas, and runtime enforcement still need verification.

**Start with the [work-agent handoff](START-HERE.md)** for the evidence to return. Use the [AKS runbook](AKS-CONTROLLER-CONTROLS.md) for inventory, rollout, protocol checks and rollback.
