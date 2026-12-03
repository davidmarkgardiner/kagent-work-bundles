# kagent v1.0.1 minimum Go image inventory

**Result:** Agent Substrate is required. A Go-only v1.0.1 installation with Substrate v1.0.0 completed a real agent session using 14 distinct application images with bundled lab PostgreSQL and object storage. A render with external PostgreSQL and approved S3-compatible storage reduces the estimated import set to 11. The external-services variant was rendered and counted. The live session used the bundled services.

## Lab verification

On 3 December 2026, an isolated Linux amd64 Proxmox VM ran K3s v1.37.2+k3s1. The two negative cases used v1.0.1 and an independently running PostgreSQL instance.

- With Substrate configuration blank, the controller exited because the API endpoint, router URL, and actor JWT issuer are required.
- With default Substrate endpoints and no Substrate installation, the controller exited when the ate-api connection timed out. The controller stayed at 0/1 Ready.
- With Substrate v1.0.0 installed using the v1.0.1 installer, one gVisor WorkerPool and its Go agent became Ready. The Agent reported a Ready golden snapshot. A real A2A session returned the expected synthetic model reply. The fixture ran on the lab host and added no container image to the inventory.
- The chart's UI Deployment was scaled to zero, bundled tools were disabled, and only the kagent Go harness was enabled. No UI, bundled MCP tools, Python ADK, Claude harness, Codex harness, or standalone sandbox-guest image was used in the test.

The application image count includes the one-shot bucket setup job and the Go runtime image resolved by the Agent. It excludes Kubernetes baseline images and any images already required to provision the work cluster. Compare the bank's available registry objects by digest and architecture before requesting imports. The tested installation pulled from public registries and exercised a lab model, so an air-gapped registry rehearsal remains separate.

## Image references and observed digests

| Image reference | Observed OCI reference | Note |
|---|---|---|
| `amazon/aws-cli:2.38.5@sha256:c8156a0e74e13929a42d7e60f0d4e14e7d28d980cd21822505d4bff80e5460c1` | `docker.io/amazon/aws-cli@sha256:c8156a0e74e13929a42d7e60f0d4e14e7d28d980cd21822505d4bff80e5460c1` | Bundled RustFS bucket initialization |
| `cr.agentgateway.dev/agentgateway:v1.7.0@sha256:60216aafb03d37f94e952ff3d51d2f630a65b10ecaebdc0a864882f92610c45b` | `cr.agentgateway.dev/agentgateway@sha256:60216aafb03d37f94e952ff3d51d2f630a65b10ecaebdc0a864882f92610c45b` | Substrate router and egress workloads share one image |
| `ghcr.io/kagent-dev/kagent/controller:1.0.1` | `ghcr.io/kagent-dev/kagent/controller@sha256:5d1c898971de419384144894c5406faaf88bcb34fdfd7698d071e9a757136318` | Required in the tested profile |
| `ghcr.io/kagent-dev/substrate/ate-idp-server:v1.0.0` | `ghcr.io/kagent-dev/substrate/ate-idp-server@sha256:81c2f4f06eb9aed61b67bb850645bdc9b35a4ef9daba1153add58b81e42a1d1d` | Required in the tested profile |
| `ghcr.io/kagent-dev/substrate/ateapi:v1.0.0` | `ghcr.io/kagent-dev/substrate/ateapi@sha256:41a6a83530702b6e9b2bb30468d1961cc7c3c2db1bb5ed4095d7d6f49a1edcc6` | Required in the tested profile |
| `ghcr.io/kagent-dev/substrate/atecontroller:v1.0.0` | `ghcr.io/kagent-dev/substrate/atecontroller@sha256:9dbc2618bb3901f54b4b4a6cf6b6f650364f678170faed69e278625142dc04f6` | Required in the tested profile |
| `ghcr.io/kagent-dev/substrate/atelet:v1.0.0` | `ghcr.io/kagent-dev/substrate/atelet@sha256:c4deb4a264d5bfd2e7221ae057ba59b7845ed33a5c82806991f9d6341f78e3a6` | Required in the tested profile |
| `ghcr.io/kagent-dev/substrate/ateworker-gvisor:v1.0.0` | `ghcr.io/kagent-dev/substrate/ateworker-gvisor@sha256:ba3b63e1d307f7dc5e5191d586811c8736bd3f69ec6209f5f4ea061fed5ffeee` | Required in the tested profile |
| `ghcr.io/kagent-dev/substrate/kubernetes-secrets:v1.0.0` | `ghcr.io/kagent-dev/substrate/kubernetes-secrets@sha256:7722a1733aa83efd79e665654bc580b34d18539f1160d992dfb1dd89f7d89abe` | Required in the tested profile |
| `ghcr.io/kagent-dev/substrate/objectstore-plugin:v1.0.0` | `ghcr.io/kagent-dev/substrate/objectstore-plugin@sha256:c079030bb7b66b8d46e9a4489180375c59b93c9047ecb5687c92831eab5a9c11` | Required in the tested profile |
| `ghcr.io/kagent-dev/substrate/podcertcontroller:v1.0.0` | `ghcr.io/kagent-dev/substrate/podcertcontroller@sha256:9fe4100674d200aa83af3b994b0ca3dcfc814f922ceb49ff4edafc1bdb1648c1` | Required in the tested profile |
| `postgres:18-alpine@sha256:9a8afca54e7861fd90fab5fdf4c42477a6b1cb7d293595148e674e0a3181de15` | `docker.io/library/postgres@sha256:9a8afca54e7861fd90fab5fdf4c42477a6b1cb7d293595148e674e0a3181de15` | Bundled database and TLS reloader share one image |
| `rustfs/rustfs:1.0.3@sha256:9ca9559533b537d10482fe923288b676ad08f92a7069d9a17327fbae3cab688b` | `docker.io/rustfs/rustfs@sha256:9ca9559533b537d10482fe923288b676ad08f92a7069d9a17327fbae3cab688b` | Bundled snapshot object storage |
| `ghcr.io/kagent-dev/kagent/golang-adk@sha256:d3b1151d39c529a6f921a58a995ff699963012001d2e5075f69bf613abebc24d` | `ghcr.io/kagent-dev/kagent/golang-adk@sha256:d3b1151d39c529a6f921a58a995ff699963012001d2e5075f69bf613abebc24d` | Go runtime loaded inside a Substrate Actor |

## How to reduce imports

With existing approved PostgreSQL, the installer can skip its bundled database and use the required owner and read/write connection configuration. With approved external object storage and a pre-created snapshot bucket, set RustFS off and provide storage configuration to Substrate and atelet. The rendered external-storage variant omitted RustFS and its AWS CLI bootstrap image. The resulting **11-image estimate** retains the certificate controller, Substrate control and node components, gVisor Worker, Substrate's AgentGateway image, kagent controller, and Go runtime.

Import the corresponding Helm OCI artifacts separately. The tested release set used kagent and kagent-crds 1.0.1, plus substrate, substrate-crds, substrate-atelet, and substrate-podcert 1.0.0. The work cluster also needs the Kubernetes certificate APIs, a compatible registry, and connectivity to its approved database, object store, and model endpoint.

- [kagent installation documentation](https://kagent.dev/docs/kagent/latest/setup/installation/)
- [Tagged controller initialization](https://github.com/kagent-dev/kagent/blob/v1.0.1/go/core/pkg/app/app.go#L292-L313)
- [Tagged Substrate client initialization](https://github.com/kagent-dev/kagent/blob/v1.0.1/go/core/internal/substrate/client.go#L30-L66)
