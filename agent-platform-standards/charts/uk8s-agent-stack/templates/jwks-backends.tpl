{{- range $which := list "probe" "actor" }}
{{- $backend := index $.Values.gateway (printf "%sJwksBackend" $which) | default dict }}
{{- if $backend.host }}
---
apiVersion: agentgateway.dev/v1alpha1
kind: AgentgatewayBackend
metadata:
  name: {{ printf "uk8s-stack-%s-jwks" $which }}
  namespace: {{ $.Release.Namespace }}
spec:
  static:
    host: {{ $backend.host | quote }}
    port: {{ $backend.port | default 443 }}
  policies:
    tls:
      sni: {{ $backend.sni | default $backend.host | quote }}
      caCertificateRefs:
        - kind: ConfigMap
          name: {{ required (printf "gateway.%sJwksBackend.caConfigMap is required" $which) $backend.caConfigMap | quote }}
          key: {{ $backend.caKey | default "ca.crt" | quote }}
{{- end }}
{{- end }}
