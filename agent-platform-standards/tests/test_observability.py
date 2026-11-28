"""Offline tests for scripts/observability (up.sh, down.sh, traffic.sh) with stubbed kubectl, helm and free, and for
the live map's placeholder rule found on the real cluster. No cluster is contacted.

The stubs record every call and every manifest applied, so the tests check the guards (kind context, memory), that
the scripts only touch uk8s-* namespaces and their own labelled objects, and the defect found on the lab on
2026-11-27: a first allow NetworkPolicy in a namespace without one isolated every pod there and cut its traffic.
"""

import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
OBS = ROOT / "scripts" / "observability"
OWNER = "app.kubernetes.io/part-of=uk8s-observability-stack"
PROTECTED = {"default", "kagent", "ate-system", "agentgateway-system", "podcertificate-controller-system",
             "local-path-storage", "kube-system"}

KUBECTL = textwrap.dedent('''\
    #!/usr/bin/env python3
    import json, os, pathlib, sys
    state = pathlib.Path(os.environ["STUB_STATE"])
    args = sys.argv[1:]
    with open(state / "calls.log", "a") as log:
        log.write("kubectl " + " ".join(args) + "\\n")
    args = args[2:] if args[:1] == ["--context"] else args
    ns = None
    if args[:1] == ["-n"]:
        ns, args = args[1], args[2:]
    if args[:1] == ["get"] and args[1].startswith("--raw"):
        sys.exit(0)
    if args[:2] == ["get", "namespace"]:
        sys.exit(0 if args[2] == "uk8s-observability" else 1)
    if args[:2] == ["get", "crd"]:
        sys.exit(0)
    if args[:2] == ["get", "namespaces"]:
        print("\\n".join("namespace/" + n for n in os.environ["STUB_NAMESPACES"].split(",")))
        sys.exit(0)
    if args[:2] == ["get", "gateways.gateway.networking.k8s.io"]:
        print(os.environ.get("STUB_GATEWAYS", json.dumps({"items": []})))
        sys.exit(0)
    if args[:2] == ["get", "networkpolicies"]:
        isolated = json.loads(os.environ.get("STUB_ISOLATED", "{}")).get(ns, [])
        print(json.dumps({"items": [{"spec": {"podSelector": {}, "policyTypes": isolated}}] if isolated else []}))
        sys.exit(0)
    if args[:2] == ["get", "deployment"]:
        print(json.dumps({"spec": {"template": {"spec": {
            "volumes": [{"name": "data"}, {"name": "uk8s-obs-datasources"}, {"name": "uk8s-obs-dashboards"}],
            "containers": [{"name": "grafana", "volumeMounts": [{"name": "data"}, {"name": "uk8s-obs-datasources"},
                                                                {"name": "uk8s-obs-dashboards"}]}]}}}}))
        sys.exit(0)
    if args[:1] == ["apply"]:
        with open(state / "applied.yaml", "a") as out:
            out.write(sys.stdin.read() + "\\n---\\n")
        sys.exit(0)
    if args[:1] == ["create"]:
        print("apiVersion: v1\\nkind: ConfigMap\\nmetadata:\\n  name: %s\\n  namespace: %s" % (args[2], ns))
        sys.exit(0)
    if args[:1] == ["label"]:
        labels = "".join("    %s: %s\\n" % tuple(a.split("=", 1)) for a in args if "=" in a and not a.startswith("-"))
        sys.stdout.write(sys.stdin.read().replace("metadata:\\n", "metadata:\\n  labels:\\n" + labels, 1))
        sys.exit(0)
    if args[:1] in (["patch"], ["rollout"], ["delete"]):
        sys.exit(0)
    sys.exit(0)
''')

HELM = textwrap.dedent('''\
    #!/usr/bin/env python3
    import json, os, pathlib, sys
    state = pathlib.Path(os.environ["STUB_STATE"])
    with open(state / "calls.log", "a") as log:
        log.write("helm " + " ".join(sys.argv[1:]) + "\\n")
    if "status" in sys.argv:
        sys.exit(0 if os.environ.get("STUB_ISTIOD") == "1" else 1)
    if "get" in sys.argv and "values" in sys.argv:
        print(os.environ.get("STUB_VALUES", "{}"))
    if "upgrade" in sys.argv and "-" in sys.argv:
        (state / "helm-values.json").write_text(sys.stdin.read())
    sys.exit(0)
''')

FREE = textwrap.dedent('''\
    #!/usr/bin/env bash
    echo "              total        used        free      shared  buff/cache   available"
    echo "Mem:             30          10           5           1          15          ${STUB_AVAILABLE:-16}"
''')


class Stubbed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        bin_dir = self.dir / "bin"
        bin_dir.mkdir()
        for name, body in (("kubectl", KUBECTL), ("helm", HELM), ("free", FREE)):
            (bin_dir / name).write_text(body)
            (bin_dir / name).chmod(0o755)
        self.env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", STUB_STATE=str(self.dir),
                        OBS_CONTEXT="kind-kagent-lab",
                        STUB_NAMESPACES="default,kagent,kube-system,uk8s-observability,uk8s-gateway,uk8s-open",
                        STUB_ISOLATED=json.dumps({"uk8s-observability": ["Ingress", "Egress"],
                                                  "uk8s-gateway": ["Ingress", "Egress"]}),
                        STUB_GATEWAYS=json.dumps({"items": [
                            {"metadata": {"namespace": "uk8s-gateway", "name": "uk8s-replica-gateway"},
                             "spec": {"gatewayClassName": "agentgateway"}},
                            {"metadata": {"namespace": "uk8s-open", "name": "uk8s-open-gateway"},
                             "spec": {"gatewayClassName": "agentgateway"}},
                            {"metadata": {"namespace": "uk8s-open", "name": "uk8s-open-gateway-2"},
                             "spec": {"gatewayClassName": "agentgateway"}},
                            {"metadata": {"namespace": "agentgateway-system", "name": "ai-gateway"},
                             "spec": {"gatewayClassName": "agentgateway"}}]}),
                        STUB_ISTIOD="1")

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, name, **extra):
        env = dict(self.env, **extra)
        return subprocess.run(["bash", str(OBS / name)], env=env, capture_output=True, text=True, timeout=120)

    def calls(self):
        path = self.dir / "calls.log"
        return path.read_text().splitlines() if path.exists() else []

    def applied(self):
        path = self.dir / "applied.yaml"
        text = path.read_text() if path.exists() else ""
        return [doc for doc in re.split(r"^---\s*$", text, flags=re.M) if re.search(r"^kind:", doc, re.M)]


class UpTests(Stubbed):
    def test_refuses_a_context_that_is_not_kind(self):
        done = self.run_script("up.sh", OBS_CONTEXT="aks-work")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("not a kind context", done.stderr)
        self.assertFalse(any(" apply " in c or " delete " in c for c in self.calls()))

    def test_refuses_with_less_than_5_gib_free(self):
        done = self.run_script("up.sh", STUB_AVAILABLE="4")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("need 5 GiB", done.stderr)
        self.assertFalse(any(" apply " in c for c in self.calls()))

    def test_adds_only_labelled_objects_in_uk8s_namespaces(self):
        done = self.run_script("up.sh")
        self.assertEqual(done.returncode, 0, done.stderr)
        docs = self.applied()
        self.assertGreater(len(docs), 20)
        for doc in docs:
            self.assertIn("app.kubernetes.io/part-of: uk8s-observability-stack", doc)
            namespace = re.search(r"^  namespace: (\S+)", doc, re.M)
            if namespace:
                self.assertTrue(namespace.group(1).startswith("uk8s-"), doc)
                self.assertNotIn(namespace.group(1), PROTECTED)
        for call in self.calls():
            for ns in PROTECTED:
                self.assertNotIn(f"-n {ns} ", call + " ")

    def test_allow_policies_only_where_the_namespace_is_already_isolated(self):
        """The lab defect: uk8s-allow-otlp-export (Egress) in a namespace with no policy isolated every pod there."""
        self.assertEqual(self.run_script("up.sh").returncode, 0)
        policies = [(re.search(r"^  name: (\S+)", d, re.M).group(1), re.search(r"^  namespace: (\S+)", d, re.M).group(1))
                    for d in self.applied() if re.search(r"^kind: NetworkPolicy", d, re.M)]
        namespaces = {ns for _, ns in policies}
        self.assertIn("uk8s-gateway", namespaces)
        self.assertNotIn("uk8s-open", namespaces)
        telemetry = {re.search(r"^  namespace: (\S+)", d, re.M).group(1)
                     for d in self.applied() if re.search(r"^kind: Telemetry", d, re.M)}
        self.assertEqual(telemetry, {"uk8s-observability", "uk8s-gateway", "uk8s-open"})

    def test_namespace_policies_never_select_every_pod(self):
        for name in ("namespace-scrape.yaml", "namespace-otlp.yaml"):
            text = (OBS / "manifests" / name).read_text()
            self.assertNotIn("podSelector: {}", text, name)
            self.assertEqual(len(re.findall(r"^  podSelector:\n    matchLabels:", text, re.M)), 2, name)

    def test_gateway_tracing_only_on_uk8s_gateways(self):
        self.assertEqual(self.run_script("up.sh").returncode, 0)
        tracing = [d for d in self.applied() if re.search(r"^kind: AgentgatewayPolicy", d, re.M)]
        self.assertEqual(len(tracing), 3)
        grants = [d for d in self.applied() if re.search(r"^kind: ReferenceGrant", d, re.M)]
        self.assertEqual(len(grants), 1)
        self.assertEqual(re.findall(r"namespace: (\S+)\n", grants[0].split("from:")[1].split("to:")[0]), ["uk8s-gateway", "uk8s-open"])
        self.assertIn("name: uk8s-replica-gateway", tracing[0])
        self.assertIn("namespace: uk8s-gateway", tracing[0])
        self.assertFalse(any("agentgateway-system" in d for d in self.applied()))

    def test_images_are_pinned_by_digest_and_match_the_lock(self):
        self.assertEqual(self.run_script("up.sh").returncode, 0)
        images = set(re.findall(r"image: (\S+)", "".join(self.applied())))
        lock = json.loads((ROOT / "versions.lock.json").read_text())["components"]
        self.assertEqual(len(images), 3)
        for image in images:
            self.assertRegex(image, r":[^:@]+@sha256:[0-9a-f]{64}$")
        tags = {image.split("@")[0].rsplit(":", 1)[1].lstrip("v") for image in images}
        self.assertEqual(tags, {lock[c]["version"].lstrip("v") for c in ("prometheus", "otel-collector-contrib", "tempo")})

    def test_mesh_provider_keeps_other_values(self):
        values = json.dumps({"meshConfig": {"extensionProviders": [{"name": "other", "zipkin": {}}]}})
        self.assertEqual(self.run_script("up.sh", STUB_VALUES=values).returncode, 0)
        upgrade = [c for c in self.calls() if c.startswith("helm") and " upgrade " in c]
        self.assertEqual(len(upgrade), 1)
        self.assertIn("--reset-values -f -", upgrade[0])
        values = json.loads((self.dir / "helm-values.json").read_text())
        self.assertEqual([p["name"] for p in values["meshConfig"]["extensionProviders"]], ["other", "uk8s-otel"])

    def test_down_removes_only_the_mesh_provider(self):
        values = json.dumps({"revision": "1-31", "meshConfig": {"accessLogFile": "/dev/stdout", "extensionProviders": [
            {"name": "other", "zipkin": {}}, {"name": "uk8s-otel", "opentelemetry": {}}]}})
        self.assertEqual(self.run_script("down.sh", STUB_VALUES=values).returncode, 0)
        values = json.loads((self.dir / "helm-values.json").read_text())
        self.assertEqual(values["revision"], "1-31")
        self.assertEqual(values["meshConfig"]["accessLogFile"], "/dev/stdout")
        self.assertEqual([p["name"] for p in values["meshConfig"]["extensionProviders"]], ["other"])

    def test_stack_pods_are_in_the_mesh(self):
        for name in ("prometheus.yaml", "otel-collector.yaml", "tempo.yaml"):
            self.assertNotIn('sidecar.istio.io/inject: "false"', (OBS / "manifests" / name).read_text(), name)


class DownTests(Stubbed):
    def test_removes_only_labelled_objects_in_uk8s_namespaces(self):
        done = self.run_script("down.sh")
        self.assertEqual(done.returncode, 0, done.stderr)
        deletes = [c for c in self.calls() if " delete " in c]
        self.assertTrue(deletes)
        for call in deletes:
            self.assertIn(f"-l {OWNER}", call)
            namespace = re.search(r" -n (\S+) ", call)
            if namespace:
                self.assertTrue(namespace.group(1).startswith("uk8s-"), call)
            else:
                self.assertIn("clusterrolebindings,clusterroles", call)

    def test_unpatches_only_its_own_grafana_volumes(self):
        self.assertEqual(self.run_script("down.sh").returncode, 0)
        patch = [c for c in self.calls() if " patch deployment uk8s-grafana " in c]
        self.assertEqual(len(patch), 1)
        ops = json.loads(patch[0].split(" -p ", 1)[1])
        self.assertEqual(sorted(op["path"] for op in ops), [
            "/spec/template/spec/containers/0/volumeMounts/1", "/spec/template/spec/containers/0/volumeMounts/2",
            "/spec/template/spec/volumes/1", "/spec/template/spec/volumes/2"])
        self.assertEqual([op["path"] for op in ops][:2], ["/spec/template/spec/volumes/2", "/spec/template/spec/volumes/1"])


class TrafficTests(unittest.TestCase):
    def test_tokens_never_reach_argv_or_output(self):
        text = (OBS / "traffic.sh").read_text()
        self.assertIn("umask 077", text)
        self.assertIn("--config", text)
        self.assertNotRegex(text, r"-H ['\"]Authorization")
        self.assertIn('rm -rf -- "$work"', text)


class MeshDashboardTests(unittest.TestCase):
    def test_shape_and_datasource_variables(self):
        dashboard = json.loads((ROOT / "dashboards" / "grafana" / "mesh-agents.json").read_text())
        self.assertEqual((dashboard["uid"], dashboard["schemaVersion"]), ("uk8s-mesh-agents", 42))
        variables = {v["name"]: v["query"] for v in dashboard["templating"]["list"]}
        self.assertEqual(variables, {"datasource": "prometheus", "tempo": "tempo"})
        for panel in dashboard["panels"]:
            for target in panel["targets"]:
                self.assertIn(target["datasource"]["uid"], ("${datasource}", "${tempo}"), panel["title"])
        exprs = " ".join(t.get("expr", "") for p in dashboard["panels"] for t in p["targets"])
        for metric in ("istio_requests_total", "traces_span_metrics_calls_total", "pilot_xds",
                       "controller_runtime_reconcile_total"):
            self.assertIn(metric, exprs)


class LiveMapPlaceholderTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("live_map", ROOT / "tools" / "agent-map" / "live_map.py")
        self.live_map = importlib.util.module_from_spec(spec)
        sys.dont_write_bytecode = True
        spec.loader.exec_module(self.live_map)

    def test_a_placeholder_matches_one_concrete_live_value(self):
        self.assertEqual(self.live_map._set_diff("aud", ["<MODEL_ROUTE_AUDIENCE>"], ["uk8s-model-gateway"]), [])

    def test_a_placeholder_does_not_match_another_placeholder(self):
        self.assertEqual(self.live_map._set_diff("aud", ["<A>"], ["<B>"]),
                         ["aud: <A> declared, not live", "aud: <B> live, not declared"])

    def test_a_placeholder_covers_only_one_value(self):
        self.assertEqual(self.live_map._set_diff("aud", ["<A>"], ["x", "y"]), ["aud: y live, not declared"])

    def test_concrete_names_still_differ(self):
        self.assertEqual(self.live_map._set_diff("tool", ["a"], ["b"]),
                         ["tool: a declared, not live", "tool: b live, not declared"])


if __name__ == "__main__":
    unittest.main()
