# LGTM lab

Proves the monitor's path through Alloy on a kind cluster: `kubectl apply -f backends.yaml -f alloy.yaml`
(needs the PodMonitor and PrometheusRule CRDs). `alloy.yaml` is also the working example to compare your
own Alloy config with. Query Mimir with the header `X-Scope-OrgID: platform`.
