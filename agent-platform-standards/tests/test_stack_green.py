"""STACK-06 to STACK-09 (stack-green live proof on a lab VM, 2026-11-28): the chart prerequisites script, the private-CA
JWKS fetch for the stack gateway and the catalog graph, the tools host split, and the platform gateway tracing."""

import base64
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


catalog = module("stack_green_catalog", "tools/catalog/render.py")
values = module("stack_green_values", "scripts/stack/values.py")
coredns = module("stack_green_coredns", "scripts/stack/coredns.py")
try:
    import cryptography  # noqa: F401
    prereqs = module("stack_green_prereqs", "scripts/stack/prereqs.py")
except ImportError:  # some build hosts lack the cryptography module; the proof host has it
    prereqs = None

UP = (ROOT / "scripts/stack/up.sh").read_text(encoding="utf-8")
CATALOG_UP = (ROOT / "scripts/stack/catalog-up.sh").read_text(encoding="utf-8")
CHART = ROOT / "charts/uk8s-agent-stack"


@unittest.skipIf(prereqs is None, "python cryptography module not installed")
class Prerequisites(unittest.TestCase):
    def items(self, *argv):
        return {item["metadata"]["name"]: item for item in getattr(prereqs, argv[0].replace("-", "_"))(*argv[1:])}

    def test_pools_use_the_upstream_wire_format(self):
        from cryptography import x509
        from cryptography.hazmat.primitives.serialization import load_der_private_key
        items = self.items("pools")
        self.assertEqual(set(items), {"service-dns-ca-pool", "pod-identity-ca-pool", "postgres-ca-pool", "actor-id-ca-pool",
                                      "actor-id-ca-certs", "egress-mitm-ca-pool", "actor-id-jwt-pool"})
        for name in ("service-dns-ca-pool", "pod-identity-ca-pool", "postgres-ca-pool", "actor-id-ca-pool",
                     "egress-mitm-ca-pool"):
            data = {k: base64.b64decode(v) for k, v in items[name]["data"].items()}
            pool = json.loads(data["pool"])
            self.assertEqual(pool["ActiveForSigning"], "1")
            ca, = pool["CAs"]
            cert = x509.load_der_x509_certificate(base64.b64decode(ca["RootCertificateDER"]))
            self.assertTrue(cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
            load_der_private_key(base64.b64decode(ca["SigningKeyPKCS8"]), None)
            self.assertEqual(items[name]["type"], "kubernetes.io/tls")
        jwt = json.loads(base64.b64decode(items["actor-id-jwt-pool"]["data"]["pool"]))
        self.assertEqual(jwt["Authorities"][0]["Algorithm"], "ES256")
        jwks = json.loads(base64.b64decode(items["actor-id-jwt-pool"]["data"]["jwks"]))
        self.assertEqual(jwks["keys"][0]["kid"], "1")
        self.assertNotIn("d", jwks["keys"][0])

    def test_gateway_certificate_names_both_hosts(self):
        from cryptography import x509
        items = self.items("gateway-tls", "a.example.test,b.example.test")
        cert = x509.load_pem_x509_certificate(base64.b64decode(items["uk8s-stack-gateway-tls"]["data"]["tls.crt"]))
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
        self.assertEqual(names, ["a.example.test", "b.example.test"])

    def test_connections_are_certificate_logins_without_passwords(self):
        items = self.items("connections")
        for item in items.values():
            dsn = base64.b64decode(next(iter(item["data"].values()))).decode()
            self.assertIn("sslmode=verify-full", dsn)
            self.assertNotIn(":", dsn.split("@")[0].split("//")[1])


class StackScript(unittest.TestCase):
    def test_every_cluster_call_names_the_context(self):
        for script in (UP, CATALOG_UP):
            for line in script.splitlines():
                code = line.split("#")[0]
                self.assertNotRegex(code, r"(^|[;|&(]\s*)(kubectl|helm) (?!config|pull|--context|--kube-context)",
                                    line)

    def test_refuses_the_workbench_and_foreign_clusters(self):
        self.assertIn('[[ "$cluster" != kagent-lab ]]', UP)
        self.assertIn("was not created by this script", UP)
        self.assertIn("MIN_STEP_GIB=5", UP)
        result = subprocess.run(["bash", str(ROOT / "scripts/stack/up.sh"), "--cluster", "kagent-lab"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)

    def test_key_and_token_only_through_pipes(self):
        self.assertIn("unset MODEL_API_KEY", UP)
        self.assertRegex(UP, r'printf \x27%s\x27 "\$model_key"\s*\\\n\s*\| jq -Rs')
        self.assertRegex(UP, r"create token uk8s-stack-readiness[^\n]*\\\n\s*\| jq -Rs")
        for script in (UP, CATALOG_UP):
            self.assertNotRegex(script, r"bash -c [^\n]*\b(rm|delete)\b")

    def test_prerequisites_are_created_once(self):
        for secret in ("service-dns-ca-pool", "rustfs-credentials", "substrate-postgres-owner"):
            self.assertIn("create_missing ate-system " + secret, UP)
        self.assertIn("ate-api-authentication", UP)
        self.assertIn("uk8s.io/mesh=enabled", UP)

    def test_values_are_references_and_digest_pinned(self):
        given = {key: "x" for key in values.ALLOWED}
        given.update({"model.upstreamPort": "443", "readiness.image": "r/p@sha256:" + "a" * 64,
                      "actor.modelNamespaces": "uk8s-overseer-health"})
        built = values.build(given)
        self.assertEqual(built["gateway"]["probeJwksBackend"]["caConfigMap"], "kube-root-ca.crt")
        self.assertEqual(built["gateway"]["actorJwksBackend"]["caConfigMap"], "uk8s-stack-servicedns-ca")
        self.assertEqual(built["gateway"]["modelActorNamespaces"], ["uk8s-overseer-health"])
        self.assertNotIn("Url", json.dumps(built["gateway"]).replace("istioCaAddress", ""))
        given["readiness.image"] = "r/p:latest"
        with self.assertRaises(SystemExit):
            values.build(given)

    def test_admission_waits_for_the_gate(self):
        body = CATALOG_UP[CATALOG_UP.index("step_admission() {"):CATALOG_UP.index("step_catalog() {")]
        self.assertIn("scripts/admission/gate.py", body)
        self.assertIn("for i in $(seq 1 24)", body)

    def test_coredns_entry_is_replaced_not_duplicated(self):
        corefile = ".:53 {\n    errors\n    forward . /etc/resolv.conf\n}\n"
        once = coredns.patch(corefile, "uk8s-lab.stack.example.test", "192.0.2.9")
        twice = coredns.patch(once, "uk8s-lab.stack.example.test", "192.0.2.10")
        self.assertEqual(twice.count("hosts {"), 1)
        self.assertIn("192.0.2.10 uk8s-lab.stack.example.test", twice)
        self.assertNotIn("192.0.2.9", twice)


class ChartTemplates(unittest.TestCase):
    def test_tools_host_is_a_second_listener_and_service(self):
        model = (CHART / "templates/model.tpl").read_text(encoding="utf-8")
        self.assertIn("name: https-tools", model)
        self.assertIn('splitList "." | first', model)
        routes = (CHART / "templates/readiness-routes.tpl").read_text(encoding="utf-8")
        self.assertIn('"host" $root.Values.gateway.toolsHost "section" "https-tools"', routes)
        self.assertIn('include "stack.toolsUrl" .', routes)

    def test_jwks_backends_trust_a_named_ca(self):
        helpers = (CHART / "templates/_helpers.tpl").read_text(encoding="utf-8")
        self.assertIn("backendRef:", helpers)
        backends = (CHART / "templates/jwks-backends.tpl").read_text(encoding="utf-8")
        self.assertIn("caCertificateRefs:", backends)
        self.assertIn("kind: ConfigMap", backends)

    def test_actor_rules_match_substrate_session_subjects(self):
        model = (CHART / "templates/model.tpl").read_text(encoding="utf-8")
        routes = (CHART / "templates/readiness-routes.tpl").read_text(encoding="utf-8")
        self.assertIn('jwt.sub.startsWith(%s)', model)
        self.assertIn('printf "actor/%s/" .Values.gateway.readinessActorNamespace', routes)
        self.assertNotIn("readinessActorSubject", model + routes)

    def test_values_match_the_cli_install(self):
        text = (CHART / "values.yaml").read_text(encoding="utf-8")
        for needle in ("bootstrapOwners:", "spiffe://cluster.local/ns/kagent/sa/kagent-controller",
                       "preview: [PerTemplateSnapshotLocation, GoldenEgressPolicy]", "toolsHost:"):
            self.assertIn(needle, text)


class CatalogPrivateCaJwks(unittest.TestCase):
    def settings(self, **extra):
        base = ROOT / "rgd/uk8s-secure-agent.yaml"
        settings = {key: "fixture-placeholder" for key in re.findall(catalog.PLACEHOLDER, base.read_text(encoding="utf-8"))}
        settings.update({
            "EMAIL_DOMAIN": "example.test", "ENV": "proof", "GATEWAY_DNS_SUFFIX": "example.test",
            "JWT_ISSUER": "https://kubernetes.default.svc.cluster.local", "MODEL_NAME": "m",
            "JWKS_URL": "https://kubernetes.default.svc.cluster.local/openid/v1/jwks",
            "AGENT_JWKS_URL": "https://idp.ate-system.svc/openid/v1/jwks",
            "MODEL_GATEWAY_URL": "https://model.example.test/v1", "MODEL_ROUTE_AUDIENCE": "model",
            "SKILLS_OCI_REPOSITORY": "registry.example.test/skills", "SELF_TEST_API_CIDRS": "192.0.2.1/32",
            "SELF_TEST_AGENT_ORIGIN": "https://uk8s-proof.example.test",
            "SELF_TEST_IMAGE": "registry.example.test/python@sha256:" + "a" * 64,
            "SELF_TEST_JWT_ISSUER": "https://kubernetes.default.svc.cluster.local",
            "SELF_TEST_JWKS_URL": "https://kubernetes.default.svc.cluster.local/openid/v1/jwks",
        })
        settings.update(extra)
        return settings

    def graph(self, settings):
        return catalog.agent_graph(catalog.catalogue(ROOT / "catalog", settings), settings)

    def test_default_keeps_remote_urls(self):
        text = json.dumps(self.graph(self.settings()))
        self.assertIn('"url": "https://kubernetes.default.svc.cluster.local/openid/v1/jwks"', text)
        self.assertNotIn("uk8s-app-jwks", text)

    def test_private_ca_settings_fetch_through_backends(self):
        graph = self.graph(self.settings(JWKS_CA_CONFIGMAP="kube-root-ca.crt",
                                         AGENT_JWKS_BACKEND="ate-system/uk8s-stack-actor-jwks"))
        text = json.dumps(graph)
        self.assertNotIn('"url": "https://kubernetes.default.svc', text)
        self.assertNotIn('"url": "https://idp.ate-system.svc', text)
        ids = {node["id"]: node for node in graph["spec"]["resources"]}
        self.assertEqual(ids["appJwks"]["template"]["spec"]["policies"]["tls"]["caCertificateRefs"][0]["name"],
                         "kube-root-ca.crt")
        grant = ids["actorJwksGrant"]["template"]
        self.assertEqual((grant["kind"], grant["metadata"]["namespace"]), ("ReferenceGrant", "ate-system"))
        self.assertEqual(grant["spec"]["to"], [{"group": "agentgateway.dev", "kind": "AgentgatewayBackend",
                                               "name": "uk8s-stack-actor-jwks"}])
        self.assertIn('"jwksPath": "/openid/v1/jwks"', text)
        catalog.check_graph(graph)  # every JWKS node is defined before the policies that reference it
        self.assertNotIn('"jwks": {"inline"', text)

    def test_atespace_subject_form(self):
        legacy = json.dumps(self.graph(self.settings(AGENT_SUBJECT_PREFIX="actor/")))
        self.assertNotIn("jwt.sub.startsWith", legacy)
        graph = self.graph(self.settings(AGENT_SUBJECT_PREFIX="actor/", AGENT_SUBJECT_FORM="atespace"))
        access = json.dumps([n for n in graph["spec"]["resources"] if n["id"] == "toolAccess"])
        self.assertIn('jwt.sub.startsWith(\\"actor/uk8s-${schema.spec.team}-${schema.spec.purpose}/\\")', access)
        self.assertNotIn('-agent\\" && mcp.tool.name', access)
        catalog.check_graph(graph)

    def test_bad_ca_source_is_refused(self):
        with self.assertRaises(ValueError):
            self.graph(self.settings(AGENT_JWKS_BACKEND="not a source"))


class Migration(unittest.TestCase):
    def test_legacy_instance_may_take_catalog_form_once(self):
        text = (ROOT / "tools/catalog/render.py").read_text(encoding="utf-8")
        self.assertIn("oldObject == null || !has(oldObject.spec.modelConfig) || (oldObject.spec.purposeText", text)

    def test_migration_never_deletes_and_suspends_first(self):
        script = (ROOT / "scripts/catalog/migrate.sh").read_text(encoding="utf-8")
        self.assertNotRegex(script, r"\bk(ubectl)? delete\b|\brm -rf? (?!-- \"\$work\")")
        self.assertLess(script.index("kro.run/reconcile=suspended"), script.index("allow-breaking-changes"))
        self.assertIn("kro.run/allow-breaking-changes-", script)
        self.assertIn("k replace -f -", script)
        self.assertIn("kind-kagent-lab", script)


class PlatformTracing(unittest.TestCase):
    def test_rebuild_traces_the_platform_gateway(self):
        rebuild = (ROOT / "cluster/rebuild.sh").read_text(encoding="utf-8")
        body = rebuild[rebuild.index("step_platform() {"):rebuild.index("\n}\n", rebuild.index("step_platform() {"))]
        self.assertEqual(body.count("platform_tracing"), 2)
        self.assertIn("scripts/observability/gateway-tracing.sh", rebuild)

    def test_per_agent_attributes_and_egress(self):
        manifest = (ROOT / "scripts/observability/manifests/gateway-tracing.yaml").read_text(encoding="utf-8")
        self.assertIn("expression: request.path", manifest)
        script = (ROOT / "scripts/observability/gateway-tracing.sh").read_text(encoding="utf-8")
        self.assertIn("namespace-otlp.yaml", script)


if __name__ == "__main__":
    unittest.main()