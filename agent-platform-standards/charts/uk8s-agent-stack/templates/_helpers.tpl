{{- define "stack.gatewayUrl" -}}
https://{{ required "model.gatewayHost is required" .Values.model.gatewayHost }}
{{- end -}}

{{- define "stack.probeProvider" -}}
issuer: {{ required "gateway.probeIssuer is required" .Values.gateway.probeIssuer | quote }}
audiences:
  - {{ .Values.gateway.probeAudience | quote }}
jwks:
  remote:
    url: {{ required "gateway.probeJwksUrl is required" .Values.gateway.probeJwksUrl | quote }}
{{- end -}}

{{- define "stack.actorProvider" -}}
issuer: {{ required "gateway.actorIssuer is required" .root.Values.gateway.actorIssuer | quote }}
audiences:
  - {{ .audience | quote }}
jwks:
  remote:
    url: {{ required "gateway.actorJwksUrl is required" .root.Values.gateway.actorJwksUrl | quote }}
{{- end -}}

{{- define "stack.route" -}}
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: {{ .name }}
  namespace: {{ .root.Release.Namespace }}
spec:
  parentRefs:
    - name: uk8s-stack-gateway
      sectionName: https
  hostnames:
    - {{ .root.Values.model.gatewayHost | quote }}
  rules:
    - matches:
        - path:
            type: PathPrefix
            value: {{ .path | quote }}
      backendRefs:
        - group: agentgateway.dev
          kind: AgentgatewayBackend
          name: {{ .name }}
{{- end -}}
