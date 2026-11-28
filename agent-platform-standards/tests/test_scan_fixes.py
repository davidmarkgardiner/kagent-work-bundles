"""Offline checks for the scan-fixes run (2026-11-28): each fails without its fix. Live proofs: evidence/scan-fixes.md."""

import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


GM = module("tools/kro/grant_matrix.py", "grant_matrix")
X = module("tests/attack/execute.py", "attack_execute_scan_fixes")
RENDER = module("tools/kro/render.py", "render_scan_fixes")


def text(path):
    return (ROOT / path).read_text(encoding="utf-8")


def example(name):
    """An example SecureAgent as plain data, through the bundle's own YAML loader."""
    doc, = RENDER.load_documents(str(ROOT / "examples/gitops/secure-agents" / name))
    return json.loads(json.dumps(doc).replace("<EMAIL_DOMAIN>", "example.com"))


class GrantMatrixAdmission(unittest.TestCase):
    """Sol 1: SecureAgent grants must come from the reviewed matrix, fail closed, on CREATE and UPDATE."""

    def setUp(self):
        self.matrix = json.loads(text("examples/grant-matrix.json"))
        self.data = GM.data(self.matrix, {"EMAIL_DOMAIN": "example.com"})

    def test_policy_is_fail_closed_on_create_and_update(self):
        policy = text("policies/kro/uk8s-grant-matrix.yaml")
        self.assertIn("failurePolicy: Fail", policy)
        self.assertIn('operations: ["CREATE", "UPDATE"]', policy)
        self.assertIn('resources: ["secureagents", "classicsecureagents"]', policy)
        self.assertIn("parameterNotFoundAction: Deny", policy)
        self.assertIn('validationActions: ["Deny"]', policy)
        for key in (".team'", ".owner'", ".callers'", ".server.'", "!t.contains('*')"):
            self.assertIn(key, policy)

    def test_install_applies_matrix_and_policy_before_the_rgds(self):
        install = text("scripts/kro/install.sh")
        cm = install.index("tools/kro/grant_matrix.py configmap")
        pol = install.index("-f policies/kro/uk8s-grant-matrix.yaml")
        rgd = install.index('for text in "${filled[@]}"')
        self.assertLess(cm, pol)
        self.assertLess(pol, rgd)

    def test_every_example_secure_agent_is_admitted(self):
        for path in sorted((ROOT / "examples/gitops/secure-agents").glob("*.yaml")):
            self.assertEqual(GM.check(example(path.name), self.data), [], path.name)

    def test_out_of_matrix_requests_are_refused(self):
        assay = example("assay.yaml")
        cases = {
            "extra tool": lambda a: a["spec"]["tools"][0]["tools"].append("k8s_delete_resource"),
            "wildcard": lambda a: a["spec"]["tools"][0]["tools"].append("*"),
            "extra server": lambda a: a["spec"]["tools"].append({"server": "uk8s-gitlab-review-mcp", "tools": ["lookout_get_mr"]}),
            "extra caller": lambda a: a["spec"]["callers"].append("system:serviceaccount:x:y"),
            "owner": lambda a: a["spec"].update(ownerContact="attacker@example.com"),
            "team": lambda a: a["spec"].update(team="rogue"),
            "unknown agent": lambda a: a["metadata"].update(name="uk8s-rogue-helper"),
        }
        for label, mutate in cases.items():
            agent = json.loads(json.dumps(assay))
            mutate(agent)
            self.assertTrue(GM.check(agent, self.data), label)

    def test_configmap_refuses_wildcards_in_the_matrix(self):
        bad = json.loads(json.dumps(self.matrix))
        bad["grants"][0]["tools"].append("k8s_*")
        with self.assertRaises(ValueError):
            GM.data(bad)

    def test_drift_still_reads_the_matrix(self):
        drift = module("tools/drift/drift.py", "drift_scan_fixes")
        self.assertIn("agents", drift.matrix(ROOT / "examples/grant-matrix.json"))


class TokenHygiene(unittest.TestCase):
    """Sol 6: caller and actor JWTs default to five minutes; an emergency subject disable exists."""

    def test_actor_jwts_live_five_minutes(self):
        ttls = [int(v) for v in re.findall(r"(?m)^\s+expirationSeconds: (\d+)$", text("rgd/uk8s-secure-agent.yaml"))]
        self.assertEqual(len(ttls), 2)
        self.assertTrue(all(t <= 300 for t in ttls), ttls)

    def test_lab_callers_mint_five_minutes(self):
        self.assertEqual(module("scripts/kro/lab/jwt.py", "labjwt_scan_fixes").DEFAULT_TTL, 300)
        self.assertIn("ttl=300", text("scripts/replica/jwt.py"))
        self.assertIn("ttl=300", text("tests/attack/execute.py"))

    def test_denylist_is_a_gateway_wide_require_rule(self):
        policy = text("policies/gateway/uk8s-subject-denylist.yaml")
        self.assertIn("action: Require", policy)
        self.assertIn("kind: Gateway", policy)
        self.assertIn("'!has(jwt.sub) || !(jwt.sub in [\"uk8s:disabled:none\"])'", policy)

    def test_denylist_script_renders_and_refuses_odd_subjects(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "s.env").write_text("KRO_CONTEXT=kind-x\nGATEWAY_NAME=gw\nGATEWAY_NAMESPACE=uk8s-gw\n", encoding="utf-8")
        env = {"KRO_SETTINGS": str(tmp / "s.env"), "PATH": "/usr/bin:/bin"}
        script = str(ROOT / "scripts/kro/subject-denylist.sh")
        ok = subprocess.run(["bash", script, "render", "system:serviceaccount:a:b"], capture_output=True, text=True,
                            env=env, check=False)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn('["system:serviceaccount:a:b", "uk8s:disabled:none"]', ok.stdout)
        self.assertIn("namespace: uk8s-gw", ok.stdout)
        bad = subprocess.run(["bash", script, "render", 'x"] || true || ["'], capture_output=True, text=True, env=env,
                             check=False)
        self.assertNotEqual(bad.returncode, 0)


GUARD = ("/../", "/./", "//", "%2e", "%2E", "%2f", "%2F", "%5c", "%5C")


def guard_allows(path):
    """A Python mirror of the RGD's path guard expression."""
    return not (any(g in path for g in GUARD) or path.endswith("/..") or path.endswith("/."))


class PathCanonicalisation(unittest.TestCase):
    """GLM 6, Kimi 4: dot segments and encoded separators never reach the backend; one Allow expression only."""

    def setUp(self):
        self.rgd = text("rgd/uk8s-secure-agent.yaml")

    def test_agent_allow_rule_is_a_single_expression(self):
        block = self.rgd[self.rgd.index("- id: agentAuth"):self.rgd.index("- id: peerAuthentication")]
        policy = block[block.index("matchExpressions:"):block.index("readyWhen:")]
        entries = [l for l in policy.splitlines() if l.strip().startswith("- ")]
        self.assertEqual(len(entries), 1, entries)
        self.assertIn('" && jwt.sub in " + json.marshal(schema.spec.callers) + " && !(request.path', entries[0])

    def test_tool_route_has_the_guard_and_sets_the_agent_subject(self):
        block = self.rgd[self.rgd.index("- id: toolAuth"):self.rgd.index("- id: toolAccess")]
        self.assertIn("action: Require", block)
        self.assertIn("request.path.contains('/../')", block)
        self.assertIn("name: x-uk8s-agent-subject", block)
        self.assertIn("value: jwt.sub", block)

    def test_guard_mirror(self):
        for path in ("/agents/uk8s-a-b/uk8s-a-b-agent/", "/mcp/uk8s-a-b/uk8s-x-mcp"):
            self.assertTrue(guard_allows(path))
        for path in ("/agents/a/a-agent/../../b/b-agent/", "/agents/a/a-agent/%2e%2e/%2E%2E/b/", "/agents/a/a-agent/..%2Fb",
                     "/mcp/a/x/../y", "/agents//a/", "/agents/a/a-agent/.."):
            self.assertFalse(guard_allows(path), path)
        for g in GUARD:
            self.assertIn("'%s'" % g, self.rgd)

    def test_cases_and_runners_exist(self):
        cases = {c["id"]: c for c in json.loads(text("tests/attack/cases.json"))}
        ids = ["PC-0%d" % i for i in range(1, 9)] + ["MC-0%d" % i for i in range(1, 8)] + ["GM-01"]
        for case_id in ids:
            self.assertIn(case_id, cases)
            self.assertTrue(hasattr(X.Cases, case_id.replace("-", "_")), case_id)
        self.assertEqual(cases["GM-01"]["response"], 422)


class Limits(unittest.TestCase):
    """Sol 8: body ceiling on the replica route, per-subject rate limits, explicit resources."""

    def test_rate_limit_per_subject_on_both_secure_agent_routes(self):
        rgd = text("rgd/uk8s-secure-agent.yaml")
        self.assertEqual(rgd.count("requests: ${schema.spec.maxRequestsPerMinute}"), 2)
        self.assertEqual(rgd.count("key: jwt.sub"), 2)
        self.assertIn("maxRequestsPerMinute: integer | default=120 minimum=1 maximum=600", rgd)

    def test_replica_route_has_a_body_ceiling(self):
        agent = text("scripts/replica/manifests/agent.yaml")
        self.assertIn("maxBytes: 1048576", agent)
        self.assertIn("failureMode: FailClosed", agent)
        self.assertIn('check "2 MiB body with a valid token (body ceiling)" "413"', text("scripts/replica/smoke.sh"))

    def test_resources_on_workers_and_gateways(self):
        rgd = text("rgd/uk8s-secure-agent.yaml")
        self.assertIn("memory: 2Gi", rgd[rgd.index("- id: workerPool"):rgd.index("- id: harness")])
        lab = text("scripts/kro/lab/uk8s-lab-platform.yaml")
        self.assertIn("memory: 1Gi", lab[lab.index("- id: gatewayParameters"):lab.index("- id: gateway\n")])
        self.assertIn("memory: 1Gi", text("scripts/replica/manifests/gateway.yaml"))


class Availability(unittest.TestCase):
    """Sol 9: two replicas, soft spread and a PodDisruptionBudget for the lab tool servers, JWKS and gateway."""

    def test_lab_platform(self):
        lab = text("scripts/kro/lab/uk8s-lab-platform.yaml")
        self.assertEqual(lab.count("replicas: 2"), 3)
        self.assertEqual(lab.count("whenUnsatisfiable: ScheduleAnyway"), 3)
        self.assertNotIn("DoNotSchedule", lab)
        for marker in ("- id: stubDisruptionBudgets", "- id: jwksDisruptionBudget", "podDisruptionBudget:", "preStop:"):
            self.assertIn(marker, lab)


class ToolEgress(unittest.TestCase):
    """Sol P4, Kimi 8: tools reach no metadata, pod or Service address; opt-in external egress is 443 only."""

    def test_policy_excludes_cluster_and_metadata_ranges(self):
        policy = text("policies/network/uk8s-tool-egress.yaml")
        for placeholder in ("<LINK_LOCAL_CIDR>", "<LOOPBACK_CIDR>", "<POD_CIDR>", "<SERVICE_CIDR>"):
            self.assertIn("- " + placeholder, policy)
        self.assertIn("uk8s.io/tool-egress: external", policy)
        self.assertEqual(re.findall(r"(?m)^\s+port: (\d+)$", policy), ["443"])

    def test_script_computes_the_rfc_ranges(self):
        script = text("scripts/kro/tool-egress.sh")
        code = re.search(r"python3 -I -c '(import ipaddress[^']+)'", script).group(1)
        out = subprocess.run(["python3", "-I", "-c", code], capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(len(out), 2)
        self.assertTrue(out[0].startswith("169.254.") and out[0].endswith("/16"), out)
        self.assertTrue(out[1].startswith("127.") and out[1].endswith("/8"), out)


class Logging(unittest.TestCase):
    """Sol 10: decisions keep the trace id; credentials never survive parsing or reach a report."""

    def test_decision_fields_redact_tokens_and_keep_the_trace(self):
        # A JWT-shaped value built at run time (no literal credential-shaped string in the repository).
        fake = ".".join(X.b64url(json.dumps(part).encode()) for part in ({"alg": "RS256"}, {"sub": "x"}, {"sig": "y" * 12}))
        line = ('2026-11-28T09:00:00Z info request route=a/b http.path=/x http.status=403 reason=Authorization '
                'error="bad %s" trace.id=0123456789abcdef0123456789abcdef jwt.sub=x' % fake)
        _, fields = X.parse_log_line(line)
        self.assertEqual(fields["trace.id"], "0123456789abcdef0123456789abcdef")
        self.assertNotIn(fake, json.dumps(fields))
        with self.assertRaises(X.SecretLeak):
            X.leak_check([json.dumps({"seen": fake})], [fake])

    def test_proof_checks_live_logs_for_tokens(self):
        proof = text("scripts/kro/scan_fixes_proof.py")
        self.assertIn('"minted_tokens_found": leaked', proof)
        self.assertIn('"jwt_shaped_strings"', proof)


class Readiness(unittest.TestCase):
    def test_go_no_go_list_names_each_protected_item(self):
        doc = text("docs/PRODUCTION-READINESS.md")
        for item in ("Controller ingress on 8083 STRICT", "JWKS over HTTPS", "Native MCP egress trust CA",
                     "Impersonate and token-mint RBAC", "Shared hostPath", "Model route authentication"):
            self.assertIn(item, doc)


if __name__ == "__main__":
    unittest.main()
