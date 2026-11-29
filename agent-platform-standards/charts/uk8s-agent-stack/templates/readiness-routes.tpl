{{- $root := . }}
{{- $challenge := dict }}
{{- range .Values.catalogTools }}
{{- if not .readOnly }}
{{- fail "readiness routes currently accept reviewed read-only catalog entries only" }}
{{- end }}
{{- if eq .name $root.Values.readiness.challengeEntry }}
{{- $challenge = . }}
{{- end }}
{{- end }}
{{- if not (and $challenge (has .Values.readiness.challengeTool $challenge.tools)) }}
{{- fail "readiness challenge requires its catalog tool to be present" }}
{{- end }}
{{- $probeAuth := printf "jwt.iss == %s && jwt.sub == %s" (.Values.gateway.probeIssuer | toJson) (.Values.gateway.probeSubject | toJson) }}
{{- $actorAuth := printf "jwt.iss == %s && jwt.sub.startsWith(%s)" (.Values.gateway.actorIssuer | toJson) (printf "actor/%s/" .Values.gateway.readinessActorNamespace | toJson) }}
{{- range .Values.catalogTools }}
{{- $name := printf "uk8s-stack-%s" .name }}
{{- $isChallenge := eq .name $root.Values.readiness.challengeEntry }}
---
apiVersion: agentgateway.dev/v1alpha1
kind: AgentgatewayBackend
metadata:
  name: {{ $name }}
  namespace: {{ $root.Release.Namespace }}
spec:
  mcp:
    failureMode: FailClosed
    targets:
      - name: {{ .server | quote }}
        selector:
          namespaces:
            matchLabels:
              kubernetes.io/metadata.name: {{ .namespace | quote }}
          services:
            matchLabels:
              app.kubernetes.io/name: {{ .server | quote }}
---
{{ include "stack.route" (dict "root" $root "name" $name "path" (printf "/readiness/mcp/%s" .name) "host" $root.Values.gateway.toolsHost "section" "https-tools") }}
---
apiVersion: agentgateway.dev/v1alpha1
kind: AgentgatewayPolicy
metadata:
  name: {{ $name }}-auth
  namespace: {{ $root.Release.Namespace }}
spec:
  targetRefs:
    - group: gateway.networking.k8s.io
      kind: HTTPRoute
      name: {{ $name }}
  traffic:
    jwtAuthentication:
      mode: Strict
      providers:
        - {{ include "stack.probeProvider" $root | nindent 10 | trim }}
        {{- if $isChallenge }}
        - {{ include "stack.actorProvider" (dict "root" $root "audience" $name) | nindent 10 | trim }}
        {{- end }}
    authorization:
      action: Allow
      policy:
        matchExpressions:
          - {{ if $isChallenge }}{{ printf "(%s) || (%s)" $probeAuth $actorAuth | quote }}{{ else }}{{ $probeAuth | quote }}{{ end }}
---
apiVersion: agentgateway.dev/v1alpha1
kind: AgentgatewayPolicy
metadata:
  name: {{ $name }}-tool-access
  namespace: {{ $root.Release.Namespace }}
spec:
  targetRefs:
    - group: agentgateway.dev
      kind: AgentgatewayBackend
      name: {{ $name }}
  backend:
    mcp:
      authorization:
        action: Allow
        policy:
          matchExpressions:
            - {{ if $isChallenge }}{{ printf "((%s) && mcp.tool.name in %s) || ((%s) && mcp.tool.name == %s)" $probeAuth (.tools | toJson) $actorAuth ($root.Values.readiness.challengeTool | toJson) | quote }}{{ else }}{{ printf "(%s) && mcp.tool.name in %s" $probeAuth (.tools | toJson) | quote }}{{ end }}
{{- if .backendAuthSecret }}
---
# The server answers only the gateway's bearer (GitLab, STACK-17): the readiness backend sends it like the agents' backends.
apiVersion: agentgateway.dev/v1alpha1
kind: AgentgatewayPolicy
metadata:
  name: {{ $name }}-backend-auth
  namespace: {{ $root.Release.Namespace }}
spec:
  targetRefs:
    - group: agentgateway.dev
      kind: AgentgatewayBackend
      name: {{ $name }}
  backend:
    auth:
      secretRef:
        name: {{ .backendAuthSecret | quote }}
{{- end }}
{{- end }}
---
apiVersion: api.kagent.dev/v1alpha3
kind: RemoteMCPServer
metadata:
  name: uk8s-stack-test-mcp
  namespace: kagent
spec:
  description: Read the current readiness challenge through the gateway.
  protocol: STREAMABLE_HTTP
  url: {{ printf "%s/readiness/mcp/%s" (include "stack.toolsUrl" .) $challenge.name | quote }}
  actorJwt:
    audiences: [{{ printf "uk8s-stack-%s" $challenge.name | quote }}]
    expirationSeconds: 300
---
apiVersion: api.kagent.dev/v1alpha3
kind: Agent
metadata:
  name: uk8s-stack-test-agent
  namespace: kagent
spec:
  harnessRef:
    name: kagent-default
  template:
    inline:
      description: Agent Stack readiness test
      systemPrompt: Use the granted read tool to retrieve the readiness challenge. Return the observed value verbatim.
      modelConfig:
        name: default-model-config
      tools:
        - mcp:
            server:
              kind: RemoteMCPServer
              name: uk8s-stack-test-mcp
            tools: [{{ .Values.readiness.challengeTool | quote }}]
---
apiVersion: agentgateway.dev/v1alpha1
kind: AgentgatewayBackend
metadata:
  name: uk8s-stack-test-agent
  namespace: {{ .Release.Namespace }}
spec:
  static:
    host: kagent-controller.kagent.svc.cluster.local
    port: 8083
---
{{- if .Values.hardening.controllerMtls }}
{{ include "stack.route" (dict "root" . "name" "uk8s-stack-test-agent" "path" "/agents/kagent/uk8s-stack-test-agent/" "service" (dict "name" "kagent-controller" "namespace" "kagent" "port" 8083)) }}
{{- else }}
{{ include "stack.route" (dict "root" . "name" "uk8s-stack-test-agent" "path" "/agents/kagent/uk8s-stack-test-agent/") }}
{{- end }}
---
apiVersion: agentgateway.dev/v1alpha1
kind: AgentgatewayPolicy
metadata:
  name: uk8s-stack-test-agent-auth
  namespace: {{ .Release.Namespace }}
spec:
  targetRefs:
    - group: gateway.networking.k8s.io
      kind: HTTPRoute
      name: uk8s-stack-test-agent
  traffic:
    jwtAuthentication:
      mode: Strict
      preserveToken: true
      providers:
        - {{ include "stack.probeProvider" . | nindent 10 | trim }}
    authorization:
      action: Allow
      policy:
        matchExpressions:
          - {{ printf "(%s) && request.path == '/agents/kagent/uk8s-stack-test-agent/'" $probeAuth | quote }}
---
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: uk8s-stack-challenge-reader
  namespace: uk8s-stack-proof
rules:
  - apiGroups: [""]
    resources: [configmaps]
    verbs: [get, list]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: uk8s-stack-challenge-reader
  namespace: uk8s-stack-proof
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: Role
  name: uk8s-stack-challenge-reader
subjects:
  - kind: ServiceAccount
    namespace: {{ $challenge.namespace }}
    name: {{ $challenge.serviceAccount | default "uk8s-k8s-reader" }}