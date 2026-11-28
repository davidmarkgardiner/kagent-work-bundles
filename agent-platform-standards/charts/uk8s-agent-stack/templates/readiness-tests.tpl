{{- $root := . }}
{{- $image := required "readiness.image is required (digest-pinned Python image)" .Values.readiness.image }}
{{- if not (regexMatch "@sha256:[a-f0-9]{64}$" $image) }}
{{- fail "readiness.image must be pinned to a sha256 digest" }}
{{- end }}
{{- $shared := required "stage this chart with prepare.py to package the shared test" (.Files.Get "files/self_test.py") }}
apiVersion: v1
kind: ConfigMap
metadata:
  name: uk8s-stack-readiness-code
  namespace: kagent
data:
  readiness.py: |
    {{- .Files.Get "files/readiness.py" | nindent 4 }}
  self_test.py: |
    {{- $shared | nindent 4 }}
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: uk8s-stack-challenge
  namespace: uk8s-stack-proof
---
apiVersion: v1
kind: ServiceAccount
metadata:
  name: uk8s-stack-readiness
  namespace: kagent
automountServiceAccountToken: false
---
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: uk8s-stack-readiness
  namespace: uk8s-stack-proof
rules:
  - apiGroups: [""]
    resources: [configmaps]
    resourceNames: [uk8s-stack-challenge]
    verbs: [patch]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: uk8s-stack-readiness
  namespace: uk8s-stack-proof
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: Role
  name: uk8s-stack-readiness
subjects:
  - kind: ServiceAccount
    name: uk8s-stack-readiness
    namespace: kagent
{{- range .Values.catalogTools }}
---
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: uk8s-stack-readiness-{{ .name }}
  namespace: {{ .namespace }}
rules:
  - apiGroups: [apps]
    resources: [deployments]
    resourceNames: [{{ .server | quote }}]
    verbs: [get]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: uk8s-stack-readiness-{{ .name }}
  namespace: {{ .namespace }}
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: Role
  name: uk8s-stack-readiness-{{ .name }}
subjects:
  - kind: ServiceAccount
    name: uk8s-stack-readiness
    namespace: kagent
{{- end }}
{{- range $index, $mode := list "model" "tools" "agent" }}
---
apiVersion: batch/v1
kind: Job
metadata:
  name: uk8s-stack-test-{{ $mode }}
  namespace: kagent
  annotations:
    helm.sh/hook: test
    helm.sh/hook-weight: {{ $index | quote }}
    helm.sh/hook-delete-policy: before-hook-creation
spec:
  activeDeadlineSeconds: {{ if eq $mode "tools" }}{{ add 100 (mul 320 (len $root.Values.catalogTools)) }}{{ else }}480{{ end }}
  backoffLimit: 0
  template:
    metadata:
      labels:
        app.kubernetes.io/name: uk8s-stack-test-{{ $mode }}
      annotations:
        sidecar.istio.io/inject: "false"
    spec:
      serviceAccountName: uk8s-stack-readiness
      automountServiceAccountToken: false
      restartPolicy: Never
      securityContext:
        runAsNonRoot: true
        runAsUser: 65532
        seccompProfile:
          type: RuntimeDefault
      containers:
        - name: readiness
          image: {{ $image | quote }}
          command: [python3, -B, /program/readiness.py, {{ $mode | quote }}]
          env:
            - name: PROBE_MODEL_URL
              value: {{ printf "%s%s/v1/chat/completions" (include "stack.gatewayUrl" $root) $root.Values.model.routePrefix | quote }}
            - name: PROBE_MODEL
              value: {{ $root.Values.model.name | quote }}
            - name: PROBE_GATEWAY
              value: {{ include "stack.gatewayUrl" $root | quote }}
            - name: PROBE_TOOLS
              value: {{ $root.Values.catalogTools | toJson | quote }}
            - name: PROBE_NAMESPACE
              value: uk8s-stack-proof
            - name: PROBE_CONFIGMAP
              value: uk8s-stack-challenge
            - name: PROBE_AGENT_URL
              value: {{ printf "%s/agents/kagent/uk8s-stack-test-agent/" (include "stack.gatewayUrl" $root) | quote }}
            - name: PROBE_CA_FILE
              value: /var/run/proof/ca.crt
          resources:
            requests:
              cpu: 20m
              memory: 32Mi
            limits:
              cpu: 250m
              memory: 128Mi
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities:
              drop: [ALL]
          volumeMounts:
            - name: program
              mountPath: /program
              readOnly: true
            - name: proof
              mountPath: /var/run/proof
              readOnly: true
      volumes:
        - name: program
          configMap:
            name: uk8s-stack-readiness-code
        - name: proof
          projected:
            sources:
              - secret:
                  name: {{ required "readiness.existingCredentialsSecret is required" $root.Values.readiness.existingCredentialsSecret | quote }}
                  items:
                    - key: ca.crt
                      path: ca.crt
                    - key: app-token
                      path: app-token
              {{- if ne $mode "model" }}
              - serviceAccountToken:
                  expirationSeconds: 600
                  path: api-token
              - configMap:
                  name: kube-root-ca.crt
                  items:
                    - key: ca.crt
                      path: api-ca.crt
              {{- end }}
{{- end }}
