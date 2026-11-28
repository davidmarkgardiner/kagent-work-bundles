"""Offline checks for the optional lab step http-hops (scripts/http-hops, evidence/http-hops.md, BACKLOG P1-01, P1-02):
the RGD transforms, apply and rollback scripts, the A2A AuthorizationPolicy and the connectivity runner's P5 evidence."""

import importlib.util
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "scripts/http-hops"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


render = _load("http_hops_render", DIR / "render.py")
sys.path.insert(0, str(ROOT / "tests/connectivity"))
matrix = _load("connectivity_run_http_hops", ROOT / "tests/connectivity/run.py")

SETTINGS = {}
for line in (ROOT / "cluster/settings.example.env").read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.startswith("#"):
        key, value = line.split("=", 1)
        SETTINGS[key.strip()] = value.strip()


def filled(path):
    text = (ROOT / path).read_text(encoding="utf-8")
    text = "".join(line if line.lstrip().startswith("#") else
                   re.sub(r"<([A-Z][A-Z0-9_]*)>", lambda m: SETTINGS.get(m.group(1), "x"), line)
                   for line in text.splitlines(keepends=True))
    return yaml.safe_load(text)


def ids(rgd):
    return [n["id"] for n in rgd["spec"]["resources"]]


def run_render(args, rgd):
    proc = subprocess.run([sys.executable, "-I", str(DIR / "render.py")] + args, input=json.dumps(rgd),
                          capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


class SecureAgentTransform(unittest.TestCase):
    def setUp(self):
        self.rgd = filled("rgd/uk8s-secure-agent.yaml")

    def test_jwks_every_remote_url_becomes_the_tls_backend(self):
        out = render.secure_agent(self.rgd, jwks=True, a2a=False)
        text = json.dumps(out)
        self.assertNotIn('"url"', text.split('"jwks"')[1] if '"jwks"' in text else "")
        refs = re.findall(r'"remote": \{"backendRef": \{[^}]*\}', text)
        self.assertGreaterEqual(len(refs), 2)
        for ref in refs:
            self.assertIn('"name": "uk8s-platform-jwks"', ref)
            self.assertIn('"namespace": "uk8s-platform-gateway"', ref)
        self.assertIn("jwksGrant", ids(out))
        grant = next(n for n in out["spec"]["resources"] if n["id"] == "jwksGrant")["template"]
        self.assertEqual(grant["kind"], "ReferenceGrant")
        self.assertEqual(grant["metadata"]["namespace"], "uk8s-platform-gateway")
        self.assertEqual(grant["spec"]["from"][0]["kind"], "AgentgatewayPolicy")
        self.assertEqual(grant["spec"]["to"], [{"group": "agentgateway.dev", "kind": "AgentgatewayBackend",
                                               "name": "uk8s-platform-jwks"}])

    def test_a2a_route_targets_the_controller_service_with_a_scoped_grant(self):
        out = render.secure_agent(self.rgd, jwks=False, a2a=True)
        route = next(n for n in out["spec"]["resources"] if n["id"] == "agentRoute")["template"]
        for rule in route["spec"]["rules"]:
            self.assertEqual(rule["backendRefs"], [{"group": "", "kind": "Service", "name": "kagent-controller",
                                                    "namespace": "kagent", "port": 8083, "weight": 1}])
            self.assertTrue(rule.get("filters"), "the URL rewrite stays")
        grant = next(n for n in out["spec"]["resources"] if n["id"] == "a2aGrant")["template"]
        self.assertEqual(grant["metadata"]["namespace"], "kagent")
        self.assertEqual(grant["spec"]["from"][0]["kind"], "HTTPRoute")
        self.assertEqual(grant["spec"]["to"], [{"group": "", "kind": "Service", "name": "kagent-controller"}])

    def test_idempotent_and_both_together(self):
        once = render.secure_agent(self.rgd, jwks=True, a2a=True)
        twice = render.secure_agent(json.loads(json.dumps(once)), jwks=True, a2a=True)
        self.assertEqual(once, twice)

    def test_refuses_other_rgds_and_no_flags(self):
        self.assertEqual(run_render(["secure-agent", "--jwks"], filled("scripts/kro/lab/uk8s-lab-platform.yaml"))[0], 2)
        self.assertEqual(run_render(["secure-agent"], self.rgd)[0], 2)
        code, out, _ = run_render(["secure-agent", "--jwks", "--a2a"], self.rgd)
        self.assertEqual(code, 0)
        self.assertEqual(set(json.loads(out)["metadata"]), {"name"} | (set(self.rgd["metadata"]) & {"labels", "annotations"}))


class LabPlatformTransform(unittest.TestCase):
    def setUp(self):
        self.out = render.lab_platform(filled("scripts/kro/lab/uk8s-lab-platform.yaml"))

    def node(self, node_id):
        return next(n for n in self.out["spec"]["resources"] if n["id"] == node_id)["template"]

    def test_jwks_served_over_tls_only(self):
        pod = self.node("jwksDeployment")["spec"]["template"]
        (c,) = pod["spec"]["containers"]
        self.assertEqual(c["ports"], [{"containerPort": 8443, "name": "https"}])
        self.assertIn("load_cert_chain", c["command"][-1])
        self.assertIn("TLSv1_2", c["command"][-1])
        self.assertEqual(pod["metadata"]["annotations"]["traffic.sidecar.istio.io/excludeInboundPorts"], "8443")
        self.assertIn({"name": "tls", "mountPath": "/tls", "readOnly": True}, c["volumeMounts"])
        self.assertEqual(self.node("jwksService")["spec"]["ports"][0]["port"], 8443)
        for rule in self.node("jwksNetworkAllow")["spec"]["ingress"]:
            self.assertEqual(rule["ports"], [{"port": 8443, "protocol": "TCP"}])

    def test_permissive_exception_and_source_free_rule_are_gone(self):
        self.assertNotIn("jwksPeerException", ids(self.out))
        self.assertNotIn("jwksAllowKeys", ids(self.out))
        self.assertNotIn("PERMISSIVE", json.dumps(self.out))

    def test_backend_verifies_the_lab_ca_and_name(self):
        be = self.node("jwksBackend")
        tls = be["spec"]["policies"]["tls"]
        self.assertEqual(tls["caCertificateRefs"], [{"kind": "ConfigMap", "name": "uk8s-lab-ca", "key": "ca.crt"}])
        self.assertEqual(tls["sni"], be["spec"]["static"]["host"])
        self.assertNotIn("insecureSkipVerify", tls)


class Scripts(unittest.TestCase):
    def test_syntax_explicit_context_and_no_rm_in_generated_text(self):
        for name in ("apply.sh", "rollback.sh", "lib.sh"):
            path = DIR / name
            subprocess.run(["bash", "-n", str(path)], check=True)
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("bash -c", text)
            self.assertNotRegex(text, r"\brm -")
        lib = (DIR / "lib.sh").read_text(encoding="utf-8")
        self.assertIn('K=(kubectl --context "$CONTEXT")', lib)
        self.assertIn("kind-*", lib)
        self.assertIn(">= 5", lib)

    def test_usage_without_a_kind_context(self):
        for name in ("apply.sh", "rollback.sh"):
            proc = subprocess.run(["bash", str(DIR / name), "some-prod-context", "jwks"], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)

    def test_authorization_policy_denies_plaintext_on_agent_paths_only(self):
        ap = yaml.safe_load((DIR / "a2a-authorization.yaml").read_text(encoding="utf-8"))
        self.assertEqual(ap["spec"]["action"], "DENY")
        (rule,) = ap["spec"]["rules"]
        self.assertEqual(rule["from"][0]["source"]["notPrincipals"],
                         ["cluster.local/ns/uk8s-platform-gateway/sa/uk8s-platform-gateway"])
        self.assertEqual(rule["to"][0]["operation"]["paths"], ["/agents/uk8s-*"])
        self.assertEqual(ap["metadata"]["namespace"], "<KAGENT_NAMESPACE>")
        self.assertIn("s/<KAGENT_NAMESPACE>/kagent/", (DIR / "apply.sh").read_text(encoding="utf-8"))

    def test_before_state_has_no_secret_material(self):
        for path in (ROOT / "evidence/http-hops").glob("*.json"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("PRIVATE KEY", text)
            self.assertNotRegex(text, r"eyJ[A-Za-z0-9_-]{10,}\.")


class KeepOnReinstall(unittest.TestCase):
    def test_keep_reapplies_only_what_is_live(self):
        lab = filled("scripts/kro/lab/uk8s-lab-platform.yaml")
        sa = filled("rgd/uk8s-secure-agent.yaml")
        self.assertIs(render.keep(lab, {}), lab)
        self.assertIs(render.keep(sa, {"spec": {"resources": [{"id": "agentRoute"}]}}), sa)
        live_lab = render.lab_platform(json.loads(json.dumps(lab)))
        self.assertIn("jwksBackend", ids(render.keep(json.loads(json.dumps(lab)), live_lab)))
        out = render.keep(json.loads(json.dumps(sa)), {"spec": {"resources": [{"id": "a2aGrant"}]}})
        self.assertIn("a2aGrant", ids(out))
        self.assertNotIn("jwksGrant", ids(out))

    def test_reinstall_scripts_and_rebuild_step_use_it(self):
        install = (ROOT / "scripts/kro/install.sh").read_text(encoding="utf-8")
        lab = (ROOT / "scripts/kro/lab.sh").read_text(encoding="utf-8")
        self.assertIn("scripts/http-hops/render.py keep", install)
        self.assertIn("scripts/http-hops/render.py keep", lab)
        rebuild = (ROOT / "cluster/rebuild.sh").read_text(encoding="utf-8")
        self.assertIn(" http-hops lab-hardening2 attack)", rebuild)
        self.assertIn('[[ "$s" == http-hops && -z "${HTTP_HOPS:-}"', rebuild)
        self.assertIn("step_http_hops()", rebuild)

    def test_prove_checks_the_https_fetch_when_the_step_is_live(self):
        prove = (ROOT / "scripts/kro/prove.sh").read_text(encoding="utf-8")
        self.assertIn('if [ "$jwks_port" = 8443 ]; then', prove)
        self.assertIn("JWKS fetched by the agentgateway controller over verified HTTPS", prove)
        self.assertIn('"$(direct "$p" "$jwks_url")"', prove)


class ConnectivityEvidence(unittest.TestCase):
    P = "spiffe://cluster.local/ns/uk8s-platform-gateway/sa/uk8s-platform-gateway"

    def test_count_mtls_only_destination_mutual_tls_from_the_principal(self):
        text = "\n".join([
            'istio_requests_total{reporter="destination",source_principal="%s",connection_security_policy="mutual_tls"} 4' % self.P,
            'istio_requests_total{reporter="destination",source_principal="unknown",connection_security_policy="none"} 9',
            'istio_requests_total{reporter="source",source_principal="%s",connection_security_policy="mutual_tls"} 7' % self.P])
        self.assertEqual(matrix.count_mtls(text, self.P), 4)

    def test_controller_pod_needs_a_sidecar(self):
        self.assertIsNone(matrix.controller_pod({"kagent_pods": {"kagent-controller-1": ["controller"]}}))
        self.assertEqual(matrix.controller_pod({"kagent_pods": {"kagent-controller-1": ["controller", "istio-proxy"]}}),
                         "kagent-controller-1")

    def test_jwks_tls_state(self):
        be = {"metadata": {"namespace": "g", "name": "j"},
              "spec": {"policies": {"tls": {"caCertificateRefs": [{"name": "ca"}]}}}}
        bad = {"metadata": {"namespace": "g", "name": "k"}, "spec": {"policies": {"tls": {"insecureSkipVerify": "All"}}}}

        def pol(remote):
            return {"metadata": {"namespace": "a", "name": "p"},
                    "spec": {"traffic": {"jwtAuthentication": {"providers": [{"jwks": {"remote": remote}}]}}}}
        ok = pol({"backendRef": {"name": "j", "namespace": "g"}, "jwksPath": "/jwks.json"})
        self.assertTrue(matrix.jwks_tls_state([ok], [be, bad])[0])
        self.assertFalse(matrix.jwks_tls_state([ok, pol({"url": "http://x/jwks.json"})], [be])[0])
        self.assertFalse(matrix.jwks_tls_state([pol({"backendRef": {"name": "k", "namespace": "g"}})], [be, bad])[0])
        self.assertFalse(matrix.jwks_tls_state([], [be])[0], "no reference at all is not a pass")

    def test_jwks_fetch_state_last_fetch_wins(self):
        lines = [json.dumps({"msg": "fetching jwks", "url": "http://a/jwks.json"}),
                 json.dumps({"msg": "fetching jwks", "url": "https://a/jwks.json"}),
                 json.dumps({"msg": "error fetching jwks", "error": "x509: certificate signed by unknown authority"})]
        self.assertFalse(matrix.jwks_fetch_state("\n".join(lines))[0])
        lines.append(json.dumps({"msg": "fetching jwks", "url": "https://a/jwks.json"}))
        self.assertTrue(matrix.jwks_fetch_state("\n".join(lines))[0])
        self.assertFalse(matrix.jwks_fetch_state(json.dumps({"msg": "fetching jwks", "url": "http://a/jwks.json"}))[0])


if __name__ == "__main__":
    unittest.main()
