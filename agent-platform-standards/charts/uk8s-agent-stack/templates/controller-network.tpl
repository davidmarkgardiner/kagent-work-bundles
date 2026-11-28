apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: uk8s-stack-controller
  namespace: kagent
spec:
  podSelector:
    matchLabels:
      app.kubernetes.io/name: kagent
      app.kubernetes.io/instance: {{ .Release.Name }}
      app.kubernetes.io/component: controller
  policyTypes: [Ingress]
  ingress:
    - from:
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: {{ .Release.Namespace }}
          podSelector:
            matchLabels:
              gateway.networking.k8s.io/gateway-name: uk8s-stack-gateway
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: {{ .Values.gateway.appNamespace | quote }}
          podSelector:
            matchLabels:
              gateway.networking.k8s.io/gateway-name: {{ .Values.gateway.appGatewayName | quote }}
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: {{ .Release.Namespace }}
          podSelector:
            matchLabels:
              app: atenet-egress
        {{- if .Values.hardening.kagentFence }}
        # STACK-15: kagent's own pods (the UI proxies the controller API; the controller calls itself).
        - podSelector:
            matchLabels:
              app.kubernetes.io/name: kagent
              app.kubernetes.io/instance: {{ .Release.Name }}
              app.kubernetes.io/component: ui
        - podSelector:
            matchLabels:
              app.kubernetes.io/name: kagent
              app.kubernetes.io/instance: {{ .Release.Name }}
              app.kubernetes.io/component: controller
        {{- end }}
      ports:
        - protocol: TCP
          port: 8083
---
# Substrate's install namespace is ingress-isolated by its upstream chart.
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: uk8s-stack-gateway-listener
  namespace: {{ .Release.Namespace }}
spec:
  podSelector:
    matchLabels:
      gateway.networking.k8s.io/gateway-name: uk8s-stack-gateway
  policyTypes: [Ingress]
  ingress:
    - from:
        - podSelector:
            matchLabels:
              app: atenet-egress
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: kagent
          podSelector:
            matchExpressions:
              - key: app.kubernetes.io/name
                operator: In
                values: [uk8s-stack-test-model, uk8s-stack-test-tools, uk8s-stack-test-agent]
      ports:
        - protocol: TCP
          port: 443
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: uk8s-stack-gateway-xds
  namespace: {{ .Release.Namespace }}
spec:
  podSelector:
    matchLabels:
      app.kubernetes.io/name: agentgateway
      app.kubernetes.io/instance: {{ .Release.Name }}
  policyTypes: [Ingress]
  ingress:
    - from:
        - podSelector:
            matchLabels:
              gateway.networking.k8s.io/gateway-name: uk8s-stack-gateway
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: {{ .Values.gateway.appNamespace | quote }}
          podSelector:
            matchLabels:
              gateway.networking.k8s.io/gateway-name: {{ .Values.gateway.appGatewayName | quote }}
      ports:
        - protocol: TCP
          port: 9978
---
# Also authorize kagent when the proof uses upstream PostgreSQL in ate-system.
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: uk8s-stack-kagent-postgres
  namespace: {{ .Release.Namespace }}
spec:
  podSelector:
    matchLabels:
      app: postgres
  policyTypes: [Ingress]
  ingress:
    - from:
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: kagent
          podSelector:
            matchLabels:
              app.kubernetes.io/name: kagent
              app.kubernetes.io/instance: {{ .Release.Name }}
              app.kubernetes.io/component: controller
      ports:
        - protocol: TCP
          port: postgres
