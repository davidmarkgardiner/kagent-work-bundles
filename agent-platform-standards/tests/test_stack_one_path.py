"""Offline checks for the one install path (STACK-08, STACK-10, STACK-11)."""

import importlib.util
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


catalog = module("stack_catalog_one_path", "tools/catalog/render.py")
probe = module("stack_probe_one_path", "tools/catalog/self_test.py")
skills_oci = module("skills_oci_one_path", "scripts/kro/lab/skills_oci.py")
EXAMPLES = sorted((ROOT / "catalog/examples").glob("*.json"))


def settings():
    base = ROOT / "rgd/uk8s-secure-agent.yaml"
    values = {key: "fixture-placeholder" for key in re.findall(catalog.PLACEHOLDER, base.read_text(encoding="utf-8"))}
    values.update({
        "EMAIL_DOMAIN": "example.test", "ENV": "proof", "GATEWAY_DNS_SUFFIX": "example.test",
        "JWT_ISSUER": "https://app.example.test", "MODEL_NAME": "test-model",
        "MODEL_GATEWAY_URL": "https://model.example.test/v1", "MODEL_ROUTE_AUDIENCE": "model",
        "SKILLS_OCI_REPOSITORY": "192.0.2.10:5000/uk8s-skills", "SELF_TEST_API_CIDRS": "192.0.2.1/32",
        "SELF_TEST_AGENT_ORIGIN": "https://uk8s-proof.example.test",
        "SELF_TEST_IMAGE": "registry.example.test/python@sha256:" + "a" * 64,
        "SELF_TEST_JWT_ISSUER": "https://token.example.test", "SELF_TEST_JWKS_URL": "https://token.example.test/jwks",
    })
    return values


class CatalogMappingTest(unittest.TestCase):
    """STACK-08: every example agent can be created from catalog names."""

    def setUp(self):
        self.settings = settings()
        self.entries = catalog.catalogue(ROOT / "catalog", self.settings)
        self.matrix = catalog.parse(ROOT / "examples/grant-matrix.json")

    def test_every_legacy_example_has_a_catalog_request(self):
        legacy = set()
        for path in (ROOT / "examples/gitops/secure-agents").glob("*.yaml"):
            legacy.add(re.search(r"^  name: (\S+)", path.read_text(encoding="utf-8"), re.M)[1])
        mapped = {catalog.parse(path)["metadata"]["name"] for path in EXAMPLES}
        self.assertEqual(legacy, mapped)
        self.assertEqual(len(mapped), 7)

    def test_every_request_renders_and_passes_the_grant_matrix(self):
        for path in EXAMPLES:
            with self.subTest(path.name):
                owner = catalog.render_request(catalog.parse(path), self.entries, self.matrix, self.settings)
                spec = owner["spec"]
                self.assertIn(spec["modelConfig"], self.entries["models"])
                self.assertTrue(all(skill in self.entries["skills"] for skill in spec["skills"]))
                if spec["tools"]:
                    self.assertTrue(any(g["entry"] == catalog.PROBE_ENTRY and catalog.PROBE_TOOL in g["tools"]
                                        for g in spec["tools"]))

    def test_skills_models_and_toolless_agents_are_mapped(self):
        owners = {catalog.parse(p)["metadata"]["name"]: catalog.parse(p)["spec"] for p in EXAMPLES}
        self.assertEqual(owners["uk8s-sentinel-investigator"]["skills"], ["uk8s-cluster-health-triage"])
        self.assertEqual(owners["uk8s-lookout-review"]["skills"], ["uk8s-merge-request-review"])
        self.assertEqual(owners["uk8s-warden-completion"]["modelConfig"], "reasoning")
        for name in ("uk8s-platform-hello", "uk8s-guard-findings", "uk8s-assay-evaluator"):
            self.assertEqual(owners[name]["tools"], [], name)
        # STACK-14: Lookout reads GitLab through the catalog (and holds the self-test probe); Assay stays toolless.
        self.assertEqual({g["entry"]: g["tools"] for g in owners["uk8s-lookout-review"]["tools"]}, {
            "kubernetes-readonly": ["k8s_get_resources"],
            "gitlab-readonly": ["get_file_contents", "get_merge_request", "get_merge_request_diffs", "get_repository_tree"]})

    def test_tools_without_the_probe_are_refused_and_toolless_is_allowed(self):
        owner = catalog.parse(ROOT / "catalog/examples/assay.json")
        owner["spec"]["tools"] = [{"entry": "kubernetes-readonly", "tools": ["k8s_get_events"]}]
        with self.assertRaises((catalog.Rejected, ValueError)):
            catalog.render_request(owner, self.entries, self.matrix, self.settings)
        policy = catalog.admission(self.entries, self.matrix, self.settings)[1]
        rule = next(v["expression"] for v in policy["spec"]["validations"] if "self-test tool" in v.get("message", ""))
        self.assertTrue(rule.startswith("size(variables.catalogTools) == 0 || "))
        graph = catalog.agent_graph(self.entries, self.settings)
        self.assertIn("maxItems=8", graph["spec"]["schema"]["spec"]["tools"])
        self.assertNotIn("minItems", graph["spec"]["schema"]["spec"]["tools"])

    def test_self_test_mode_follows_the_tool_list(self):
        graph = catalog.agent_graph(self.entries, self.settings)
        job = next(n for n in graph["spec"]["resources"] if n["id"] == "selfTest")["template"]
        env = {e["name"]: e["value"] for e in job["spec"]["template"]["spec"]["containers"][0]["env"]}
        self.assertEqual(env["PROBE_MODE"], '${size(schema.spec.tools) == 0 ? "model" : "tool"}')
        nonce = "ab12" * 12
        done = {"id": "r", "result": {"task": {"status": {"state": "TASK_STATE_COMPLETED",
                                                           "message": {"parts": [{"text": nonce.upper()}]}}}}}
        self.assertTrue(probe.proves_challenge(done, "r", nonce.upper()))
        self.assertFalse(probe.proves_challenge(done, "r", nonce + "x"))
        self.assertIn('PROBE_MODE", "tool") == "model"', (ROOT / "tools/catalog/self_test.py").read_text(encoding="utf-8"))

    def test_no_grant_is_added_for_the_catalog(self):
        # Assay stays the real-tools negative control: no reviewed-server row until the platform owner approves one.
        rows = [g for g in self.matrix["grants"] if g["namespace"] == "uk8s-assay-evaluator"]
        self.assertNotIn("uk8s-k8s-reader-mcp", {g["server"] for g in rows})


class AdmissionFixtureTest(unittest.TestCase):
    def test_gateway_identity_rewrites_only_the_legacy_principal(self):
        check = module("admission_check_one_path", "scripts/admission/check.py")
        good = ROOT / "tests/fixtures/admission/good/authz-gateway-only.yaml"
        self.assertEqual(check.fixture_file(good), str(good))
        sent = Path(check.fixture_file(good, "ns/uk8s-stack-app/sa/uk8s-stack-app"))
        try:
            text = sent.read_text(encoding="utf-8")
            self.assertIn("cluster.local/ns/uk8s-stack-app/sa/uk8s-stack-app", text)
            self.assertNotIn("uk8s-platform-gateway", text)
            self.assertEqual(text.replace("uk8s-stack-app/sa/uk8s-stack-app", "uk8s-platform-gateway/sa/uk8s-platform-gateway"),
                             good.read_text(encoding="utf-8"))
        finally:
            sent.unlink()
        other = ROOT / "tests/fixtures/admission/good/peer-strict.yaml"
        self.assertEqual(check.fixture_file(other, "ns/a/sa/b"), str(other))
        self.assertEqual(check.main(["--context", "kind-x", "--gateway-identity", "bad identity"]), 2)

    def test_chart_smoke_creates_the_live_fixtures_and_names_the_gateway(self):
        text = (ROOT / "cluster/rebuild.sh").read_text(encoding="utf-8")
        smoke = text[text.index("chart_smoke() {"):text.index("chart_attack() {")]
        self.assertIn("tests/fixtures/admission-live/chart-fixtures.yaml", smoke)
        self.assertIn("--gateway-identity", smoke)


class MigrationTest(unittest.TestCase):
    def test_migration_refreshes_the_kro_schema_cache_after_the_crd_change(self):
        text = (ROOT / "scripts/catalog/migrate.sh").read_text(encoding="utf-8")
        change = text.index("kro.run/allow-breaking-changes- >/dev/null")
        restart = text.index("rollout restart deployment/kro")
        rewrite = text.index("k replace -f -")
        self.assertLess(change, restart)
        self.assertLess(restart, rewrite)
        self.assertIn('has("selfTest")', text[change:restart])
        self.assertNotIn("rollout restart deployment/kro", text[:change])

    def test_legacy_fixture_is_guarded_and_plans_by_default(self):
        text = (ROOT / "scripts/catalog/legacy-fixture.sh").read_text(encoding="utf-8")
        self.assertLess(text.index('kind_target "$cluster"'), text.index('bash "$ROOT/scripts/kro/install.sh"'))
        self.assertIn("if ! $apply; then", text)
        self.assertIn("createdBy", text)


class SkillsOnChartPathTest(unittest.TestCase):
    """STACK-11: the chart path publishes the digest every catalog skill entry pins."""

    def test_catalog_skill_digests_match_the_reproducible_artifact(self):
        digest = skills_oci.digest(ROOT / "examples/gitops/skills") if hasattr(skills_oci, "digest") else None
        if digest is None:
            digest = subprocess.run(["python3", "-I", "scripts/kro/lab/skills_oci.py", "digest", "examples/gitops/skills"],
                                    cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
        skills = json.loads((ROOT / "catalog/skills.json").read_text(encoding="utf-8"))
        for name, item in skills.items():
            self.assertEqual(item["source"]["oci"], "<SKILLS_OCI_REPOSITORY>@" + digest, name)
            self.assertTrue((ROOT / "examples/gitops" / item["source"]["path"]).is_dir(), name)

    def test_catalog_up_publishes_skills_before_the_catalog(self):
        text = (ROOT / "scripts/stack/catalog-up.sh").read_text(encoding="utf-8")
        self.assertIn("STEPS=(settings listener kro admission skills catalog gitlab agent bindings frontdoor)", text)
        self.assertIn("SKILLS_OCI_REPOSITORY=$skills_ip:5000/uk8s-skills", text)
        self.assertIn('bash "$ROOT/scripts/kro/skills.sh"', text)
        self.assertIn("do not resolve to the published artifact", text)
        self.assertIn('all) requests=("$ROOT"/catalog/examples/*.json)', text)


class OnePathTest(unittest.TestCase):
    """STACK-10: rebuild.sh builds new clusters through the chart path; legacy only for the workbench."""

    def run_rebuild(self, *argv, **env):
        return subprocess.run(["bash", "cluster/rebuild.sh", *argv], cwd=ROOT, capture_output=True, text=True,
                              env={**os.environ, "CLUSTER_SETTINGS": "/nonexistent", **env}, timeout=60)

    def test_unknown_step_lists_the_chart_steps_for_a_new_cluster(self):
        result = self.run_rebuild("--prove-as", "uk8s-offline-test", "--only", "nonsense")
        self.assertEqual(result.returncode, 2)
        self.assertIn("preflight stack catalog agents kagent-fence frontdoor controller-mtls f3-stopgap observability smoke "
                      "attack connectivity", result.stderr)

    def test_workbench_keeps_the_legacy_steps_and_refuses_the_chart_path(self):
        result = self.run_rebuild("--only", "nonsense")
        self.assertEqual(result.returncode, 2)
        self.assertIn("preflight cluster gateway-api", result.stderr)
        result = self.run_rebuild("--only", "stack", REBUILD_PATH="chart")
        self.assertEqual(result.returncode, 2)
        self.assertIn("never targets the workbench", result.stderr)

    def test_chart_steps_call_the_stack_scripts(self):
        text = (ROOT / "cluster/rebuild.sh").read_text(encoding="utf-8")
        for needle in ('bash "$ROOT/scripts/stack/up.sh" --cluster "$CLUSTER"', "CATALOG_REQUEST=all catalog_up --only agent",
                       "frontdoor-probe.sh", 'tests/attack/run.sh', 'tests/connectivity/run.py'):
            self.assertIn(needle, text)
        self.assertNotIn('--cluster "$CLUSTER" "$model_key"', text)

    def test_chart_observability_creates_its_namespace_without_the_replica(self):
        text = (ROOT / "cluster/rebuild.sh").read_text(encoding="utf-8")
        body = text[text.index("chart_observability() {"):text.index("chart_smoke() {")]
        self.assertIn('"name":"uk8s-observability"', body)
        self.assertIn("OBS_GRAFANA=0", body)
        self.assertNotIn("mark ", body)  # the legacy step markers live in a namespace the chart path does not create

    def test_front_door_message_id_is_fresh(self):
        text = (ROOT / "scripts/stack/frontdoor-probe.sh").read_text(encoding="utf-8")
        self.assertIn('--arg id "frontdoor-proof-$(date +%s)-$RANDOM"', text)
        self.assertIn("messageId: $id", text)

    def test_suites_run_and_fail_the_build_at_the_end(self):
        text = (ROOT / "cluster/rebuild.sh").read_text(encoding="utf-8")
        self.assertIn("suite_failures=$((suite_failures + 1))", text)
        self.assertIn('(( suite_failures == 0 )) || die', text)

    def test_every_catalog_agent_has_a_front_door_task(self):
        tasks = json.loads((ROOT / "scripts/stack/agent-tasks.json").read_text(encoding="utf-8"))
        self.assertEqual(set(tasks), {catalog.parse(p)["metadata"]["name"] for p in EXAMPLES})

    def test_front_door_probe_never_uses_a_fixed_local_port(self):
        text = (ROOT / "scripts/stack/frontdoor-probe.sh").read_text(encoding="utf-8")
        self.assertNotIn("18443", text)
        self.assertIn("port-forward svc/uk8s-ingress :443", text)
        self.assertIn('kill -0 "$pf"', text)

    def test_bad_signature_token_always_differs(self):
        text = (ROOT / "scripts/stack/frontdoor-probe.sh").read_text(encoding="utf-8")
        self.assertNotIn("s/(.)(.)$", text)
        snippet = text[text.index("python3 -I -c 'import sys\nh = open"):]
        code = snippet[len("python3 -I -c '"):snippet.index("' \"$work/allow\"")]
        import tempfile
        scheme = "Authorization: " + "Bear" + "er "  # built at run time: no token-shaped literal in the repo
        for header in (scheme + "a.b." + "c" * 20 + "zz", scheme + "a.b." + "A" * 22):
            with tempfile.NamedTemporaryFile("w", delete=False) as handle:
                handle.write(header + "\n")
            out = subprocess.run(["python3", "-I", "-c", code, handle.name], capture_output=True, text=True, check=True).stdout
            os.unlink(handle.name)
            self.assertNotEqual(out.strip(), header)
            self.assertEqual(len(out.strip()), len(header))
        self.assertIn('! cmp -s "$work/allow" "$work/bad"', text)

    def test_front_door_probe_uses_the_agents_own_caller(self):
        text = (ROOT / "scripts/stack/frontdoor-probe.sh").read_text(encoding="utf-8")
        self.assertIn("{.spec.callers[0]}", text)
        self.assertNotIn("caller_ns=uk8s-overseer-intake", text)


if __name__ == "__main__":
    unittest.main()
