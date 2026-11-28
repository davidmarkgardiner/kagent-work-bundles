{{- if or (ne .Release.Name "substrate") (ne .Release.Namespace "ate-system") }}
{{- fail "Install as release substrate in namespace ate-system to preserve Substrate DNS names" }}
{{- end }}
{{- if ne .Values.model.provider "OpenAI" }}
{{- fail "model.provider must be OpenAI (the supported OpenAI-compatible chat API)" }}
{{- end }}
{{- if .Values.kagent.providers }}
{{- fail "configure the model with model.* and an existing backend Secret" }}
{{- end }}
{{- if and .Values.substrate.rustfs.enabled (ne .Values.substrate.rustfs.existingCredentialsSecret (index .Values "substrate-atelet" "objectStore" "credentialsSecret")) }}
{{- fail "bundled RustFS and atelet must use the same credential Secret" }}
{{- end }}
{{- $model := .Values.model }}
{{- /* Substrate actor tokens name a session (sub "actor/<atespace>/<session>"); the atespace is the agent's namespace,
so a model caller is admitted by its namespace prefix (28 Nov live proof: sub actor/kagent/session-<uuid>). */}}
{{- $actorNamespaces := prepend .Values.gateway.modelActorNamespaces (required "gateway.readinessActorNamespace is required" .Values.gateway.readinessActorNamespace) | uniq }}
{{- $actorRules := list }}
{{- range $actorNamespaces }}
{{- if not (regexMatch "^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$" .) }}
{{- fail "gateway model actor namespaces must be explicit namespace names" }}
{{- end }}
{{- $actorRules = append $actorRules (printf "jwt.sub.startsWith(%s)" (printf "actor/%s/" . | toJson)) }}
{{- end }}
apiVersion: agentgateway.dev/v1alpha1
kind: AgentgatewayParameters
metadata:
  name: uk8s-stack-gateway
  namespace: {{ .Release.Namespace }}
spec:
  istio:
    enabled: true
    caAddress: {{ required "gateway.istioCaAddress must identify istiod" .Values.gateway.istioCaAddress | quote }}
  deployment:
    spec:
      template:
        metadata:
          labels:
            app.kubernetes.io/name: uk8s-stack-gateway
            sidecar.istio.io/inject: "false"
  service:
    spec:
      type: ClusterIP
---
apiVersion: gateway.networking.k8s.io/v1
kind: Gateway
metadata:
  name: uk8s-stack-gateway
  namespace: {{ .Release.Namespace }}
spec:
  gatewayClassName: agentgateway
  infrastructure:
    parametersRef:
      group: agentgateway.dev
      kind: AgentgatewayParameters
      name: uk8s-stack-gateway
  listeners:
    - name: https
      hostname: {{ $model.gatewayHost | quote }}
      protocol: HTTPS
      port: 443
      tls:
        mode: Terminate
        certificateRefs:
          - kind: Secret
            name: {{ required "gateway.existingTlsSecret is required" .Values.gateway.existingTlsSecret | quote }}
      allowedRoutes:
        namespaces:
          from: Same
    - name: https-tools
      hostname: {{ required "gateway.toolsHost is required" .Values.gateway.toolsHost | quote }}
      protocol: HTTPS
      port: 443
      tls:
        mode: Terminate
        certificateRefs:
          - kind: Secret
            name: {{ .Values.gateway.existingTlsSecret | quote }}
      allowedRoutes:
        namespaces:
          from: Same
---
# The tools host resolves to the same gateway pods (the certificate carries both names).
apiVersion: v1
kind: Service
metadata:
  name: {{ .Values.gateway.toolsHost | splitList "." | first | quote }}
  namespace: {{ .Release.Namespace }}
spec:
  type: ClusterIP
  selector:
    gateway.networking.k8s.io/gateway-name: uk8s-stack-gateway
  ports:
    - name: https
      port: 443
      targetPort: 443
---
apiVersion: agentgateway.dev/v1alpha1
kind: AgentgatewayBackend
metadata:
  name: uk8s-stack-model
  namespace: {{ .Release.Namespace }}
spec:
  ai:
    provider:
      openai:
        model: {{ required "model.name is required" $model.name | quote }}
      host: {{ required "model.upstreamHost is required" $model.upstreamHost | quote }}
      port: {{ $model.upstreamPort }}
      pathPrefix: {{ $model.upstreamPathPrefix | quote }}
  policies:
    auth:
      secretRef:
        name: {{ required "model.existingSecret is required" $model.existingSecret | quote }}
    tls: {}
    http:
      requestTimeout: 180s
---
{{ include "stack.route" (dict "root" . "name" "uk8s-stack-model" "path" $model.routePrefix) }}
---
apiVersion: agentgateway.dev/v1alpha1
kind: AgentgatewayPolicy
metadata:
  name: uk8s-stack-model-auth
  namespace: {{ .Release.Namespace }}
spec:
  targetRefs:
    - group: gateway.networking.k8s.io
      kind: HTTPRoute
      name: uk8s-stack-model
  traffic:
    jwtAuthentication:
      mode: Strict
      providers:
        - {{ include "stack.probeProvider" . | nindent 10 | trim }}
        - {{ include "stack.actorProvider" (dict "root" . "audience" .Values.gateway.modelAudience) | nindent 10 | trim }}
    authorization:
      action: Allow
      policy:
        matchExpressions:
          - {{ printf "(jwt.iss == %s && jwt.sub == %s) || (jwt.iss == %s && (%s))" (.Values.gateway.probeIssuer | toJson) (required "gateway.probeSubject is required" .Values.gateway.probeSubject | toJson) (.Values.gateway.actorIssuer | toJson) (join " || " $actorRules) | quote }}
---
apiVersion: api.kagent.dev/v1alpha3
kind: ModelConfig
metadata:
  name: default-model-config
  namespace: kagent
spec:
  provider: {{ $model.provider }}
  model: {{ $model.name | quote }}
  openAI:
    apiFormat: chatCompletions
    baseUrl: {{ printf "%s%s/v1" (include "stack.gatewayUrl" .) $model.routePrefix | quote }}
    maxTokens: {{ $model.maxTokens }}
  actorJwt:
    audiences: [{{ .Values.gateway.modelAudience | quote }}]
    expirationSeconds: 300