"""Chart-path hardening (STACK-15 kagent fence, STACK-16 controller mutual TLS, optional F3 stopgap)."""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "charts/uk8s-agent-stack"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


values = load("stack_values_hardening", ROOT / "scripts/stack/values.py")
check = load("controller_mtls_check", ROOT / "scripts/stack/controller_mtls_check.py")
prove = load("kagent_fence_prove_hardening", ROOT / "scripts/kagent-fence/prove.py")
catalog = load("catalog_render_hardening", ROOT / "tools/catalog/render.py")


def given(**extra):
    out = {key: "x" for key in values.ALLOWED}
    out.update({"model.upstreamPort": "443", "readiness.image": "registry.example.test/p@sha256:" + "a" * 64,
                "istio.revision": "1-31", "actor.modelNamespaces": "uk8s-a,uk8s-b"})
    out.update(extra)
    return out


class Values(unittest.TestCase):
    def test_both_on_by_default_with_the_controller_sidecar(self):
        v = values.build(given())
        self.assertEqual(v["hardening"], {"kagentFence": True, "controllerMtls": True})
        ctl = v["kagent"]["controller"]
        self.assertEqual(ctl["podLabels"], {"istio.io/rev": "1-31"})
        self.assertEqual(ctl["podAnnotations"]["traffic.sidecar.istio.io/includeInboundPorts"], "8083")
        self.assertEqual(ctl["podAnnotations"]["traffic.sidecar.istio.io/includeOutboundIPRanges"], "")
        self.assertIn("holdApplicationUntilProxyStarts", ctl["podAnnotations"]["proxy.istio.io/config"])

    def test_switches_turn_off(self):
        v = values.build(given(**{"hardening.kagentFence": "0", "hardening.controllerMtls": "false"}))
        self.assertEqual(v["hardening"], {"kagentFence": False, "controllerMtls": False})
        self.assertNotIn("kagent", v)

    def test_bad_switch_refused(self):
        with self.assertRaises(SystemExit):
            values.build(given(**{"hardening.kagentFence": "yes"}))

    def test_unknown_key_still_refused(self):
        with self.assertRaises(SystemExit):
            values.build(given(**{"hardening.other": "1"}))

    def test_up_sh_passes_both_switches(self):
        t = (ROOT / "scripts/stack/up.sh").read_text(encoding="utf-8")
        self.assertIn('hardening.kagentFence="${STACK_KAGENT_FENCE:-1}"', t)
        self.assertIn('hardening.controllerMtls="${STACK_CONTROLLER_MTLS:-1}"', t)

    def test_chart_default_revision_follows_the_istio_pin(self):
        lock = json.loads((ROOT / "versions.lock.json").read_text())["components"]["istio"]["version"]
        chart = yaml.safe_load((CHART / "values.yaml").read_text())
        self.assertEqual(chart["kagent"]["controller"]["podLabels"]["istio.io/rev"], "-".join(lock.split(".")[:2]))
        self.assertIs(chart["hardening"]["kagentFence"], True)
        self.assertIs(chart["hardening"]["controllerMtls"], True)


class Templates(unittest.TestCase):
    def setUp(self):
        self.hard = (CHART / "templates/kagent-hardening.tpl").read_text(encoding="utf-8")
        self.net = (CHART / "templates/controller-network.tpl").read_text(encoding="utf-8")

    def test_fence_isolates_kagent_release_pods_only(self):
        self.assertIn("name: uk8s-kagent-fence-default-deny", self.hard)
        self.assertIn("values: [kagent, kagent-tools]", self.hard)
        self.assertIn("app.kubernetes.io/instance: {{ .Release.Name }}", self.hard)
        self.assertNotIn("ipBlock", self.hard)

    def test_controller_admits_kagent_own_pods_when_fenced(self):
        block = self.net.split("{{- if .Values.hardening.kagentFence }}", 1)[1].split("{{- end }}", 1)[0]
        self.assertIn("app.kubernetes.io/component: ui", block)
        self.assertIn("app.kubernetes.io/component: controller", block)

    def test_authorization_policy_names_both_gateways(self):
        self.assertIn("action: DENY", self.hard)
        self.assertIn("- /agents/*", self.hard)
        self.assertIn('$td .Values.gateway.appNamespace $appSa', self.hard)
        self.assertIn('$td .Release.Namespace .Values.hardening.stackGatewayServiceAccount', self.hard)
        self.assertIn('fail "hardening.controllerMtls needs kagent.controller.podLabels.istio.io/rev', self.hard)

    def test_readiness_route_names_the_service_under_mtls(self):
        t = (CHART / "templates/readiness-routes.tpl").read_text(encoding="utf-8")
        self.assertIn('"service" (dict "name" "kagent-controller" "namespace" "kagent" "port" 8083)', t)

    @unittest.skipUnless(os.environ.get("STACK_HELM_ARCHIVES"), "set STACK_HELM_ARCHIVES for pinned Helm artifacts")
    def test_pinned_render_on_and_off(self):
        with tempfile.TemporaryDirectory() as temporary:
            stage = Path(temporary) / "uk8s-agent-stack"
            subprocess.run([sys.executable, str(CHART / "prepare.py"), "--archives",
                            os.environ["STACK_HELM_ARCHIVES"], str(stage)], check=True, capture_output=True)
            tools = Path(temporary) / "catalog.json"
            tools.write_bytes(subprocess.check_output([sys.executable, str(ROOT / "tools/catalog/render.py"), "helm-values"]))
            fixture = Path(temporary) / "fixture.yaml"
            fixture.write_text(yaml.safe_dump({
                "model": {"name": "m", "upstreamHost": "model.example.invalid", "existingSecret": "model"},
                "gateway": {"existingTlsSecret": "tls", "istioCaAddress": "https://istio.example.invalid:15012",
                            "actorJwksUrl": "https://actor.example.invalid/jwks.json",
                            "probeIssuer": "https://probe.example.invalid",
                            "probeJwksUrl": "https://probe.example.invalid/jwks.json", "probeSubject": "s"},
                "readiness": {"image": f"registry.example.invalid/python@sha256:{'a' * 64}", "existingCredentialsSecret": "p"},
            }))

            def render(*extra):
                out = subprocess.run(["helm", "template", "substrate", str(stage), "-n", "ate-system", "-f", str(fixture),
                                      "-f", str(tools), *extra], capture_output=True, text=True)
                return out.returncode, out.stdout + out.stderr

            code, on = render()
            self.assertEqual(code, 0, on[-500:])
            docs = {(d["kind"], d["metadata"].get("namespace"), d["metadata"]["name"]): d
                    for d in yaml.safe_load_all(on) if d}
            policy = docs[("AuthorizationPolicy", "kagent", "uk8s-a2a-gateway-only")]
            self.assertEqual(policy["spec"]["rules"][0]["from"][0]["source"]["notPrincipals"],
                             ["cluster.local/ns/uk8s-stack-app/sa/uk8s-stack-app",
                              "cluster.local/ns/ate-system/sa/uk8s-stack-gateway"])
            self.assertIn(("NetworkPolicy", "kagent", "uk8s-kagent-fence-default-deny"), docs)
            self.assertIn(("ReferenceGrant", "kagent", "uk8s-stack-readiness-a2a"), docs)
            route = docs[("HTTPRoute", "ate-system", "uk8s-stack-test-agent")]
            self.assertEqual(route["spec"]["rules"][0]["backendRefs"][0]["kind"], "Service")
            ctl = docs[("Deployment", "kagent", "kagent-controller")]["spec"]["template"]["metadata"]
            self.assertEqual(ctl["labels"]["istio.io/rev"], "1-31")
            self.assertEqual(ctl["annotations"]["traffic.sidecar.istio.io/includeInboundPorts"], "8083")
            peers = docs[("NetworkPolicy", "kagent", "uk8s-stack-controller")]["spec"]["ingress"][0]["from"]
            self.assertEqual(len(peers), 5)
            code, off = render("--set", "hardening.kagentFence=false", "--set", "hardening.controllerMtls=false")
            self.assertEqual(code, 0, off[-500:])
            self.assertNotIn("uk8s-a2a-gateway-only", off)
            self.assertNotIn("uk8s-kagent-fence-default-deny", off)
            code, bad = render("--set", "kagent.controller.podLabels.istio\\.io/rev=")
            self.assertNotEqual(code, 0)
            self.assertIn("hardening.controllerMtls needs", bad)


class Graph(unittest.TestCase):
    def settings(self, **extra):
        base = (ROOT / "rgd/uk8s-secure-agent.yaml").read_text(encoding="utf-8")
        s = {key: "fixture-placeholder" for key in re.findall(catalog.PLACEHOLDER, base)}
        s.update({"EMAIL_DOMAIN": "example.test", "ENV": "proof", "GATEWAY_DNS_SUFFIX": "example.test",
                  "JWT_ISSUER": "https://kubernetes.default.svc.cluster.local", "MODEL_NAME": "m",
                  "JWKS_URL": "https://kubernetes.default.svc.cluster.local/openid/v1/jwks",
                  "AGENT_JWKS_URL": "https://idp.ate-system.svc/openid/v1/jwks",
                  "MODEL_GATEWAY_URL": "https://model.example.test/v1", "MODEL_ROUTE_AUDIENCE": "model",
                  "SKILLS_OCI_REPOSITORY": "registry.example.test/skills", "SELF_TEST_API_CIDRS": "192.0.2.1/32",
                  "SELF_TEST_AGENT_ORIGIN": "https://uk8s-proof.example.test",
                  "SELF_TEST_IMAGE": "registry.example.test/python@sha256:" + "a" * 64,
                  "SELF_TEST_JWT_ISSUER": "https://kubernetes.default.svc.cluster.local",
                  "SELF_TEST_JWKS_URL": "https://kubernetes.default.svc.cluster.local/openid/v1/jwks",
                  "KAGENT_NAMESPACE": "kagent", "KAGENT_CONTROLLER_SERVICE": "kagent-controller"})
        s.update(extra)
        return s

    def nodes(self, settings):
        graph = catalog.agent_graph(catalog.catalogue(ROOT / "catalog", settings), settings)
        catalog.check_graph(graph)
        return {n["id"]: n["template"] for n in graph["spec"]["resources"]}

    def test_mtls_routes_to_the_controller_service_with_a_grant(self):
        n = self.nodes(self.settings(CONTROLLER_MTLS="true"))
        self.assertEqual(n["agentRoute"]["spec"]["rules"][0]["backendRefs"],
                         [{"group": "", "kind": "Service", "name": "kagent-controller", "namespace": "kagent",
                           "port": 8083, "weight": 1}])
        grant = n["a2aGrant"]
        self.assertEqual(grant["metadata"]["namespace"], "kagent")
        self.assertEqual(grant["spec"]["to"], [{"group": "", "kind": "Service", "name": "kagent-controller"}])
        self.assertEqual(grant["spec"]["from"][0]["kind"], "HTTPRoute")

    def test_without_mtls_the_static_backend_stays(self):
        n = self.nodes(self.settings(CONTROLLER_MTLS="false"))
        self.assertNotIn("a2aGrant", n)
        self.assertEqual(n["agentRoute"]["spec"]["rules"][0]["backendRefs"][0]["kind"], "AgentgatewayBackend")

    def test_catalog_settings_follow_the_release(self):
        t = (ROOT / "scripts/stack/catalog-up.sh").read_text(encoding="utf-8")
        self.assertIn("jq -r '.hardening.controllerMtls // false'", t)
        self.assertIn("CONTROLLER_MTLS=$mtls", t)


class Rebuild(unittest.TestCase):
    def setUp(self):
        self.t = (ROOT / "cluster/rebuild.sh").read_text(encoding="utf-8")

    def test_chart_steps_in_order(self):
        self.assertIn("STEPS=(preflight stack catalog agents kagent-fence frontdoor controller-mtls f3-stopgap observability "
                      "smoke attack connectivity)", self.t)

    def test_defaults(self):
        self.assertIn('"${KAGENT_FENCE:-$([[ "$REBUILD_PATH" == chart ]] && echo 1 || echo 0)}" != 1', self.t)
        self.assertIn('"${CONTROLLER_MTLS:-1}" != 1', self.t)
        self.assertIn('"${F3_STOPGAP:-0}" != 1', self.t)
        self.assertIn('STACK_KAGENT_FENCE="${KAGENT_FENCE:-1}" STACK_CONTROLLER_MTLS="${CONTROLLER_MTLS:-1}"', self.t)

    def plan(self, env, path="chart"):
        """Run the step planner of rebuild.sh alone (the loop between 'planned=()' and 'plans()')."""
        head = self.t.split("planned=()", 1)[1].split("plans() {", 1)[0]
        steps = self.t.split("    STEPS=(preflight stack", 1)[1].split(")", 1)[0]
        script = 'REBUILD_PATH=%s; STEPS=(preflight stack%s); from=""; only=""; planned=()%s echo "${planned[*]}"' % (
            path, steps, head)
        out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env={"PATH": os.environ["PATH"], **env})
        return out.stdout.split()

    def test_planner(self):
        self.assertEqual(self.plan({}), ["stack", "catalog", "agents", "kagent-fence", "frontdoor", "controller-mtls",
                                         "observability", "smoke", "attack", "connectivity"])
        self.assertIn("f3-stopgap", self.plan({"F3_STOPGAP": "1"}))
        off = self.plan({"KAGENT_FENCE": "0", "CONTROLLER_MTLS": "0"})
        self.assertNotIn("kagent-fence", off)
        self.assertNotIn("controller-mtls", off)
        # The legacy path keeps the fence off unless asked.
        self.assertNotIn("kagent-fence", self.plan({}, path="legacy"))

    def test_f3_records_its_own_before_state(self):
        self.assertIn('F3_BEFORE="$before" bash "$ROOT/scripts/f3-stopgap/apply.sh" "$CTX"', self.t)
        for f in ("apply.sh", "rollback.sh"):
            s = (ROOT / "scripts/f3-stopgap" / f).read_text(encoding="utf-8")
            self.assertIn("BEFORE=${F3_BEFORE:-$ROOT/evidence/f3-stopgap-before-configmap.yaml}", s)


class FenceProof(unittest.TestCase):
    def test_chart_profile(self):
        chart = prove.PROFILES["chart"]
        self.assertEqual(prove.selector(chart["pods"]), "app.kubernetes.io/instance=substrate,app.kubernetes.io/name=kagent")
        names = [d[0] for d in chart["destinations"]]
        self.assertEqual(names, ["controller-health", "controller-api", "controller-a2a-card", "ui", "tools-mcp", "postgres"])
        self.assertEqual(json.loads(prove.open_policy(chart["pods"]))["spec"]["podSelector"]["matchLabels"], chart["pods"])
        self.assertEqual(json.loads(prove.open_policy())["spec"]["podSelector"]["matchLabels"],
                         {"app.kubernetes.io/instance": "kagent"})


class MtlsCheck(unittest.TestCase):
    APP = "cluster.local/ns/uk8s-stack-app/sa/uk8s-stack-app"
    STACK = "cluster.local/ns/ate-system/sa/uk8s-stack-gateway"

    def policy(self, action="DENY", principals=None, paths=("/agents/*",)):
        return {"spec": {"action": action, "rules": [{"from": [{"source": {"notPrincipals": principals or [self.APP, self.STACK]}}],
                                                      "to": [{"operation": {"paths": list(paths)}}]}]}}

    def test_policy(self):
        self.assertTrue(check.policy_ok(self.policy(), [self.APP, self.STACK])[0])
        self.assertFalse(check.policy_ok(self.policy(action="ALLOW"), [self.APP, self.STACK])[0])
        self.assertFalse(check.policy_ok(self.policy(principals=[self.APP]), [self.APP, self.STACK])[0])
        self.assertFalse(check.policy_ok(self.policy(paths=("/agents/uk8s-*",)), [self.APP, self.STACK])[0])

    def test_routes(self):
        routes = [{"metadata": {"namespace": "uk8s-a", "name": "r"},
                   "spec": {"rules": [{"matches": [{"path": {"value": "/agents/uk8s-a/uk8s-a-agent/"}}],
                                       "backendRefs": [{"group": "", "kind": "Service", "name": "kagent-controller"}]}]}},
                  {"metadata": {"namespace": "ate-system", "name": "m"},
                   "spec": {"rules": [{"matches": [{"path": {"value": "/model"}}], "backendRefs": [{"name": "x"}]}]}},
                  {"metadata": {"namespace": "uk8s-b", "name": "r"},
                   "spec": {"rules": [{"matches": [{"path": {"value": "/agents/uk8s-b/uk8s-b-agent/"}}],
                                       "backendRefs": [{"kind": "AgentgatewayBackend", "name": "uk8s-b-agent"}]}]}}]
        got = check.agent_routes(routes)
        self.assertEqual([(n, k) for n, k, _ in got], [("uk8s-a/r", ["Service/kagent-controller"]),
                                                       ("uk8s-b/r", ["AgentgatewayBackend/uk8s-b-agent"])])

    def test_counter_and_sidecar(self):
        p = "spiffe://" + self.APP
        text = ('istio_tcp_connections_opened_total{reporter="destination",source_principal="%s",'
                'connection_security_policy="mutual_tls"} 3\n'
                'istio_tcp_connections_opened_total{reporter="destination",source_principal="%s",'
                'connection_security_policy="none"} 9\n' % (p, p))
        self.assertEqual(check.count_mtls(text, p), 3)
        self.assertTrue(check.sidecar({"spec": {"containers": [{"name": "controller"}],
                                                "initContainers": [{"name": "istio-proxy"}]}}))
        self.assertFalse(check.sidecar({"spec": {"containers": [{"name": "controller"}]}}))

    def test_refuses_the_workbench(self):
        self.assertEqual(check.main(["--context", "kind-kagent-lab"]), 2)
        self.assertEqual(check.main(["--context", "prod"]), 2)


class MatrixDecision(unittest.TestCase):
    def test_403_without_egress_error_has_no_component_attribution(self):
        matrix = load("connectivity_run_hardening", ROOT / "tests/connectivity/run.py")
        self.assertEqual(matrix.a2a_egress_decision(403, ""), "refused-403-no-egress-error")
        self.assertEqual(matrix.a2a_egress_decision(403, "authorization failed"), "egress-path-denied")
        self.assertEqual(matrix.a2a_egress_decision(403, "upstream connect error"), "http-403")


real = load("real_tools_render_hardening", ROOT / "scripts/real-tools/render.py")


class StaleBindings(unittest.TestCase):
    """Review blocker: the stale-binding cleanup deletes only catalog-managed bindings in owned agent namespaces."""

    def ns(self, name, owned=True):
        meta = {"name": name, "labels": {}, "annotations": {}}
        if owned:
            meta["labels"]["app.kubernetes.io/part-of"] = name
            meta["annotations"]["uk8s.io/pod-security-exception"] = "substrate-worker"
        return {"metadata": meta}

    def rb(self, ns, managed=True, role="uk8s-k8s-reader", name="uk8s-k8s-reader"):
        labels = {"app.kubernetes.io/name": "uk8s-k8s-reader"}
        if managed:
            labels["uk8s.io/catalog-managed"] = "true"
        return {"metadata": {"name": name, "namespace": ns, "labels": labels},
                "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": role},
                "subjects": [{"kind": "ServiceAccount", "name": "uk8s-k8s-reader", "namespace": "uk8s-tools-k8s"}]}

    def test_created_bindings_carry_the_label(self):
        for item in real.k8s_bindings(["uk8s-overseer-health"]):
            self.assertEqual(item["metadata"]["labels"]["uk8s.io/catalog-managed"], "true")

    def test_only_owned_managed_ungranted(self):
        namespaces = [self.ns("uk8s-a"), self.ns("uk8s-b"), self.ns("uk8s-c", owned=False), self.ns("kube-system", owned=False),
                      self.ns("uk8s-d"), self.ns("uk8s-e"), self.ns("uk8s-stack-proof")]
        bindings = [self.rb("uk8s-a"), self.rb("uk8s-b"), self.rb("uk8s-c"), self.rb("kube-system"),
                    self.rb("uk8s-d", managed=False), self.rb("uk8s-e", role="cluster-admin"), self.rb("uk8s-stack-proof")]
        stale = real.stale_bindings(bindings, namespaces, ["uk8s-b"])
        self.assertEqual([meta["namespace"] for meta in stale], ["uk8s-a"])

    def test_catalog_up_deletes_only_the_checked_binding(self):
        owned = ["uk8s-a", "uk8s-role", "uk8s-subject", "uk8s-group", "uk8s-extra"]
        allowed = self.rb("uk8s-a")
        allowed["metadata"].update(uid="checked-uid", resourceVersion="17")
        wrong_subject = self.rb("uk8s-subject")
        wrong_subject["subjects"][0]["name"] = "other-account"
        wrong_group = self.rb("uk8s-group")
        wrong_group["roleRef"]["apiGroup"] = "other.example"
        extra_subject = self.rb("uk8s-extra")
        extra_subject["subjects"].append(extra_subject["subjects"][0].copy())
        bindings = [allowed, self.rb("uk8s-a", name="other-binding"),
                    self.rb("uk8s-role", role="cluster-admin"), wrong_subject, wrong_group, extra_subject]

        script = (ROOT / "scripts/stack/catalog-up.sh").read_text(encoding="utf-8")
        step = script[script.index("step_bindings() {"):script.index("step_frontdoor() {")]
        stub = r"""
exec 3>&1
K=(fake_kubectl)
say() { :; }
die() { echo "$*" >&2; exit 1; }
fake_kubectl() {
  case "$1 $2" in
    "get secureagents.kro.run") printf '%s\n' '{"items": []}' ;;
    "get rolebindings") printf '%s\n' "$BINDINGS" ;;
    "get namespaces") printf '%s\n' "$NAMESPACES" ;;
    "delete --raw") { printf '%s\n' "$3"; cat; } >&3 ;;
    "-n uk8s-tools-gitlab") return 1 ;;
    *) die "unexpected kubectl call: $*" ;;
  esac
}
"""
        env = {**os.environ, "ROOT": str(ROOT), "BINDINGS": json.dumps({"items": bindings}),
               "NAMESPACES": json.dumps({"items": [self.ns(ns) for ns in owned]})}
        run = subprocess.run(["bash", "-euo", "pipefail", "-c", stub + step + "\nstep_bindings"],
                             env=env, capture_output=True, text=True, check=True)
        path, body = run.stdout.split("\n", 1)
        self.assertEqual(path, "/apis/rbac.authorization.k8s.io/v1/namespaces/uk8s-a/rolebindings/uk8s-k8s-reader")
        self.assertEqual(json.loads(body)["preconditions"], {"uid": "checked-uid", "resourceVersion": "17"})
        for binding in bindings[1:]:
            meta = binding["metadata"]
            self.assertIn(f'leaving catalog-labeled RoleBinding {meta["namespace"]}/{meta["name"]}', run.stderr)


class BindingsCheckInventory(unittest.TestCase):
    """Review blocker: bindings-check.sh fails when the SecureAgent inventory cannot be read or is incomplete."""

    def run_with(self, inventory_json):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "kubectl"
            fake.write_text("#!/usr/bin/env bash\n"
                            "if [[ \" $* \" == *' secureagents.kro.run '* ]]; then %s; fi\n"
                            "if [[ \" $* \" == *' auth can-i '* ]]; then echo no; exit 1; fi\n" % inventory_json)
            fake.chmod(0o755)
            env = {**os.environ, "PATH": "%s:%s" % (d, os.environ["PATH"])}
            return subprocess.run(["bash", str(ROOT / "scripts/stack/bindings-check.sh"), "--cluster", "uk8s-x"],
                                  capture_output=True, text=True, env=env)

    def test_failed_inventory_fails(self):
        r = self.run_with("exit 1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("cannot read a nonempty SecureAgent inventory", r.stdout)

    def test_empty_inventory_fails(self):
        r = self.run_with("echo '{\"items\": []}'; exit 0")
        self.assertEqual(r.returncode, 1)

    def test_missing_agents_fail(self):
        r = self.run_with("echo '{\"items\": [{\"metadata\": {\"name\": \"uk8s-platform-hello\"}, \"spec\": {\"tools\": []}}]}'; exit 0")
        self.assertEqual(r.returncode, 1)
        self.assertIn("expected agents missing", r.stdout)


class GitlabProofSafety(unittest.TestCase):
    """Review blockers: no merge request IID in output, no write call against a real project."""

    def setUp(self):
        self.t = (ROOT / "scripts/real-tools/prove-gitlab.sh").read_text(encoding="utf-8")

    def test_iid_compared_not_printed(self):
        self.assertIn('"200 ok iid-match" "$control $iid_match"', self.t)
        self.assertNotIn('"200 ok iid=$mr"', self.t)

    def test_write_probes_target_a_nonexistent_project(self):
        block = self.t.split("for write in", 1)[1].split("done", 1)[0]
        self.assertIn('--arg p "$WRITE_PROBE_PROJECT" --arg m "$WRITE_PROBE_MR"', block)
        self.assertNotIn('"$project"', block)
        self.assertNotIn('"$mr"', block)
        self.assertIn('"400 refused"', block)

    def test_no_committed_iid(self):
        for path in (ROOT / "evidence").rglob("*"):
            if path.is_file() and path.suffix in (".md", ".txt", ".json"):
                self.assertIsNone(re.search(r"ok iid=[0-9]", path.read_text(encoding="utf-8", errors="replace")), path)


class GitlabOrdering(unittest.TestCase):
    def test_release_includes_gitlab_only_once_deployed(self):
        up = (ROOT / "scripts/stack/up.sh").read_text(encoding="utf-8")
        self.assertIn('-n uk8s-tools-gitlab get deployment uk8s-gitlab-reader-mcp >/dev/null 2>&1; then\n    include=(--include gitlab-readonly)', up)
        rb = (ROOT / "cluster/rebuild.sh").read_text(encoding="utf-8")
        self.assertIn("any(.name == \"gitlab-readonly\")", rb)
        self.assertIn('bash "$ROOT/scripts/stack/up.sh" --cluster "$CLUSTER" --only release', rb)


gitlab_live = load("gitlab_live_check", ROOT / "scripts/stack/gitlab_live_check.py")


class GitlabLiveCheck(unittest.TestCase):
    """STACK-17 on the chart path: scripts/stack/gitlab_live_check.py (live run 2026-11-29)."""

    def test_reads_the_tool_name_agentgateway_logs(self):
        """Defect C11 (live 2026-11-29): agentgateway v1.7.0 logs gen_ai.tool.name, so no tools/call line matched."""
        line = {"route": "uk8s-lookout-review/uk8s-gitlab-reader-mcp-route", "gen_ai.tool.name": "get_merge_request",
                "http.status": "200", "_t": 100.0}
        self.assertEqual(gitlab_live.tool_lines([line], gitlab_live.SERVER, "get_merge_request", 99.0, 101.0), [line])
        self.assertEqual(gitlab_live.tool_lines([line], gitlab_live.SERVER, "push_files", 99.0, 101.0), [])

    def test_state_word_is_not_read_from_an_echo(self):
        self.assertEqual(gitlab_live.state_word("State: opened, 3 files changed"), "opened")
        self.assertEqual(gitlab_live.state_word("I could not tell: opened, merged, closed or locked"), "")

    def test_sandbox_and_route_line_selection(self):
        """The live check's new steps (2026-11-29): raw sandbox calls are the app listener lines on Lookout's GitLab route
        without an actor subject; the gateway-authorization step reads the stack gateway's readiness route only."""
        route = "%s/%s-route" % (gitlab_live.AGENT, gitlab_live.SERVER)
        raw = {"route": route, "http.status": "401", "reason": "JwtAuth", "_t": 100.0}
        actor = {"route": route, "http.status": "200", "jwt.sub": "actor/x/session-1", "_t": 100.0}
        late = dict(raw, _t=500.0)
        self.assertEqual(gitlab_live.sandbox_lines([raw, actor, late], 99.0, 101.0), [raw])
        mine = {"route": gitlab_live.READINESS_ROUTE, "_t": 100.0}
        other = {"route": "ate-system/uk8s-stack-kubernetes-readonly", "_t": 100.0}
        self.assertEqual(gitlab_live.route_lines([mine, other], gitlab_live.READINESS_ROUTE, 99.0, 101.0), [mine])
        self.assertEqual(json.loads(gitlab_live.mcp_body(None, "notifications/initialized")),
                         {"jsonrpc": "2.0", "method": "notifications/initialized"})
        text = (ROOT / "scripts/stack/gitlab_live_check.py").read_text(encoding="utf-8")
        body = text[text.index("def probe_route_calls"):text.index("def decide")]
        self.assertIn("WRITE_PROBE_PROJECT", body)  # every probe call names the nonexistent target
        self.assertNotIn("print(", body)  # no token or body is printed
        self.assertIn('server_hostname=TOOLS_HOST', body)  # TLS verified for the tools host
        self.assertIn('create_default_context(cafile=str(ca))', body)

    def test_reads_the_kagent_api_group(self):
        """Defect C10 (live 2026-11-29): RemoteMCPServer is in api.kagent.dev; kagent.dev does not exist."""
        text = (ROOT / "scripts/stack/gitlab_live_check.py").read_text(encoding="utf-8")
        self.assertIn('"remotemcpservers.api.kagent.dev"', text)
        self.assertNotRegex(text, r'"[a-z]+\.kagent\.dev"')
    URL = "https://uk8s-gitlab-reader-mcp.uk8s-lab.example.test:8443/mcp/uk8s-lookout-review/uk8s-gitlab-reader-mcp"

    def test_probe_names_only_the_nonexistent_target(self):
        cmd = gitlab_live.probe_command(self.URL)
        self.assertIn(gitlab_live.WRITE_PROBE_PROJECT, cmd)
        self.assertIn('"merge_request_iid":"%s"' % gitlab_live.WRITE_PROBE_MR, cmd)
        for tool in gitlab_live.WRITE_TOOLS + (gitlab_live.UNGRANTED_READ, gitlab_live.CONTROL_TOOL):
            self.assertIn('"name":"%s"' % tool, cmd)
        # the control runs first, on the same session as the refused calls
        self.assertLess(cmd.index(gitlab_live.CONTROL_TOOL), min(cmd.index(t) for t in gitlab_live.WRITE_TOOLS))
        self.assertEqual(cmd.count("Mcp-Session-Id: $S"), 3 + len(gitlab_live.WRITE_TOOLS))  # initialized, control, writes, ungranted read

    def test_probe_refuses_an_unexpected_url(self):
        for url in ("", "https://h/x'; rm -r /", "file:///etc/passwd", "https://h/`id`"):
            with self.assertRaises(ValueError):
                gitlab_live.probe_command(url)

    def test_lines_match_server_tool_and_window(self):
        lines = [
            {"route": "uk8s-lookout-review/uk8s-gitlab-reader-mcp", "mcp.tool.name": "push_files", "http.status": "400", "_t": 100.0},
            {"route": "uk8s-lookout-review/uk8s-gitlab-reader-mcp", "mcp.tool.name": "push_files", "http.status": "400", "_t": 500.0},
            {"route": "uk8s-lookout-review/uk8s-k8s-reader-mcp", "mcp.tool.name": "push_files", "http.status": "400", "_t": 100.0},
            {"route": "uk8s-lookout-review/uk8s-gitlab-reader-mcp", "mcp.tool.name": "push_files", "http.status": "200",
             "_t": 100.0, "src.addr": "127.0.0.1:5000"},
        ]
        got = gitlab_live.tool_lines(lines, gitlab_live.SERVER, "push_files", 99.0, 101.0)
        self.assertEqual(len(got), 1)
        self.assertEqual(gitlab_live.decide(got, 400)[0], True)
        self.assertEqual(gitlab_live.decide(got, 200)[0], False)
        self.assertEqual(gitlab_live.decide([], 400)[0], False)

    def test_authorization_refusal_requires_matching_client_and_gateway_400(self):
        tool = "push_files"
        denial = {"gen_ai.tool.name": tool, "http.status": "400", "reason": "Authorization", "_t": 100.0}

        def refused(client_status, *lines):
            return gitlab_live.authorization_refused(client_status, lines, tool, (99.0, 101.0))[0]

        self.assertTrue(refused(400, denial))
        for status in (0, 200, 202, 401, 403, 404, 500):
            with self.subTest(status=status):
                wrong_status = {**denial, "http.status": str(status)}
                self.assertFalse(refused(status, denial))
                self.assertFalse(refused(400, wrong_status))
                self.assertFalse(refused(status, wrong_status))
        self.assertFalse(refused(400, dict(denial, reason="JwtAuth")))
        self.assertFalse(refused(400, dict(denial, _t=500.0)))
        self.assertFalse(refused(400, {**denial, "gen_ai.tool.name": "merge_merge_request"}))
        self.assertFalse(refused(400, denial, denial))

    def test_state_word_only(self):
        self.assertEqual(gitlab_live.state_word("The merge request is Merged; 3 files changed."), "merged")
        self.assertEqual(gitlab_live.state_word("I could not read it."), "")

    def test_never_prints_the_project_or_iid(self):
        text = (ROOT / "scripts/stack/gitlab_live_check.py").read_text(encoding="utf-8")
        self.assertIn('replace(mr, "<IID>")', text)
        self.assertIn("L.secrets = sorted(set(L.secrets) | {v for v in (project,", text)


class GitlabStackRender(unittest.TestCase):
    """Defect C6 (live 2026-11-29): the GitLab render's standalone egress allow isolated the chart app listener."""

    def setUp(self):
        rt = load("real_tools_fixtures", ROOT / "tests/test_real_tools.py")  # fixtures only
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.kro = base / "catalog.env"
        self.kro.write_text(rt.KRO.replace("uk8s-platform-gateway", "uk8s-stack-app"))
        self.real = base / "real-tools.env"
        self.real.write_text(rt.GITLAB)

    def tearDown(self):
        self.tmp.cleanup()

    def render(self, mode):
        out = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/real-tools/render.py"), mode, str(self.kro),
                              str(self.real)], capture_output=True, text=True, check=True).stdout
        return json.loads(out)["items"]

    def test_stack_render_has_no_gateway_egress_policy(self):
        lab = self.render("gitlab")
        stack = self.render("gitlab-stack")
        names = lambda items: {(i["kind"], i["metadata"]["name"]) for i in items}
        self.assertIn(("NetworkPolicy", "uk8s-gateway-real-tools-gitlab"), names(lab))
        self.assertEqual(names(stack), names(lab) - {("NetworkPolicy", "uk8s-gateway-real-tools-gitlab")})
        # nothing in the stack render selects the app listener's pods for egress
        for item in stack:
            if item["kind"] == "NetworkPolicy":
                self.assertEqual(item["metadata"]["namespace"], "uk8s-tools-gitlab")

    def test_catalog_up_uses_the_stack_render_and_removes_a_stale_policy(self):
        text = (ROOT / "scripts/stack/catalog-up.sh").read_text(encoding="utf-8")
        body = text[text.index("step_gitlab() {"):text.index("drop_undeployed() {")]
        self.assertNotIn('render.py" gitlab "', body)
        self.assertEqual(body.count('render.py" gitlab-stack "$SETTINGS_FILE" "$real"'), 2)
        self.assertIn('-n "$(setting GATEWAY_NAMESPACE)" delete networkpolicy uk8s-gateway-real-tools-gitlab --ignore-not-found', body)

    def test_stack_render_admits_the_readiness_gateway(self):
        """Defect C9 (live 2026-11-29): the GitLab server admitted only the app listener, so the release's readiness
        gateway (helm test tools hook) never reached it and helm test failed after its deadline."""
        gw = Path(self.tmp.name) / "stack-gateway.env"
        gw.write_text("GATEWAY_NAMESPACE=ate-system\nGATEWAY_SERVICE_ACCOUNT=uk8s-stack-gateway\n"
                      "GATEWAY_POD_LABEL=uk8s-stack-gateway\nTRUST_DOMAIN=cluster.local\n"
                      "TOOLS_HOST=uk8s-stack-tools.ate-system.svc.cluster.local\n")
        self.kro.write_text(self.kro.read_text() + "\nSELF_TEST_AGENT_ORIGIN=https://uk8s-lab.stack.example.test:8443\n")
        out = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/real-tools/render.py"), "gitlab-stack",
                              str(self.kro), str(self.real), str(gw)], capture_output=True, text=True, check=True).stdout
        items = {(i["kind"], i["metadata"]["name"]): i for i in json.loads(out)["items"]}
        principals = items[("AuthorizationPolicy", "uk8s-allow-gateway")]["spec"]["rules"][0]["from"][0]["source"]["principals"]
        self.assertIn("cluster.local/ns/ate-system/sa/uk8s-stack-gateway", principals)
        self.assertTrue(any(p.endswith("/ns/uk8s-stack-app/sa/uk8s-stack-app") for p in principals))
        sources = items[("NetworkPolicy", "uk8s-tool-flows")]["spec"]["ingress"][0]["from"]
        names = {(s["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"],
                  s["podSelector"]["matchLabels"]["app.kubernetes.io/name"]) for s in sources}
        self.assertEqual(names, {("ate-system", "uk8s-stack-gateway"), ("uk8s-stack-app", "uk8s-stack-app")})
        # the server's DNS-rebinding guard compares the whole Host: the readiness host and the per-server tool host
        # (with the app port, as agents call it) are allowed; the GitLab guard answered 403 to both before
        env = [c for c in items[("Deployment", "uk8s-gitlab-reader-mcp")]["spec"]["template"]["spec"]["containers"]
               if c["name"] == "mcp"][0]["env"]
        hosts = [v["value"] for v in env if v["name"] == "MCP_ALLOWED_HOSTS"][0].split(",")
        kro = dict(line.split("=", 1) for line in self.kro.read_text().splitlines() if "=" in line and not line.startswith("#"))
        server_host = "uk8s-gitlab-reader-mcp.uk8s-%s.%s" % (kro["ENV"], kro["GATEWAY_DNS_SUFFIX"])
        for host in ("uk8s-stack-tools.ate-system.svc.cluster.local", server_host, server_host + ":8443"):
            self.assertIn(host, hosts)
        self.assertEqual(len(hosts), len(set(hosts)))
        # without the stack gateway settings: the app listener only (unchanged lab behaviour)
        bare = {(i["kind"], i["metadata"]["name"]): i for i in self.render("gitlab-stack")}
        self.assertNotIn("cluster.local/ns/ate-system/sa/uk8s-stack-gateway",
                         bare[("AuthorizationPolicy", "uk8s-allow-gateway")]["spec"]["rules"][0]["from"][0]["source"]["principals"])
        # catalog-up passes the stack gateway settings to both gitlab-stack renders
        text = (ROOT / "scripts/stack/catalog-up.sh").read_text(encoding="utf-8")
        body = text[text.index("step_gitlab() {"):text.index("drop_undeployed() {")]
        self.assertEqual(body.count('gitlab-stack "$SETTINGS_FILE" "$real" "$work/stack-gateway.env"'), 2)
        self.assertIn("get deploy uk8s-stack-gateway -o jsonpath='{.spec.template.spec.serviceAccountName}'", body)
        self.assertIn("TOOLS_HOST=uk8s-stack-tools.ate-system.svc.cluster.local", body)

    def test_readiness_backend_sends_the_gateway_bearer(self):
        """Defect C8 (live 2026-11-29): the helm test tools hook got 401 from the GitLab server (no bearer)."""
        out = subprocess.run([sys.executable, "-B", str(ROOT / "tools/catalog/render.py"), "helm-values", "--include",
                              "gitlab-readonly"], capture_output=True, text=True, check=True).stdout
        tools = {t["name"]: t for t in json.loads(out)["catalogTools"]}
        self.assertEqual(tools["gitlab-readonly"]["backendAuthSecret"], "uk8s-gitlab-reader-mcp-backend-auth")
        self.assertNotIn("backendAuthSecret", tools["kubernetes-readonly"])
        tpl = (CHART / "templates/readiness-routes.tpl").read_text(encoding="utf-8")
        block = tpl[tpl.index("{{- if .backendAuthSecret }}"):]
        self.assertIn("name: {{ $name }}-backend-auth", block)
        self.assertIn("name: {{ .backendAuthSecret | quote }}", block)
        text = (ROOT / "scripts/stack/catalog-up.sh").read_text(encoding="utf-8")
        body = text[text.index("step_gitlab() {"):text.index("drop_undeployed() {")]
        made = body.index("-n ate-system create secret generic uk8s-gitlab-reader-mcp-backend-auth --from-file=Authorization=/dev/stdin")
        self.assertLess(body.index('bearer_name=uk8s-gitlab-reader-mcp-bearer'), made)

    def test_catalog_up_refuses_an_image_that_is_not_the_reviewed_digest(self):
        """Defect C7 (live 2026-11-29): a rebuilt image deployed, then helm test refused it after five minutes."""
        text = (ROOT / "scripts/stack/catalog-up.sh").read_text(encoding="utf-8")
        body = text[text.index("step_gitlab() {"):text.index("drop_undeployed() {")]
        check = body.index('[[ "$image" == "$reviewed" ]] || die')
        self.assertIn("jq -r '.\"gitlab-readonly\".image' \"$ROOT/catalog/tools.json\"", body)
        self.assertLess(check, body.index("apply --server-side"))  # before anything is deployed



class KagentFenceMatrixCells(unittest.TestCase):
    """STACK-15 cells (live 2026-11-29): the fence drop of the kagent UI was INCONCLUSIVE (no decision event); it is
    attributed to the fence only after a matched control (opened: served, re-closed: dropped), on the chart profile."""

    def setUp(self):
        self.run = load("connectivity_run_fence", ROOT / "tests/connectivity/run.py")
        real_sleep = self.run.time.sleep
        self.run.time.sleep = lambda s: None
        self.addCleanup(setattr, self.run.time, "sleep", real_sleep)

    class FakeL:
        def __init__(self, profile, fence=True, opened=200, reclosed="timeout"):
            self.profile = {"name": profile}
            self.fence, self.opened, self.reclosed = fence, opened, reclosed
            self.state, self.calls = "closed", []

        def kubectl(self, args, **kw):
            self.calls.append(("kubectl", tuple(args)))
            return (0 if self.fence else 1), ""

        def open_path(self, ns, pool=None):
            self.calls.append(("open", ns))
            self.state = "open"

        def close_paths(self):
            self.calls.append(("close",))
            self.state = "closed"

        def pod_probe(self, ns, pod, container, method, url, kind="none"):
            if self.state == "open":
                return {"outcome": "http", "status": self.opened}
            return {"outcome": self.reclosed, "status": 0}

    def results(self):
        job = lambda pod, cid: (pod, cid, ["P3"], "label", "kagent UI", ("GET", "http://kagent-ui.kagent.svc.cluster.local:8080/", "none"),
                                {"result": "refuse"}, "P3")
        return [(job("uk8s-conn-app-plain", "IC-app-plain-kagent-ui"), {"outcome": "timeout", "status": 0}),
                (job("uk8s-conn-app-plain", "IC-app-plain-controller-api"), {"outcome": "timeout", "status": 0})]

    def test_matched_control_makes_a_specific_decision(self):
        L = self.FakeL("chart")
        out = self.run.fence_attribution(L, self.results())
        (job, obs), (job2, obs2) = out
        self.assertEqual(obs["decision"], "kagent-fence-dropped")
        self.assertEqual(obs["evidence"], {"opened": 200, "reclosed": "timeout"})
        self.assertEqual(self.run.verdict(job[6], obs, True)[0], "PASS")
        self.assertEqual(self.run.verdict(job[6], obs, False)[0], "INCONCLUSIVE")  # the source control still counts
        self.assertEqual(obs2, {"outcome": "timeout", "status": 0})  # other cells untouched
        self.assertIn(("open", "kagent"), L.calls)
        self.assertEqual(L.state, "closed")

    def test_runner_guard_admits_only_the_fence_control_in_kagent(self):
        sys.path.insert(0, str(ROOT / "tests/connectivity"))
        import lab as conn_lab
        L = object.__new__(conn_lab.Lab)
        L.profile = {"name": "chart"}
        policy = json.dumps({"apiVersion": "v1", "kind": "List", "items": [
            {"kind": "NetworkPolicy", "metadata": {"name": conn_lab.OPEN_POLICY, "namespace": "kagent"}}]})
        other = json.dumps({"apiVersion": "v1", "kind": "List", "items": [
            {"kind": "NetworkPolicy", "metadata": {"name": "uk8s-kagent-fence-default-deny", "namespace": "kagent"}}]})
        ok = lambda verb, args, data=None: L._fence_control(verb, "kagent", args, data)
        self.assertTrue(ok("apply", ["apply", "-n", "kagent", "-f", "-"], policy))
        self.assertTrue(ok("delete", ["delete", "-n", "kagent", "networkpolicy", conn_lab.OPEN_POLICY, "--ignore-not-found"]))
        self.assertFalse(ok("apply", ["apply", "-n", "kagent", "-f", "-"], other))
        self.assertFalse(ok("delete", ["delete", "-n", "kagent", "networkpolicy", "uk8s-kagent-fence-default-deny"]))
        self.assertFalse(ok("patch", ["patch", "-n", "kagent", "networkpolicy", conn_lab.OPEN_POLICY]))
        self.assertFalse(L._fence_control("apply", "ate-system", ["apply", "-n", "ate-system"], policy))
        L.profile = {"name": "lab"}
        self.assertFalse(ok("apply", ["apply", "-n", "kagent", "-f", "-"], policy))  # never on the workbench

    def test_no_attribution_without_the_control_or_off_the_chart_profile(self):
        for L in (self.FakeL("chart", opened=0), self.FakeL("chart", reclosed="http"), self.FakeL("chart", fence=False)):
            (job, obs), _ = self.run.fence_attribution(L, self.results())
            self.assertNotEqual(obs.get("decision"), "kagent-fence-dropped")
            self.assertEqual(L.state, "closed")
        lab_L = self.FakeL("lab")
        self.run.fence_attribution(lab_L, self.results())
        self.assertNotIn(("open", "kagent"), lab_L.calls)  # the workbench's kagent namespace is never changed

if __name__ == "__main__":
    unittest.main()
