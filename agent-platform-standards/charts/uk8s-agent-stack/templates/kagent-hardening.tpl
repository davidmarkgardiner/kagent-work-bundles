{{- /*
Chart-path hardening (docs/STACK.md "Hardening"), both on by default.

STACK-15 kagent fence (hardening.kagentFence): ingress only, in the kagent namespace. One policy isolates every kagent
pod of this release (controller, UI, kagent-tools when enabled; selected by app.kubernetes.io/name and instance, so the
Substrate worker pool pod and the readiness hook pods are not selected). uk8s-stack-controller (controller-network.tpl)
admits the controller's callers; nothing admits the UI (kubectl port-forward enters the pod through the kubelet, which
NetworkPolicy does not see); kagent-tools admits only the controller. PostgreSQL lives in the release namespace and is
fenced there (uk8s-stack-kagent-postgres plus Substrate's own policies).

STACK-16 controller mTLS (hardening.controllerMtls): the controller pod carries an Istio sidecar (kagent.controller
podLabels istio.io/rev and podAnnotations, written by scripts/stack/values.py), the agent routes name the controller
Service (agentgateway's Istio integration originates mutual TLS only to a Service it can see), and this
AuthorizationPolicy refuses /agents/* unless the caller is the app listener's or the stack gateway's mesh identity. The
sidecar stays PERMISSIVE on 8083 because Substrate's egress (the runtime callbacks) and the UI are outside the mesh; a
plaintext /agents/* request has no principal and is refused with 403, which also refuses an agent sandbox's A2A call to
another agent through Substrate's egress (F3).
*/ -}}
{{- if .Values.hardening.kagentFence }}
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: uk8s-kagent-fence-default-deny
  namespace: kagent
  labels:
    app.kubernetes.io/part-of: uk8s-kagent-fence
spec:
  podSelector:
    matchLabels:
      app.kubernetes.io/instance: {{ .Release.Name }}
    matchExpressions:
      - key: app.kubernetes.io/name
        operator: In
        values: [kagent, kagent-tools]
  policyTypes: [Ingress]
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: uk8s-kagent-fence-tools
  namespace: kagent
  labels:
    app.kubernetes.io/part-of: uk8s-kagent-fence
spec:
  podSelector:
    matchLabels:
      app.kubernetes.io/name: kagent-tools
      app.kubernetes.io/instance: {{ .Release.Name }}
  policyTypes: [Ingress]
  ingress:
    - from:
        - podSelector:
            matchLabels:
              app.kubernetes.io/name: kagent
              app.kubernetes.io/instance: {{ .Release.Name }}
              app.kubernetes.io/component: controller
      ports:
        - protocol: TCP
          port: 8084
{{- end }}
{{- if .Values.hardening.controllerMtls }}
{{- $labels := .Values.kagent.controller.podLabels | default dict }}
{{- if not (index $labels "istio.io/rev") }}
{{- fail "hardening.controllerMtls needs kagent.controller.podLabels.istio.io/rev (scripts/stack/values.py writes it), or set hardening.controllerMtls=false" }}
{{- end }}
{{- $td := .Values.hardening.trustDomain }}
{{- $appSa := .Values.hardening.appGatewayServiceAccount | default .Values.gateway.appGatewayName }}
---
apiVersion: security.istio.io/v1
kind: AuthorizationPolicy
metadata:
  name: uk8s-a2a-gateway-only
  namespace: kagent
  labels:
    app.kubernetes.io/part-of: uk8s-controller-mtls
spec:
  selector:
    matchLabels:
      app.kubernetes.io/name: kagent
      app.kubernetes.io/component: controller
  action: DENY
  rules:
    - from:
        - source:
            notPrincipals:
              - {{ printf "%s/ns/%s/sa/%s" $td .Values.gateway.appNamespace $appSa | quote }}
              - {{ printf "%s/ns/%s/sa/%s" $td .Release.Namespace .Values.hardening.stackGatewayServiceAccount | quote }}
      to:
        - operation:
            paths:
              - /agents/*
---
# The readiness agent's route (release namespace) names the controller Service in kagent.
apiVersion: gateway.networking.k8s.io/v1beta1
kind: ReferenceGrant
metadata:
  name: uk8s-stack-readiness-a2a
  namespace: kagent
  labels:
    app.kubernetes.io/part-of: uk8s-controller-mtls
spec:
  from:
    - group: gateway.networking.k8s.io
      kind: HTTPRoute
      namespace: {{ .Release.Namespace }}
  to:
    - group: ""
      kind: Service
      name: kagent-controller
{{- end }}
