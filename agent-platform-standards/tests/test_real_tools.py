"""Offline tests for the real tool servers (scripts/real-tools, docs/REAL-TOOLS.md, evidence/real-tools.md)."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RENDER = ROOT / "scripts" / "real-tools" / "render.py"
MATRIX = ROOT / "examples" / "grant-matrix.json"
KRO = """KRO_CONTEXT=kind-test
ASM_REVISION=1-31
GATEWAY_NAME=uk8s-platform-gateway
GATEWAY_NAMESPACE=uk8s-platform-gateway
GATEWAY_SERVICE_ACCOUNT=uk8s-platform-gateway
GATEWAY_POD_LABEL=uk8s-platform-gateway
TRUST_DOMAIN=cluster.local
AGENT_JWT_ISSUER=https://issuer.example.test
AGENT_JWKS_URL=http://jwks.example.test/jwks.json
AGENT_SUBJECT_PREFIX=agent:
ENV=lab
GATEWAY_DNS_SUFFIX=example.test
"""
GITLAB = """GITLAB_URL=https://gitlab.example.test
GITLAB_TOKEN_SECRET_NAME=uk8s-gitlab-reader-token
GITLAB_EGRESS_CIDR=192.0.2.10/32
GITLAB_MCP_IMAGE=registry.example.test/gitlab-mcp@sha256:""" + "0" * 64 + "\n"
WRITE_VERBS = {"delete", "apply", "patch", "create", "exec", "execute", "scale", "label", "annotate", "rollout", "remove",
               "update", "post", "push", "approve", "edit", "set"}


class RealTools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.kro = Path(self.tmp.name) / "kro.env"
        self.kro.write_text(KRO)

    def tearDown(self):
        self.tmp.cleanup()

    def run_render(self, *args, ok=True):
        result = subprocess.run([sys.executable, "-I", str(RENDER), *map(str, args)], capture_output=True, text=True)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)["items"]
        return result

    def k8s(self, namespaces="uk8s-a,uk8s-b", api="192.0.2.1/32"):
        return self.run_render("k8s", self.kro, namespaces, api)

    def of(self, items, kind, name=None):
        return [i for i in items if i["kind"] == kind and (name is None or i["metadata"]["name"] == name)]

    # --- the Kubernetes identity
    def test_cluster_role_is_read_only_and_never_secrets(self):
        role = self.of(self.k8s(), "ClusterRole")[0]
        for rule in role["rules"]:
            self.assertEqual(rule["verbs"], ["get", "list", "watch"])
            for resource in rule["resources"]:
                self.assertNotIn("secret", resource)
                self.assertTrue("/" not in resource or resource == "pods/log", resource)
                self.assertNotEqual(resource, "*")
        resources = {r for rule in role["rules"] for r in rule["resources"]}
        self.assertEqual(resources, {"pods", "pods/log", "events", "services", "configmaps", "deployments", "replicasets"})

    def test_bound_per_namespace_never_cluster_wide(self):
        items = self.k8s("uk8s-b,uk8s-a,uk8s-a")
        self.assertFalse(self.of(items, "ClusterRoleBinding"))
        bindings = self.of(items, "RoleBinding")
        self.assertEqual([b["metadata"]["namespace"] for b in bindings], ["uk8s-a", "uk8s-b"])
        for b in bindings:
            self.assertEqual(b["roleRef"]["name"], "uk8s-k8s-reader")
            self.assertEqual(b["subjects"], [{"kind": "ServiceAccount", "name": "uk8s-k8s-reader", "namespace": "uk8s-tools-k8s"}])

    def test_refuses_a_namespace_outside_uk8s(self):
        for bad in ("kagent", "kube-system", "default"):
            result = self.run_render("k8s", self.kro, "uk8s-a," + bad, "192.0.2.1/32", ok=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("not a uk8s-* namespace", result.stderr)

    def test_stack_tool_allows_the_two_gateway_peers(self):
        app = self.kro.with_name("app.env")
        app.write_text(KRO.replace("uk8s-platform-gateway", "uk8s-stack-app"))
        items = self.run_render("k8s-stack", self.kro, app, "uk8s-proof", "192.0.2.1/32")
        (auth,) = self.of(items, "AuthorizationPolicy", "uk8s-allow-gateway")
        self.assertEqual(auth["spec"]["rules"][0]["from"][0]["source"]["principals"], [
            "cluster.local/ns/uk8s-platform-gateway/sa/uk8s-platform-gateway",
            "cluster.local/ns/uk8s-stack-app/sa/uk8s-stack-app",
        ])
        (flows,) = self.of(items, "NetworkPolicy", "uk8s-tool-flows")
        self.assertEqual(len(flows["spec"]["ingress"][0]["from"]), 2)
        self.assertFalse(self.of(items, "NetworkPolicy", "uk8s-gateway-real-tools"))

    # --- the server pod and its mesh
    def test_server_hardening(self):
        items = self.k8s()
        pod = self.of(items, "Deployment")[0]["spec"]["template"]["spec"]
        self.assertEqual(pod["serviceAccountName"], "uk8s-k8s-reader")
        self.assertTrue(pod["securityContext"]["runAsNonRoot"])
        self.assertEqual(pod["securityContext"]["seccompProfile"]["type"], "RuntimeDefault")
        (c,) = pod["containers"]
        self.assertRegex(c["image"], r"^ghcr\.io/kagent-dev/kagent/tools@sha256:[0-9a-f]{64}$")
        self.assertIn("--read-only", c["args"])
        self.assertEqual(c["args"][c["args"].index("--tools") + 1], "k8s")
        sc = c["securityContext"]
        self.assertEqual((sc["readOnlyRootFilesystem"], sc["allowPrivilegeEscalation"], sc["capabilities"]["drop"]), (True, False, ["ALL"]))
        self.assertIn("memory", c["resources"]["limits"])
        self.assertFalse(self.of(items, "ServiceAccount")[0]["automountServiceAccountToken"])
        ns = self.of(items, "Namespace")[0]["metadata"]["labels"]
        self.assertEqual((ns["uk8s.io/mesh"], ns["istio.io/rev"], ns["pod-security.kubernetes.io/warn"]), ("enabled", "1-31", "restricted"))
        svc = self.of(items, "Service")[0]
        self.assertEqual(svc["spec"]["ports"][0]["appProtocol"], "agentgateway.dev/mcp")

    def test_mesh_and_network_shape(self):
        items = self.k8s()
        self.assertEqual(self.of(items, "PeerAuthentication")[0]["spec"], {"mtls": {"mode": "STRICT"}})
        self.assertEqual(self.of(items, "AuthorizationPolicy", "uk8s-allow-nothing")[0]["spec"], {})
        allow = self.of(items, "AuthorizationPolicy", "uk8s-allow-gateway")[0]["spec"]["rules"]
        self.assertEqual(allow[0]["from"][0]["source"]["principals"], ["cluster.local/ns/uk8s-platform-gateway/sa/uk8s-platform-gateway"])
        deny = self.of(items, "NetworkPolicy", "uk8s-default-deny")[0]
        self.assertEqual((deny["spec"]["podSelector"], deny["spec"]["policyTypes"]), ({}, ["Ingress", "Egress"]))
        flows = self.of(items, "NetworkPolicy", "uk8s-tool-flows")[0]["spec"]
        self.assertEqual(len(flows["ingress"]), 1)
        cidrs = [b["ipBlock"]["cidr"] for e in flows["egress"] for b in e["to"] if "ipBlock" in b]
        self.assertEqual(cidrs, ["192.0.2.1/32"])
        gw = self.of(items, "NetworkPolicy", "uk8s-gateway-real-tools")[0]
        self.assertEqual(gw["metadata"]["namespace"], "uk8s-platform-gateway")
        self.assertEqual(gw["spec"]["policyTypes"], ["Egress"])

    # --- grants
    def classic_matrix(self):
        """The matrix without its SecureAgent rows' owners: grants a GitOps (non-SecureAgent) agent would get here."""
        matrix = json.loads(MATRIX.read_text())
        matrix.pop("agents")
        path = Path(self.tmp.name) / "classic.json"
        path.write_text(json.dumps(matrix))
        return path

    def test_secure_agent_rows_are_left_to_the_rgd(self):
        # RT-01: Sentinel, Overseer and Warden are SecureAgents whose spec.tools name uk8s-tools-k8s, so the RGD
        # generates their backend, route and policies; rendering them here too would fight kro over the same objects.
        self.assertEqual(self.run_render("grants", self.kro, MATRIX, "uk8s-k8s-reader-mcp"), [])

    def test_grants_follow_the_matrix_exactly(self):
        items = self.run_render("grants", self.kro, self.classic_matrix(), "uk8s-k8s-reader-mcp")
        matrix = json.loads(MATRIX.read_text())
        rows = {g["namespace"]: sorted(g["tools"]) for g in matrix["grants"] if g["server"] == "uk8s-k8s-reader-mcp"}
        self.assertEqual(sorted(rows), ["uk8s-lookout-review", "uk8s-overseer-health", "uk8s-sentinel-investigator",
                                        "uk8s-warden-completion"])
        policies = self.of(items, "AgentgatewayPolicy")
        for ns, tools in rows.items():
            (rule,) = [p for p in policies if p["metadata"]["namespace"] == ns and p["metadata"]["name"].endswith("-tools")]
            expr = rule["spec"]["backend"]["mcp"]["authorization"]["policy"]["matchExpressions"][0]
            self.assertEqual(expr, f'jwt.sub == "agent:{ns}/{ns}-agent" && mcp.tool.name in {json.dumps(tools)}')
            (auth,) = [p for p in policies if p["metadata"]["namespace"] == ns and p["metadata"]["name"].endswith("-auth")]
            provider = auth["spec"]["traffic"]["jwtAuthentication"]["providers"][0]
            self.assertEqual(provider["audiences"], [f"{ns}/uk8s-k8s-reader-mcp"])
            self.assertEqual(auth["spec"]["traffic"]["jwtAuthentication"]["mode"], "Strict")
        self.assertFalse([i for i in items if i["metadata"]["namespace"] == "uk8s-assay-evaluator"])
        for b in self.of(items, "AgentgatewayBackend"):
            sel = b["spec"]["mcp"]["targets"][0]["selector"]
            self.assertEqual(sel["namespaces"]["matchLabels"], {"kubernetes.io/metadata.name": "uk8s-tools-k8s"})

    def test_gitlab_grants_are_not_rendered_unless_enabled(self):
        items = self.run_render("grants", self.kro, MATRIX, "uk8s-k8s-reader-mcp")
        self.assertFalse([i for i in items if "gitlab" in i["metadata"]["name"]])

    def test_wildcard_or_foreign_subject_is_refused(self):
        matrix = json.loads(MATRIX.read_text())
        row = next(g for g in matrix["grants"] if g["server"] == "uk8s-k8s-reader-mcp")
        matrix.pop("agents")
        for change in ({"tools": ["*"]}, {"tools": ["k8s_get_resources", "k8s_get_resources"]},
                       {"subject": "<AGENT_SUBJECT_PREFIX>uk8s-other/uk8s-other-agent"}, {"agent": "uk8s-other-agent"}):
            bad = json.loads(json.dumps(matrix))
            target = next(g for g in bad["grants"] if g["namespace"] == row["namespace"] and g["server"] == row["server"])
            target.update(change)
            path = Path(self.tmp.name) / "m.json"
            path.write_text(json.dumps(bad))
            self.assertNotEqual(self.run_render("grants", self.kro, path, "uk8s-k8s-reader-mcp", ok=False).returncode, 0, change)

    def test_real_k8s_rows_are_read_only_and_within_the_stub_grant(self):
        matrix = json.loads(MATRIX.read_text())
        for row in [g for g in matrix["grants"] if g["server"] in ("uk8s-k8s-reader-mcp", "uk8s-gitlab-reader-mcp")]:
            for tool in row["tools"]:
                verbs = set(tool.split("_"))
                self.assertFalse(verbs & WRITE_VERBS, tool)
                self.assertFalse(tool.startswith(("merge_", "k8s_merge")), tool)  # get_merge_request reads an MR
            if row["server"] == "uk8s-k8s-reader-mcp":
                stub = next((g for g in matrix["grants"] if g["namespace"] == row["namespace"]
                             and g["server"] == "uk8s-kubernetes-readonly-mcp"), None)
                if stub is None:  # STACK-14: Lookout holds only the catalog self-test probe on the real server
                    self.assertEqual(row["tools"], ["k8s_get_resources"], row["namespace"])
                else:
                    self.assertTrue(set(row["tools"]) <= set(stub["tools"]))
        self.assertFalse([g for g in matrix["grants"] if g["namespace"] == "uk8s-assay-evaluator" and g["server"] == "uk8s-k8s-reader-mcp"])

    # --- GitLab (offline only)
    def gitlab_env(self, text):
        path = Path(self.tmp.name) / "real.env"
        path.write_text(text)
        return path

    def test_gitlab_stays_disabled_without_complete_settings(self):
        for text in ("", GITLAB.replace("GITLAB_URL=https://gitlab.example.test\n", ""),
                     GITLAB.replace("GITLAB_EGRESS_CIDR=192.0.2.10/32\n", "")):
            self.assertEqual(self.run_render("gitlab-ready", self.gitlab_env(text), ok=False).returncode, 1)
        self.assertEqual(self.run_render("gitlab-ready", Path(self.tmp.name) / "missing.env", ok=False).returncode, 1)
        self.assertEqual(self.run_render("gitlab-ready", self.gitlab_env(GITLAB), ok=False).returncode, 0)

    def test_gitlab_settings_are_validated(self):
        for old, new in (("@sha256:", ":latest#"), ("https://gitlab.example.test", "http://gitlab.example.test"),
                         ("https://gitlab.example.test", "https://user:pw@gitlab.example.test"),
                         ("192.0.2.10/32", "0.0.0.0/0"), ("uk8s-gitlab-reader-token", "Bad_Name")):
            result = self.run_render("gitlab", self.kro, self.gitlab_env(GITLAB.replace(old, new)), ok=False)
            self.assertNotEqual(result.returncode, 0, new)

    def test_gitlab_manifests(self):
        items = self.run_render("gitlab", self.kro, self.gitlab_env(GITLAB + "GITLAB_TOKEN=not-a-real-token-value\n"))
        self.assertNotIn("not-a-real-token-value", json.dumps(items))
        (c,) = self.of(items, "Deployment")[0]["spec"]["template"]["spec"]["containers"]
        env = {e["name"]: e for e in c["env"]}
        # @zereight/mcp-gitlab 3.x: GITLAB_READ_ONLY_MODE was removed (startup error); readonly permission mode instead.
        self.assertNotIn("GITLAB_READ_ONLY_MODE", env)
        self.assertEqual(env["GITLAB_PERMISSION_MODE"]["value"], "readonly")
        self.assertEqual(env["GITLAB_TOOLSETS"]["value"], "core")
        self.assertEqual(env["GITLAB_DENIED_TOOLS_REGEX"]["value"], "^(discover_tools|help)$")
        self.assertEqual(env["GITLAB_DISABLE_VERSION_CHECK"]["value"], "true")
        self.assertEqual(env["GITLAB_PERSONAL_ACCESS_TOKEN"]["valueFrom"]["secretKeyRef"], {"name": "uk8s-gitlab-reader-token", "key": "token"})
        self.assertEqual(env["STREAMABLE_HTTP_AUTH_TOKEN"]["valueFrom"]["secretKeyRef"], {"name": "uk8s-gitlab-reader-mcp-bearer", "key": "bearer"})
        self.assertTrue(all("value" not in e for e in env.values() if "valueFrom" in e))
        self.assertEqual(env["MCP_ALLOWED_HOSTS"]["value"].split(",")[0], "uk8s-lab.example.test")
        self.assertEqual(env["GITLAB_API_URL"]["value"], "https://gitlab.example.test/api/v4")
        self.assertIn("@sha256:", c["image"])
        self.assertTrue(c["securityContext"]["readOnlyRootFilesystem"])
        self.assertFalse(self.of(items, "Deployment")[0]["spec"]["template"]["spec"]["automountServiceAccountToken"])
        flows = self.of(items, "NetworkPolicy", "uk8s-tool-flows")[0]["spec"]["egress"]
        external = [e for e in flows if any("ipBlock" in t for t in e["to"])]
        self.assertEqual(external, [{"to": [{"ipBlock": {"cidr": "192.0.2.10/32"}}], "ports": [{"protocol": "TCP", "port": 443}]}])
        self.assertEqual(self.of(items, "Sidecar")[0]["spec"]["outboundTrafficPolicy"], {"mode": "REGISTRY_ONLY"})
        self.assertEqual(self.of(items, "ServiceEntry")[0]["spec"]["hosts"], ["gitlab.example.test"])
        self.assertFalse(self.of(items, "Secret"))
        self.assertFalse(self.of(items, "ClusterRole") + self.of(items, "RoleBinding"))
        # Its own gateway egress policy: re-applying uk8s-gateway-real-tools with only GitLab would drop the k8s entry.
        self.assertFalse(self.of(items, "NetworkPolicy", "uk8s-gateway-real-tools"))
        (egress,) = self.of(items, "NetworkPolicy", "uk8s-gateway-real-tools-gitlab")
        self.assertEqual(egress["spec"]["egress"][0]["to"], [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "uk8s-tools-gitlab"}}}])

    def test_gitlab_backend_auth_per_granted_agent(self):
        items = self.run_render("gitlab-backend-auth", MATRIX)
        matrix = json.loads(MATRIX.read_text())
        rows = [g for g in matrix["grants"] if g["server"] == "uk8s-gitlab-reader-mcp"]
        self.assertEqual(sorted(i["metadata"]["namespace"] for i in items), sorted(r["namespace"] for r in rows))
        for item in items:
            self.assertEqual(item["spec"]["targetRefs"], [{"group": "agentgateway.dev", "kind": "AgentgatewayBackend", "name": "uk8s-gitlab-reader-mcp"}])
            self.assertEqual(item["spec"]["backend"], {"auth": {"secretRef": {"name": "uk8s-gitlab-reader-mcp-backend-auth"}}})
        bad = Path(self.tmp.name) / "matrix.json"
        bad.write_text(json.dumps({"grants": [dict(rows[0], server_namespace="uk8s-platform-tools")]}))
        self.assertNotEqual(self.run_render("gitlab-backend-auth", bad, ok=False).returncode, 0)

    def test_gitlab_grants_are_read_tools_only(self):
        access = json.loads((ROOT / "catalog" / "tool-access.json").read_text())["servers"]["uk8s-gitlab-reader-mcp"]
        matrix = json.loads(MATRIX.read_text())
        granted = {t for g in matrix["grants"] if g["server"] == "uk8s-gitlab-reader-mcp" for t in g["tools"]}
        self.assertTrue(granted)
        self.assertEqual({access.get(t) for t in granted}, {"read"})
        self.assertEqual(set(access.values()), {"read"})
        # STACK-14: a reviewed catalog entry that requires the GitLab settings: exactly Lookout's four read tools, and
        # left out of helm-values (so out of helm test) unless the stack deploys it (--include gitlab-readonly).
        entry = json.loads((ROOT / "catalog" / "tools.json").read_text())["gitlab-readonly"]
        self.assertEqual(entry["server"], "uk8s-gitlab-reader-mcp")
        self.assertEqual(entry["requiresSettings"], "gitlab")
        self.assertEqual(set(entry["tools"]), granted)
        self.assertEqual({access[t] for t in entry["tools"]}, {"read"})
        lookout = (ROOT / "examples" / "gitops" / "secure-agents" / "lookout.yaml").read_text()
        self.assertIn("- server: uk8s-gitlab-reader-mcp\n      namespace: uk8s-tools-gitlab", lookout)

    def test_gitlab_token_from_file_never_in_argv(self):
        text = self.script("install.sh")
        line = next(l for l in text.splitlines() if "GITLAB_TOKEN=//p" in l and "sed -n -E" in l)
        pipeline = line.strip().rstrip("\\").strip()
        env = Path(self.tmp.name) / "secrets.env"
        for written in ('export GITLAB_TOKEN="glpat-example"\n', "GITLAB_TOKEN='glpat-example'\n", "GITLAB_TOKEN=glpat-example\n"):
            env.write_text("OTHER=1\n" + written)
            out = subprocess.run(["bash", "-c", 'source_file="$1"; ' + pipeline, "_", str(env)], capture_output=True, text=True)
            self.assertEqual(out.stdout, "glpat-example", written)
        for needle in ('--from-file="$entry=/dev/stdin"', "--from-file=bearer=/dev/stdin", "--from-file=Authorization=/dev/stdin",
                       'stat -c %a "$source_file")" = 600', "GITLAB_TOKEN_FROM", "render gitlab-backend-auth"):
            self.assertIn(needle, text)

    def test_gitlab_image_is_built_from_the_pinned_lockfile(self):
        folder = ROOT / "scripts" / "real-tools" / "gitlab-image"
        lock = json.loads((folder / "package-lock.json").read_text())
        server = lock["packages"]["node_modules/@zereight/mcp-gitlab"]
        self.assertEqual(server["version"], "3.0.0")
        self.assertIn(server["integrity"], (folder / "build.sh").read_text())
        self.assertTrue(all(p.get("integrity", "").startswith("sha512-") for k, p in lock["packages"].items() if k))
        dockerfile = (folder / "Dockerfile").read_text()
        self.assertIn("npm ci --omit=dev --ignore-scripts", dockerfile)
        self.assertEqual(len(re.findall(r"^FROM \S+@sha256:[0-9a-f]{64}", dockerfile, re.M)), 2)
        self.assertIn("USER 65532:65532", dockerfile)
        build = (folder / "build.sh").read_text()
        self.assertIn('[[ "$context" == kind-* ]]', build)
        self.assertNotIn("kind create", build)

    # --- scripts
    def script(self, name):
        return (ROOT / "scripts" / "real-tools" / name).read_text()

    def test_install_binds_only_active_namespaces(self):
        # A rebuild re-run failed: the break-in suite's uk8s-attack-probe was terminating and refused the RoleBinding.
        text = self.script("install.sh")
        start = text.index("namespaces=$(k get namespaces")
        pipeline = text[start:text.index("\n", text.index("paste -sd, -)", start))]
        sample = "uk8s-agents Active\\nuk8s-attack-probe Terminating\\nuk8s-pki Active\\nkagent Active\\nuk8s-platform-tools Active\\n"
        script = "k() { printf '" + sample + "'; }\n" + pipeline + '\nprintf "%s" "$namespaces"\n'
        result = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
        self.assertEqual(result.stdout, "uk8s-agents,uk8s-platform-tools", result.stderr)

    def test_install_applies_grants_only_when_there_are_any(self):
        # VM 202 proof 2026-11-28: RT-01 left the grants list empty and kubectl apply refused it, failing the tools step.
        text = self.script("install.sh")
        start = text.index("grants=$(render grants")
        block = text[start:text.index("\nfi\n", start) + 4]
        for items, applied in (("[]", False), ('[{"kind":"HTTPRoute"}]', True)):
            script = ("render() { printf '%s' '{\"items\":" + items + "}'; }\napply() { cat >/dev/null; echo APPLIED; }\n"
                      "SETTINGS=s; servers=x\n" + block)
            result = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual("APPLIED" in result.stdout, applied, result.stdout)

    def test_scripts_guard_context_memory_and_secrets(self):
        for name in ("install.sh", "prove.sh", "prove-gitlab.sh"):
            text = self.script(name)
            self.assertIn('[[ "$context" == kind-* ]]', text)
            self.assertIn("(( available >= 5 ))", text)
            self.assertIn('k() { kubectl --context "$context" "$@"; }', text)
            calls = [l for l in text.splitlines() if not l.lstrip().startswith("#")
                     and re.search(r"(^|[|;&(]\s*)kubectl\s", l) and "--context" not in l]
            self.assertEqual(calls, [], name)
            self.assertNotRegex(text, r"\brm -rf? (?!\"\$work\")", name)
            self.assertNotIn("bash -c", text)
        install = self.script("install.sh")
        self.assertIn("GitLab disabled", install)
        self.assertIn('--from-file="$entry=/dev/stdin"', install)
        self.assertIn('stat -c %a "$source_file")" = 600', install)
        self.assertNotRegex(self.script("prove.sh"), r"cat \"\$work/[^\"]*tok")
        gitlab = self.script("prove-gitlab.sh")
        self.assertNotRegex(gitlab, r"cat \"\$work/[^\"]*tok")
        # Counts only: repository content and the project path never reach the output or the evidence.
        self.assertNotRegex(gitlab, r"mcp call [^\n]*get_(merge_request|merge_request_diffs|repository_tree|file_contents) ")
        self.assertNotRegex(gitlab, r'echo [^\n]*\$project')
        self.assertIn("bash scripts/real-tools/prove-gitlab.sh", self.script("prove.sh"))

    def test_actor_tool_call_derives_the_audience(self):
        # KRO-003: owner requests no longer carry spec.audience, so the script must derive api://<name>-agent.
        text = (ROOT / "scripts" / "kro" / "actor-tool-call.sh").read_text()
        self.assertIn("audience=${audience:-api://$agent}", text)
        for example in (ROOT / "examples" / "gitops" / "secure-agents").glob("*.yaml"):
            self.assertNotRegex(example.read_text(), r"(?m)^  audience:", example.name)
        line = next(l for l in text.splitlines() if l.startswith("audience="))
        spec = (ROOT / "examples" / "gitops" / "secure-agents" / "sentinel.yaml").read_text()
        out = subprocess.run(["bash", "-c", 'spec=$(cat); agent=uk8s-sentinel-investigator-agent; ' + line + '; echo "$audience"'],
                             input=spec, capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "api://uk8s-sentinel-investigator-agent")

    def test_rebuild_runs_the_tools_step_by_default(self):
        text = (ROOT / "cluster" / "rebuild.sh").read_text()
        steps = re.search(r"^STEPS=\((.*)\)$", text, re.M).group(1).split()
        self.assertEqual(steps[steps.index("agents") + 1], "tools")
        # Only optional steps may sit between tools and smoke (kagent-fence, off by default, 2026-11-28).
        self.assertEqual(steps[steps.index("tools") + 1:steps.index("smoke")], ["kagent-fence"])
        # On by default since RT-01 grants the example agents the real tool (VM 202 proof); REAL_TOOLS=0 opts out.
        self.assertIn('[[ "$s" == tools && "${REAL_TOOLS:-1}" == 0 && "$only" != tools && "$from" != tools ]] && continue', text)
        self.assertIn("step_tools()", text)
        self.assertIn("plans tools", text)

    def test_docs_and_evidence(self):
        doc = (ROOT / "docs" / "REAL-TOOLS.md").read_text()
        for needle in ("read_api", "GITLAB_URL", "GITLAB_EGRESS_CIDR", "GITLAB_MCP_IMAGE", "GITLAB_TOKEN_SECRET_NAME",
                       "read -rs GITLAB_TOKEN", "not proven", "work-unverified"):
            self.assertIn(needle, doc)
        self.assertIn("docs/REAL-TOOLS.md", (ROOT / "BUNDLE.md").read_text())
        evidence = (ROOT / "evidence" / "real-tools.md").read_text()
        self.assertIn("exit 0", evidence)
        self.assertNotRegex(evidence, r"eyJ[A-Za-z0-9_-]{10,}")  # no JWT
        self.assertIn("RT-01", (ROOT / "BACKLOG.md").read_text())


if __name__ == "__main__":
    unittest.main()
