"""Offline tests for scripts/replica/mesh-check.sh with a stubbed kubectl (no cluster is contacted).

The stub serves namespace and pod lists from JSON files; the tests check that the script passes only when every
uk8s-* namespace carries uk8s.io/mesh=enabled, the inventory is not empty and holds every expected namespace, and every
running pod has a Ready mesh data plane (a sidecar holding istiod configuration, ambient redirection or agentgateway's
Istio integration); a pending pod, a not-Ready proxy or a sidecar without istiod configuration fails (Sol A5).
"""

import json
import os
import pathlib
import subprocess
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "replica" / "mesh-check.sh"

KUBECTL = textwrap.dedent('''\
    #!/usr/bin/env python3
    import os, pathlib, sys
    state = pathlib.Path(os.environ["STUB_STATE"])
    args = sys.argv[1:]
    with open(state / "calls.log", "a") as log:
        log.write(" ".join(args) + "\\n")
    assert args[:2] == ["--context", "kind-stub"], args
    if os.environ.get("STUB_FAIL"):
        sys.exit("forbidden")
    if args[2:] == ["get", "namespaces", "-o", "json"]:
        print((state / "namespaces.json").read_text())
    elif args[2:] == ["get", "pods", "--all-namespaces", "-o", "json"]:
        print((state / "pods.json").read_text())
    elif args[2:5] == ["-n", "istio-system", "get"] and "app=istiod" in args:
        print("istiod-1")
    elif args[2:] == ["-n", "istio-system", "exec", "istiod-1", "-c", "discovery", "--", "pilot-discovery", "request", "GET", "/debug/syncz"]:
        print((state / "syncz.json").read_text())
    else:
        sys.exit("unexpected: " + " ".join(args))
''')


def namespace(name, mesh=True):
    labels = {"kubernetes.io/metadata.name": name}
    if mesh:
        labels.update({"uk8s.io/mesh": "enabled", "istio.io/rev": "1-31"})
    return {"metadata": {"name": name, "labels": labels}}


def syncz_entry(ns, name, stale=False):
    v = "2026-11-28T00:00:00Z/1"
    return {"proxy": "%s.%s" % (name, ns), "proxy_type": "sidecar", "cluster_sent": v, "cluster_acked": "" if stale else v,
            "listener_sent": v, "listener_acked": v, "route_sent": v, "route_acked": v}


def pod(ns, name, containers=("app",), init=(), annotations=None, env=None, phase="Running", not_ready=(), sa=None):
    spec = {"containers": [{"name": c} for c in containers], "initContainers": [{"name": c} for c in init]}
    if env:
        spec["containers"][0]["env"] = env
    status = {"phase": phase,
              "containerStatuses": [{"name": c, "ready": phase == "Running" and c not in not_ready} for c in containers],
              "initContainerStatuses": [{"name": c, "ready": phase == "Running" and c not in not_ready} for c in init]}
    if sa:
        spec["serviceAccountName"] = sa
    return {"metadata": {"namespace": ns, "name": name, "annotations": annotations or {}}, "spec": spec,
            "status": status}


class MeshCheckTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.state = pathlib.Path(holder.name)
        stub = self.state / "bin" / "kubectl"
        stub.parent.mkdir()
        stub.write_text(KUBECTL, encoding="utf-8")
        stub.chmod(0o755)
        self.env = {**os.environ, "STUB_STATE": str(self.state),
                    "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}"}
        self.env.pop("REPLICA_CONTEXT", None)
        self.env.pop("MESH_CHECK_CONTEXT", None)

    def run_check(self, namespaces, pods, *args, extra_env=None, syncz=None):
        if syncz is None:  # istiod reports every sidecar pod synced unless a test says otherwise
            syncz = [syncz_entry(p["metadata"]["namespace"], p["metadata"]["name"]) for p in pods
                     if "istio-proxy" in [c["name"] for c in p["spec"]["containers"] + p["spec"]["initContainers"]]]
        (self.state / "syncz.json").write_text(json.dumps(syncz), encoding="utf-8")
        (self.state / "namespaces.json").write_text(json.dumps({"items": namespaces}), encoding="utf-8")
        (self.state / "pods.json").write_text(json.dumps({"items": pods}), encoding="utf-8")
        return subprocess.run(["bash", str(SCRIPT), *(args or ("kind-stub",))], capture_output=True, text=True,
                              env={**self.env, **(extra_env or {})}, timeout=30)

    def healthy(self):
        return ([namespace("uk8s-agents"), namespace("uk8s-gateway"), namespace("kagent", mesh=False)],
                [pod("uk8s-agents", "hello", init=("istio-proxy",), sa="uk8s-hello"),
                 pod("uk8s-agents", "legacy", containers=("app", "istio-proxy")),
                 pod("uk8s-gateway", "jwks", containers=("app", "istio-proxy")),
                 pod("uk8s-agents", "done", phase="Succeeded"),
                 pod("kagent", "controller")])

    def markers(self):
        return [pod("uk8s-gateway", "gw", containers=("agentgateway",), sa="uk8s-gw",
                    env=[{"name": "CA_ADDRESS", "value": "https://istiod-1-31.istio-system.svc:15012"}]),
                pod("uk8s-agents", "ambient", annotations={"ambient.istio.io/redirection": "enabled"})]

    def test_passes_when_every_uk8s_sidecar_is_synced_with_istiod(self):
        result = self.run_check(*self.healthy())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("mesh-check: PASS 3 running pods in 2 uk8s-* namespaces", result.stdout)
        self.assertNotIn("OFFENDER", result.stdout)
        self.assertIn("INVENTORY uk8s-agents/hello identity=uk8s-agents/uk8s-hello plane=sidecar ready=true VERIFIED sync=synced",
                      result.stdout)

    def test_marker_only_rows_are_unverified_never_pass(self):
        namespaces, pods = self.healthy()
        result = self.run_check(namespaces, pods + self.markers())
        self.assertEqual(result.returncode, 3, result.stdout)
        self.assertNotIn("mesh-check: PASS", result.stdout)
        self.assertIn("UNVERIFIED pod uk8s-gateway/gw: agentgateway-istio marker only", result.stdout)
        self.assertIn("UNVERIFIED pod uk8s-agents/ambient: ambient marker only", result.stdout)
        self.assertIn("mesh-check: UNVERIFIED 2 row(s)", result.stdout)

    def test_sidecar_needs_live_sync_not_readiness(self):
        namespaces, pods = self.healthy()
        result = self.run_check(namespaces, pods, syncz=[syncz_entry("uk8s-agents", "hello"),
                                                         syncz_entry("uk8s-agents", "legacy", stale=True)])
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("OFFENDER pod uk8s-agents/legacy: sidecar stale (sent != acked", result.stdout)
        self.assertIn("OFFENDER pod uk8s-gateway/jwks: sidecar not listed by istiod", result.stdout)
        result = self.run_check(namespaces, pods, syncz="not json")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("OFFENDER pod uk8s-agents/hello: sidecar not listed by istiod", result.stdout)

    def test_expected_identities(self):
        namespaces, pods = self.healthy()
        pods += self.markers()
        result = self.run_check(namespaces, pods, extra_env={"MESH_EXPECT_IDENTITIES": "uk8s-agents/uk8s-hello uk8s-gateway/default"})
        self.assertIn("IDENTITY uk8s-agents/uk8s-hello VERIFIED", result.stdout)
        self.assertIn("IDENTITY uk8s-gateway/default VERIFIED", result.stdout)
        result = self.run_check(namespaces, pods, extra_env={"MESH_EXPECT_IDENTITIES": "uk8s-gateway/uk8s-gw"})
        self.assertIn("UNVERIFIED expected identity uk8s-gateway/uk8s-gw: no pod with a verified data plane", result.stdout)
        self.assertEqual(result.returncode, 3, result.stdout)
        namespaces, pods = self.healthy()
        result = self.run_check(namespaces, pods, extra_env={"MESH_EXPECT_IDENTITIES": "uk8s-agents/uk8s-missing-agent"})
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("OFFENDER expected identity uk8s-agents/uk8s-missing-agent: no running pod", result.stdout)

    def test_fails_with_an_empty_inventory(self):
        result = self.run_check([namespace("uk8s-agents")], [pod("uk8s-agents", "done", phase="Succeeded")])
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("empty inventory", result.stdout)

    def test_fails_when_an_expected_namespace_has_no_running_pod(self):
        result = self.run_check(*self.healthy(), extra_env={"MESH_EXPECT_NAMESPACES": "uk8s-agents uk8s-tools"})
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("OFFENDER expected namespace uk8s-tools: no running pod", result.stdout)

    def test_fails_on_a_proxy_that_is_not_ready(self):
        namespaces, pods = self.healthy()
        pods += [pod("uk8s-agents", "starting", containers=("app", "istio-proxy"), not_ready=("istio-proxy",)),
                 pod("uk8s-gateway", "gw2", containers=("agentgateway",), not_ready=("agentgateway",),
                     env=[{"name": "CA_ADDRESS", "value": "https://istiod-1-31.istio-system.svc:15012"}])]
        result = self.run_check(namespaces, pods)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("OFFENDER pod uk8s-agents/starting: sidecar data plane not Ready", result.stdout)
        self.assertIn("OFFENDER pod uk8s-gateway/gw2: agentgateway-istio data plane not Ready", result.stdout)


    def test_fails_and_names_each_pod_without_a_data_plane(self):
        namespaces, pods = self.healthy()
        pods += [pod("uk8s-agents", "worker"), pod("uk8s-gateway", "jwks", phase="Pending"),
                 pod("uk8s-gateway", "fake-gw", env=[{"name": "CA_ADDRESS", "value": "https://evil.example:15012"}])]
        result = self.run_check(namespaces, pods)
        self.assertEqual(result.returncode, 1, result.stdout)
        for name in ("uk8s-agents/worker", "uk8s-gateway/fake-gw"):
            self.assertIn(f"OFFENDER pod {name}: no mesh data plane", result.stdout)
        self.assertIn("OFFENDER pod uk8s-gateway/jwks: pending, no running data plane", result.stdout)
        self.assertIn("mesh-check: FAIL 3 offender(s)", result.stdout)
        self.assertNotIn("kagent/controller", result.stdout)

    def test_fails_on_a_uk8s_namespace_not_labelled_for_the_mesh(self):
        namespaces, pods = self.healthy()
        namespaces.append(namespace("uk8s-new-agent", mesh=False))
        result = self.run_check(namespaces, pods)
        self.assertEqual(result.returncode, 1)
        self.assertIn("OFFENDER namespace uk8s-new-agent: not labelled uk8s.io/mesh=enabled", result.stdout)

    def test_fails_when_there_are_no_uk8s_namespaces(self):
        result = self.run_check([namespace("kagent", mesh=False)], [])
        self.assertEqual(result.returncode, 1)
        self.assertIn("no uk8s-* namespaces", result.stdout)

    def test_kubectl_errors_and_missing_context_exit_2(self):
        result = self.run_check(*self.healthy(), extra_env={"STUB_FAIL": "1"})
        self.assertEqual(result.returncode, 2)
        result = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, env=self.env, timeout=30)
        self.assertEqual(result.returncode, 2)

    def test_context_from_the_environment_and_read_only(self):
        result = self.run_check(*self.healthy(), "", extra_env={"REPLICA_CONTEXT": "kind-stub"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        calls = (self.state / "calls.log").read_text().splitlines()
        self.assertTrue(all(" get " in f" {line} " or line.endswith("pilot-discovery request GET /debug/syncz") for line in calls), calls)

    def test_wired_into_smoke_and_prove(self):
        for path in ("scripts/replica/smoke.sh", "scripts/kro/prove.sh"):
            text = (ROOT / path).read_text(encoding="utf-8")
            self.assertIn("mesh-check.sh", text, path)
            self.assertIn('check "mesh-check: listed uk8s-* inventory, expected namespaces and identities present', text, path)
            self.assertIn("MESH_EXPECT_NAMESPACES=", text, path)
            self.assertIn("MESH_EXPECT_IDENTITIES=", text, path)
            self.assertIn("UNVERIFIED", text, path)


if __name__ == "__main__":
    unittest.main()
