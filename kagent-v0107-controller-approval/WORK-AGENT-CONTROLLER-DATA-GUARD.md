# Verify the controller data guard on AKS

Deploy and test a scoped Agent Gateway request validation policy on the workplace non-production canary. Return the evidence below for the controller approval decision. Keep workplace names, manifests, logs and test results in the workplace environment.

## 1. Map the data path

Trace **API caller → Agent Gateway → agent → controller → affected JSON reader**. Document which HTTP route and backend each hop uses, including session traffic and any tool responses the agent can carry forward. Check the rendered agent's controller address and the effective network and mesh policies. The default kagent Go configuration includes an internal controller service address. Establish which controller operation uses the affected parser and which fields can reach it through read-only code or configuration review. If that link is unknown, record it as unknown.

## Block an unused operation

Use [controller-route-deny.yaml](controller-route-deny.yaml) if the affected operation can be disabled entirely. Replace the namespace and HTTPRoute name. Set `sectionName` to the name of the rule that matches only the operation being blocked. The policy denies every request selected by that rule. It applies to requests traversing Agent Gateway. If the installed API lacks named rule targeting, isolate the operation on a dedicated HTTPRoute and remove `sectionName` from the policy to target that whole route.

Before applying, use server-side dry-run and check the effective route matches and rewrites. Confirm that other hostnames, gateway routes and direct connections cannot reach the blocked operation. On the approved canary, verify that a benign request with valid credentials returns HTTP 403 and never reaches the controller, and that normal agent and session traffic still works. Record the policy status, route match and redacted evidence. Remove this policy through the usual deployment process if it interrupts required traffic.

If the operation is required, use the body-validation option below instead. Keep the finding open until the team has verified that the block covers all relevant paths or deployed a patched controller.

## 2. Deploy the guard on a canary

Apply a route-scoped `AgentgatewayPolicy` with `traffic.extProc` to the controller-bound HTTP route, where that hop traverses Agent Gateway. If the gateway handles only the public API-to-agent hop, an ingress guard can narrow input there. Cover any agent-to-controller path separately. If outside data has no business reaching a controller operation, deny or omit that operation from exposed routes.

ExtProc requires an approved gRPC validator service. The policy sends the body to the validator. Configure the validator to allow only the expected JSON fields and types, enforce bounded size and nesting, and reject malformed, unsupported or incomplete bodies. For fields that carry embedded structured data to the controller, validate the decoded structure or exclude the field. Require a complete body verdict before forwarding, including when the processor closes its stream early. Keep access controls in place and avoid recording raw request bodies.

Confirm the live CRD and version support, substitute the canary resources below, and run server-side dry-run before applying. Capture the existing effective policy for rollback. Attach to a dedicated canary route and verify the policy status and live route.

```yaml
apiVersion: agentgateway.dev/v1alpha1
kind: AgentgatewayPolicy
metadata:
  name: controller-canary-data-guard
  namespace: CANARY_ROUTE_NAMESPACE
spec:
  targetRefs:
    - group: gateway.networking.k8s.io
      kind: HTTPRoute
      name: CANARY_CONTROLLER_ROUTE
  traffic:
    extProc:
      backendRef:
        name: CANARY_VALIDATOR_SERVICE
        namespace: CANARY_ROUTE_NAMESPACE
        port: 9000
      failureMode: FailClosed
      processingOptions:
        requestBodyMode: Buffered
        responseBodyMode: None
        allowModeOverride: false
```

If the route or processor is unsupported, report the dependency and keep the finding open pending an equivalent enforced control or a patched controller. Roll back via the normal deployment process if the canary disrupts valid traffic. Keep the test route isolated if the guard is removed.

## 3. Run harmless checks and capture evidence

| Check | Passing evidence |
| --- | --- |
| Approved caller sends a normal small request with a correlation ID | Expected response, validator allow decision, correlated receipt on the expected upstream route |
| Approved caller sends a small schema-invalid request with an unexpected inert field | Gateway or validator returns a rejection. Correlated upstream access logs or a canary receiver show the rejected request was never forwarded |
| Validator unavailable, or closes without a complete body verdict | Request rejected and no upstream receipt in either case. If an early clean close allows forwarding in the installed version, the guard fails this test until that behavior is covered |
| Access from an unapproved namespace and from an approved agent on any direct controller route | Unapproved access is denied. Approved direct routes are either limited to platform-controlled inputs at the affected reader or have equivalent validation. Verify route coverage with network policy, route and upstream evidence |
| Ordinary canary agent workflow | Valid agent invocation and controller session operations still work |

Use ordinary requests and benign markers. Report the controller and proxy digests, policy and route status, source and destination workload identities, UTC timestamps, expected and observed results, and redacted log or trace references. An HTTP rejection alone does not show where the request ended.

## 4. Give the board a disposition

Treat this as a compensating control only when the team can show that every path from untrusted data to the affected reader is either prevented or validated before the data arrives. Keep the finding open if a direct path bypasses the guard, the parser path is unknown, or any canary check fails. A controller image with the fixed dependency remains the permanent fix. If the evidence supports a temporary exception, record the owner, expiry and patch plan.

[Agent Gateway ExtProc](https://agentgateway.dev/docs/kubernetes/latest/documentation/traffic-management/extproc/) · [Policy targeting](https://agentgateway.dev/docs/kubernetes/latest/documentation/about/policies/target-merge/) · [kagent controller address](https://github.com/kagent-dev/kagent/blob/v0.10.7/go/core/internal/controller/translator/agent/manifest_builder.go#L401-L408) · [Vendor advisory](https://github.com/go-openapi/swag/security/advisories/GHSA-xh24-9qpg-8w28)
