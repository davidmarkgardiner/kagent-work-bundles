{{- define "stack.gatewayUrl" -}}
https://{{ required "model.gatewayHost is required" .Values.model.gatewayHost }}
{{- end -}}

{{/*
JWKS source for one issuer. A backend (host, port, path, caConfigMap) is the supported way to fetch keys served
with a private CA, such as the API server's service-account keys (cluster CA) or the Substrate IdP (service DNS
CA): the controller fetches them through an AgentgatewayBackend whose TLS policy names the CA (STACK-07). A plain
url needs a publicly trusted certificate.
*/}}
{{- define "stack.jwks" -}}
{{- if .backend.host }}
remote:
  backendRef:
    group: agentgateway.dev
    kind: AgentgatewayBackend
    name: {{ printf "uk8s-stack-%s-jwks" .which }}
  jwksPath: {{ required (printf "gateway.%sJwksBackend.path is required" .which) .backend.path | quote }}
{{- else }}
remote:
  url: {{ required (printf "gateway.%sJwksUrl or gateway.%sJwksBackend is required" .which .which) .url | quote }}
{{- end }}
{{- end -}}

{{/*
Actor-facing tool routes use their own host: kagent injects one actor credential per destination host, so the model
route and an MCP route with different audiences on one host made the test agent "conflicting credentials ... header
authorization" (Compatible=False) on the first chart install (lab proof cluster, 28 Nov 2026).
*/}}
{{- define "stack.toolsUrl" -}}
https://{{ required "gateway.toolsHost is required" .Values.gateway.toolsHost }}
{{- end -}}

{{- define "stack.probeProvider" -}}
issuer: {{ required "gateway.probeIssuer is required" .Values.gateway.probeIssuer | quote }}
audiences:
  - {{ .Values.gateway.probeAudience | quote }}
jwks:
  {{- include "stack.jwks" (dict "which" "probe" "backend" (.Values.gateway.probeJwksBackend | default dict) "url" .Values.gateway.probeJwksUrl) | nindent 2 }}
{{- end -}}

{{- define "stack.actorProvider" -}}
issuer: {{ required "gateway.actorIssuer is required" .root.Values.gateway.actorIssuer | quote }}
audiences:
  - {{ .audience | quote }}
jwks:
  {{- include "stack.jwks" (dict "which" "actor" "backend" (.root.Values.gateway.actorJwksBackend | default dict) "url" .root.Values.gateway.actorJwksUrl) | nindent 2 }}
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
      sectionName: {{ .section | default "https" }}
  hostnames:
    - {{ .host | default .root.Values.model.gatewayHost | quote }}
  rules:
    - matches:
        - path:
            type: PathPrefix
            value: {{ .path | quote }}
      backendRefs:
        {{- if .service }}
        - group: ""
          kind: Service
          name: {{ .service.name }}
          namespace: {{ .service.namespace }}
          port: {{ .service.port }}
        {{- else }}
        - group: agentgateway.dev
          kind: AgentgatewayBackend
          name: {{ .name }}
        {{- end }}
{{- end -}}