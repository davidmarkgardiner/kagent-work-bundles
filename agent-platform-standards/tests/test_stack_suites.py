"""Offline checks for the chart-path suites (STACK-12), catalog tool permissions (STACK-13), the GitLab catalog entry
and per-server tool hosts (STACK-14), and the *_SECRET_NAME settings rename."""

import base64
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import suite_profile  # noqa: E402


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


execute = module("attack_execute_suites", "tests/attack/execute.py")
catalog = module("stack_catalog_suites", "tools/catalog/render.py")
helpers = module("cluster_helpers_suites", "cluster/lib/helpers.py")
real = module("real_tools_render_suites", "scripts/real-tools/render.py")
coredns = module("stack_coredns_suites", "scripts/stack/coredns.py")


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def fake_jwt(claims, kid="kid-1"):
    header = b64(json.dumps({"alg": "RS256", "kid": kid}).encode())
    return header + "." + b64(json.dumps(claims).encode()) + "." + b64(b"s" * 64)


class ProfileTest(unittest.TestCase):
    def test_select_follows_the_settings_and_the_override(self):
        self.assertEqual(suite_profile.select({"GATEWAY_NAME": "uk8s-stack-app"}, "")["name"], "chart")
        self.assertEqual(suite_profile.select({"GATEWAY_NAME": "uk8s-platform-gateway"}, "")["name"], "lab")
        self.assertEqual(suite_profile.select({"GATEWAY_NAME": "uk8s-stack-app"}, "lab")["name"], "lab")
        with self.assertRaises(ValueError):
            suite_profile.select({}, "prod")

    def test_profiles_differ_where_the_paths_differ(self):
        lab, chart = suite_profile.LAB, suite_profile.CHART
        self.assertTrue(lab["issuer_key"] and lab["actor_tokens"])
        self.assertFalse(chart["issuer_key"] or chart["actor_tokens"])
        self.assertIsNone(chart["http_port"])
        self.assertEqual(chart["k8s_server"], "uk8s-k8s-reader-mcp")

    def test_token_request_only_for_uk8s_service_accounts(self):
        argv = suite_profile.token_request_argv("system:serviceaccount:uk8s-a-ci:uk8s-job", "api://x", minutes=1)
        self.assertEqual(argv, ["create", "token", "uk8s-job", "-n", "uk8s-a-ci", "--audience", "api://x",
                                "--duration", "10m"])
        for bad in ("system:serviceaccount:kube-system:default", "user:alice", "system:serviceaccount:uk8s-a:"):
            with self.assertRaises(ValueError):
                suite_profile.token_request_argv(bad, "api://x")
        with self.assertRaises(ValueError):
            suite_profile.token_request_argv("system:serviceaccount:uk8s-a:b", "two words")

    def test_jwk_to_pem_matches_openssl(self):
        with tempfile.TemporaryDirectory() as work:
            key = Path(work) / "k.pem"
            subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", str(key)],
                           check=True, capture_output=True)
            public = subprocess.run(["openssl", "rsa", "-in", str(key), "-pubout"], check=True, capture_output=True).stdout
            modulus = subprocess.run(["openssl", "rsa", "-in", str(key), "-noout", "-modulus"], check=True,
                                     capture_output=True, text=True).stdout.split("=", 1)[1].strip()
        n = int(modulus, 16)
        jwk = {"kty": "RSA", "n": b64(n.to_bytes((n.bit_length() + 7) // 8, "big")), "e": "AQAB"}
        self.assertEqual(suite_profile.jwk_to_pem(jwk), public)


class FakeExecutor:
    """Just enough of execute.Executor for ChartMinter: kubectl answers the JWKS and TokenRequests."""

    def __init__(self, ok=True):
        self.ok, self.calls, self.said = ok, [], []

    def kubectl(self, args, data=None, check=False, timeout=120):
        self.calls.append(args)
        if args[:2] == ["get", "--raw"]:
            return 0, json.dumps({"keys": [{"kty": "RSA", "kid": "kid-1", "n": b64(b"\x01" * 256), "e": "AQAB"}]})
        if args[:2] == ["create", "token"]:
            if not self.ok:
                return 1, "Error from server (NotFound)"
            aud = args[args.index("--audience") + 1]
            return 0, fake_jwt({"iss": "https://issuer.test", "aud": [aud], "sub": "system:serviceaccount:%s:%s" % (
                args[args.index("-n") + 1], args[2]), "exp": int(time.time()) + 600}) + "\n"
        return 1, ""

    def say(self, line):
        self.said.append(line)


class ChartMinterTest(unittest.TestCase):
    def setUp(self):
        self.ex = FakeExecutor()
        self.minter = execute.ChartMinter(self.ex, "https://issuer.test")
        self.claims = self.minter.claims("https://issuer.test", "api://uk8s-a-b-agent", "system:serviceaccount:uk8s-c:uk8s-d")

    def test_valid_tokens_come_from_the_token_request_api(self):
        minted = self.minter.rs256(self.claims)
        self.assertEqual(self.ex.calls[-1][:3], ["create", "token", "uk8s-d"])
        self.assertIn(minted, self.minter.minted)
        self.assertEqual(suite_profile.claims_of(minted)["aud"], ["api://uk8s-a-b-agent"])

    def test_signatures_it_cannot_make_are_skips_not_fakes(self):
        with self.assertRaises(execute.NotInstalled):
            self.minter.rs256(dict(self.claims, iss="https://attacker.invalid"))
        with self.assertRaises(execute.NotInstalled):
            self.minter.rs256(self.minter.claims("https://issuer.test", "a", "system:serviceaccount:uk8s-c:uk8s-d",
                                                 ttl=10, age=7200))
        with self.assertRaises(execute.NotInstalled):
            self.minter.expired(self.claims)  # nothing held

    def test_forgeries_keep_the_real_kid_and_never_verify(self):
        tampered = self.minter.tampered(self.claims)
        real_sig = self.minter.minted[-2].split(".")[2]
        self.assertEqual(tampered.split(".")[2], real_sig)
        self.assertTrue(suite_profile.claims_of(tampered)["sub"].endswith("-tampered"))
        none = self.minter.alg_none(self.claims)
        self.assertEqual(suite_profile.header_of(none), {"alg": "none", "typ": "JWT", "kid": "kid-1"})
        self.assertTrue(none.endswith("."))
        hs = self.minter.hs256_confusion(self.claims)
        self.assertEqual(suite_profile.header_of(hs)["alg"], "HS256")

    def test_expired_waits_for_the_held_token(self):
        self.minter.premint_expired("system:serviceaccount:uk8s-c:uk8s-d", "api://uk8s-a-b-agent")
        held, _ = self.minter.held
        self.minter.held = (held, int(time.time()) - execute.EXPIRY_LEEWAY - 1)
        self.assertEqual(self.minter.expired(self.claims), held)

    def test_a_missing_caller_is_a_skip(self):
        minter = execute.ChartMinter(FakeExecutor(ok=False), "https://issuer.test")
        with self.assertRaises(execute.NotInstalled):
            minter.rs256(self.claims)


class ExecutorGuardTest(unittest.TestCase):
    def test_token_requests_only_on_the_chart_profile_and_only_in_uk8s_namespaces(self):
        ex = execute.Executor("kind-proof", [])
        try:
            with self.assertRaises(execute.Refused):  # lab profile: create stays dry-run only
                ex.kubectl(["create", "token", "uk8s-d", "-n", "uk8s-c", "--audience", "a"])
            ex.profile = suite_profile.CHART
            with self.assertRaises(execute.Refused):
                ex.kubectl(["create", "token", "default", "-n", "kagent", "--audience", "a"])
            with self.assertRaises(execute.Refused):
                ex.kubectl(["create", "secret", "generic", "x", "-n", "uk8s-c"])
        finally:
            ex.cleanup()

    def test_chart_runs_put_at02_last_and_skip_what_needs_a_key(self):
        text = (ROOT / "tests/attack/execute.py").read_text(encoding="utf-8")
        self.assertIn('cases = [c for c in cases if c["id"] != "AT-02"] + [c for c in cases if c["id"] == "AT-02"]', text)
        runner = execute.Cases(type("E", (), {"profile": suite_profile.CHART})())
        self.assertIsNone(runner.AT_04({"id": "AT-04"})[0])
        self.assertIsNone(runner.AZ_02({"id": "AZ-02"})[0])
        with self.assertRaises(execute.NotInstalled):
            runner._mcp_session({"id": "MC-01"})


class ConnectivityChartTest(unittest.TestCase):
    def test_lab_mint_refuses_agent_tokens_on_the_chart_profile(self):
        sys.path.insert(0, str(ROOT / "tests/connectivity"))
        lab = module("connectivity_lab_suites", "tests/connectivity/lab.py")
        L = lab.Lab.__new__(lab.Lab)
        L.profile, L.s, L.tokens = suite_profile.CHART, {"JWT_ISSUER": "https://app", "AGENT_JWT_ISSUER": "https://idp"}, []
        with self.assertRaises(lab.Refused):
            L.mint("https://idp", "uk8s-a/uk8s-k8s-reader-mcp", "actor/uk8s-a/x")

    def test_run_has_chart_variants_for_lab_only_objects(self):
        text = (ROOT / "tests/connectivity/run.py").read_text(encoding="utf-8")
        for needle in ("def tool_grants_chart", '"no-plain-listener"', 'L.profile["jwks_service"]', "if replica:",
                       'L.profile["k8s_server"]', "trusts only Substrate's actor issuer"):
            self.assertIn(needle, text)


class SecretNameRenameTest(unittest.TestCase):
    OLD = re.compile(r"(?<![A-Z0-9_])(APP_GATEWAY_TLS|PUBLIC_AGENT_TLS|AGENT_LISTENER_CA|GITLAB_TOKEN)_SECRET(?![A-Z0-9_])")
    COMPAT = {"cluster/lib/helpers.py", "scripts/real-tools/render.py", "scripts/real-tools/install.sh",
              "scripts/stack/catalog-up.sh", "tests/test_stack_suites.py"}

    def test_no_secret_name_key_is_spelled_secret_outside_the_compatibility_code(self):
        tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
        found = []
        for name in tracked:
            path = ROOT / name
            if name in self.COMPAT or name.startswith(("evidence/", "docs/direct-runs/")) or not path.is_file():
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            found += ["%s: %s" % (name, m.group(0)) for m in self.OLD.finditer(text)]
        self.assertEqual(found, [])
        self.assertEqual(set(helpers.DEPRECATED_KEYS.values()), {k + "_NAME" for k in helpers.DEPRECATED_KEYS})

    def test_old_keys_still_render_for_one_release_with_a_note(self):
        template = ROOT / "templates/stack/app-listener.yaml.tmpl"
        with tempfile.TemporaryDirectory() as work:
            for key in ("APP_GATEWAY_TLS_SECRET", "APP_GATEWAY_TLS_SECRET_NAME"):
                env = Path(work) / ("%s.env" % key)
                env.write_text("APP_GATEWAY_NAMESPACE=uk8s-stack-app\nISTIOD_SERVICE=istiod-1-31\n"
                               "PUBLIC_AGENT_HOST=a.example.test\nAGENT_LISTENER_PORT=8443\n%s=listener-tls\n" % key)
                out = subprocess.run([sys.executable, "-I", str(ROOT / "cluster/lib/helpers.py"), "render", str(template),
                                      str(env)], capture_output=True, text=True)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertIn("name: listener-tls", out.stdout)
                self.assertEqual("deprecated key APP_GATEWAY_TLS_SECRET" in out.stderr, key == "APP_GATEWAY_TLS_SECRET")
            both = Path(work) / "both.env"
            both.write_text("GITLAB_TOKEN_SECRET=old\nGITLAB_TOKEN_SECRET_NAME=new\n")
            self.assertEqual(helpers.load(str(both))["GITLAB_TOKEN_SECRET_NAME"], "new")
            self.assertEqual(real.settings(str(both))["GITLAB_TOKEN_SECRET_NAME"], "new")
            old = Path(work) / "old.env"
            old.write_text("GITLAB_TOKEN_SECRET=uk8s-gitlab-reader-token\n")
            self.assertEqual(real.settings(str(old))["GITLAB_TOKEN_SECRET_NAME"], "uk8s-gitlab-reader-token")

    def test_catalog_up_writes_the_new_keys(self):
        text = (ROOT / "scripts/stack/catalog-up.sh").read_text(encoding="utf-8")
        for key in ("APP_GATEWAY_TLS_SECRET_NAME=uk8s-stack-app-tls", "PUBLIC_AGENT_TLS_SECRET_NAME=uk8s-stack-public-tls",
                    "AGENT_LISTENER_CA_SECRET_NAME=uk8s-stack-app-ca"):
            self.assertIn(key, text)


class BindingsTest(unittest.TestCase):
    """STACK-13: per-namespace RoleBindings for the catalog Kubernetes tool, scripted on the chart path."""

    def test_render_binds_only_agent_namespaces_to_the_read_template(self):
        items = real.k8s_bindings(["uk8s-overseer-health", "uk8s-warden-completion", ""])
        self.assertEqual([i["metadata"]["namespace"] for i in items], ["uk8s-overseer-health", "uk8s-warden-completion"])
        for item in items:
            self.assertEqual(item["kind"], "RoleBinding")
            self.assertEqual(item["roleRef"], {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole",
                                               "name": "uk8s-k8s-reader"})
            self.assertEqual(item["subjects"], [{"kind": "ServiceAccount", "name": "uk8s-k8s-reader",
                                                 "namespace": "uk8s-tools-k8s"}])
        for bad in ("kube-system", "uk8s-tools-k8s", "uk8s-pki"):
            with self.assertRaises(SystemExit):
                real.k8s_bindings([bad])
        resources = {r for rule in real.READ_RULES for r in rule["resources"]}
        verbs = {v for rule in real.READ_RULES for v in rule["verbs"]}
        self.assertNotIn("secrets", resources)
        self.assertEqual(verbs, {"get", "list", "watch"})
        self.assertTrue({"pods", "events"} <= resources)

    def jq_filter(self, marker):
        text = (ROOT / "scripts/stack/catalog-up.sh").read_text(encoding="utf-8")
        line = next(l for l in text.splitlines() if marker in l)
        return re.search(r"'([^']+)'", line.split(marker, 1)[1]).group(1)

    def test_granted_namespaces_come_from_the_catalog_entries(self):
        flt = self.jq_filter('--argjson e "$entries"')
        agents = {"items": [{"metadata": {"name": "uk8s-a"}, "spec": {"tools": [{"entry": "kubernetes-readonly"}]}},
                            {"metadata": {"name": "uk8s-b"}, "spec": {"tools": []}},
                            {"metadata": {"name": "uk8s-c"}, "spec": {"tools": [{"entry": "gitlab-readonly"}]}}]}
        out = subprocess.run(["jq", "-r", "--argjson", "e", '["kubernetes-readonly"]', flt], input=json.dumps(agents),
                             capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(out, "uk8s-a")

    def test_stale_bindings_are_only_those_without_a_grant(self):
        # Live defect (chart-path suites proof, 28 Nov 2026): inside "$keep | contains(...)" the dot was $keep itself, so
        # every binding counted as stale and the step removed the bindings it had just applied.
        # Since the chart-hardening review fix the list comes from render.py stale_bindings (catalog-managed bindings in
        # owned agent namespaces only; tests/test_chart_hardening.py covers the ownership checks).
        names = ("uk8s-a", "uk8s-stack-proof", "uk8s-old", "uk8s-ab")
        namespaces = [{"metadata": {"name": n, "labels": {"app.kubernetes.io/part-of": n},
                                    "annotations": {"uk8s.io/pod-security-exception": "substrate-worker"}}} for n in names]
        bindings = real.k8s_bindings(["uk8s-a", "uk8s-old", "uk8s-ab"]) + [
            {**real.k8s_bindings(["uk8s-a"])[0], "metadata": {**real.k8s_bindings(["uk8s-a"])[0]["metadata"],
                                                               "namespace": "uk8s-stack-proof"}}]
        stale = real.stale_bindings(bindings, namespaces, ["uk8s-a"])
        self.assertEqual([meta["namespace"] for meta in stale], ["uk8s-ab", "uk8s-old"])

    def test_rebuild_runs_the_bindings_after_the_agents(self):
        text = (ROOT / "cluster/rebuild.sh").read_text(encoding="utf-8")
        agents = text[text.index("chart_agents() {"):]
        self.assertLess(agents.index("--only agent"), agents.index("--only bindings"))
        self.assertIn("STEPS=(settings listener kro admission skills catalog gitlab agent bindings frontdoor)",
                      (ROOT / "scripts/stack/catalog-up.sh").read_text(encoding="utf-8"))


class ReleaseRerunTest(unittest.TestCase):
    def test_release_rerun_keeps_the_model_route_namespaces(self):
        text = (ROOT / "scripts/stack/up.sh").read_text(encoding="utf-8")
        body = text[text.index("stack_values() {"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('if [[ -z "${STACK_MODEL_NAMESPACES+set}" ]]; then', body)
        self.assertIn("get values substrate -n ate-system -o json", body)
        self.assertIn('actor.modelNamespaces="$namespaces"', body)


class GitlabCatalogTest(unittest.TestCase):
    """STACK-14: the reviewed GitLab entry, skipped cleanly without its settings; per-server tool hosts."""

    def setUp(self):
        self.entries = catalog.catalogue(ROOT / "catalog")

    def helm_values(self, *extra):
        out = subprocess.run([sys.executable, "-B", str(ROOT / "tools/catalog/render.py"), "helm-values", *extra],
                             capture_output=True, text=True, check=True).stdout
        return [t["name"] for t in json.loads(out)["catalogTools"]]

    def test_entry_is_reviewed_read_only_and_needs_settings(self):
        entry = self.entries["tools"]["gitlab-readonly"]
        access = json.loads((ROOT / "catalog/tool-access.json").read_text())["servers"][entry["server"]]
        self.assertEqual((entry["namespace"], entry["egressClass"], entry["requiresSettings"]),
                         ("uk8s-tools-gitlab", "gitlab-https", "gitlab"))
        self.assertEqual({access[t] for t in entry["tools"]}, {"read"})
        self.assertEqual(len(entry["tools"]), 4)

    def test_helm_test_covers_it_only_when_deployed(self):
        self.assertEqual(self.helm_values(), ["kubernetes-readonly"])
        self.assertEqual(self.helm_values("--include", "gitlab-readonly"), ["kubernetes-readonly", "gitlab-readonly"])
        up = (ROOT / "scripts/stack/up.sh").read_text(encoding="utf-8")
        self.assertIn('render.py" gitlab-ready "$STACK_GITLAB_SETTINGS"', up)
        self.assertIn("include=(--include gitlab-readonly)", up)

    def test_catalog_up_skips_cleanly_and_drops_undeployed_grants(self):
        text = (ROOT / "scripts/stack/catalog-up.sh").read_text(encoding="utf-8")
        self.assertIn('say "SKIP gitlab: no GitLab settings', text)
        self.assertIn('drop_undeployed "$work/agent.json"', text)
        flt = "'.spec.tools |= map(select(.entry != $e))'"
        self.assertIn(flt, text)

    def test_assay_stays_toolless_and_lookout_reads_gitlab(self):
        owners = {catalog.parse(p)["metadata"]["name"]: catalog.parse(p)["spec"]
                  for p in (ROOT / "catalog/examples").glob("*.json")}
        self.assertEqual(owners["uk8s-assay-evaluator"]["tools"], [])
        matrix = json.loads((ROOT / "examples/grant-matrix.json").read_text())
        self.assertFalse([g for g in matrix["grants"] if g["namespace"] == "uk8s-assay-evaluator"
                          and g["server"] in ("uk8s-k8s-reader-mcp", "uk8s-gitlab-reader-mcp")])
        lookout = {g["entry"]: g["tools"] for g in owners["uk8s-lookout-review"]["tools"]}
        self.assertEqual(lookout["gitlab-readonly"], self.entries["tools"]["gitlab-readonly"]["tools"])

    def test_two_entries_get_per_server_hosts_on_the_listener_port(self):
        settings = module("one_path_settings_suites", "tests/test_stack_one_path.py").settings()
        settings["SELF_TEST_AGENT_ORIGIN"] = "https://uk8s-proof.example.test:8443"
        graph = catalog.agent_graph(catalog.catalogue(ROOT / "catalog", settings), settings)
        nodes = {n["id"]: n["template"] for n in graph["spec"]["resources"]}
        url = nodes["toolServers"]["spec"]["url"]
        self.assertIn('size(schema.spec.tools) == 1 ? "https://uk8s-proof.example.test:8443"', url)
        self.assertIn('".uk8s-proof.example.test:8443" + ', url)
        route = nodes["toolRoutes"]["spec"]
        self.assertEqual(route["hostnames"][0], "uk8s-proof.example.test")
        self.assertIn('.uk8s-proof.example.test"', route["hostnames"][1])
        self.assertEqual([p["sectionName"] for p in route["parentRefs"]], ["https", "https-tools"])

    def test_wildcard_dns_names_and_certificate_source(self):
        corefile = ".:53 {\n    errors\n}\n"
        patched = coredns.patch(corefile, "a.example.test", "192.0.2.1", ["uk8s-k8s-reader-mcp.a.example.test"])
        self.assertIn("192.0.2.1 a.example.test uk8s-k8s-reader-mcp.a.example.test", patched)
        with self.assertRaises(SystemExit):
            coredns.patch(corefile, "a.example.test", "192.0.2.1", ["bad host"])
        self.assertIn('gateway_tls(host + ",*." + host)', (ROOT / "scripts/stack/prereqs.py").read_text(encoding="utf-8"))

    @unittest.skipUnless(importlib.util.find_spec("cryptography"), "cryptography is not installed here")
    def test_wildcard_certificate(self):
        from cryptography import x509
        out = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/stack/prereqs.py"), "app-tls", "a.example.test"],
                             capture_output=True, text=True, check=True).stdout
        tls = json.loads(out)["items"][0]
        cert = x509.load_pem_x509_certificates(base64.b64decode(tls["data"]["tls.crt"]))[0]
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
        self.assertEqual(names, ["a.example.test", "*.a.example.test"])


if __name__ == "__main__":
    unittest.main()
