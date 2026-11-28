"""Offline tests for scripts/replica/up.sh and down.sh with stubbed kubectl, helm and free.

The stubs record every call and the manifests applied, so the tests check the guards
(memory, kind context, ownership) and that the scripts only add or remove the
replica's own namespaces. No cluster is contacted.
"""

import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPLICA = ROOT / "scripts" / "replica"
ALLOWED = {"istio-system", "uk8s-gateway", "uk8s-agents", "uk8s-observability", "uk8s-pki"}
PROTECTED = {"default", "kagent", "ate-system", "agentgateway-system", "podcertificate-controller-system",
             "local-path-storage", "kube-system"}

KUBECTL = textwrap.dedent('''\
    #!/usr/bin/env python3
    import base64, json, os, pathlib, sys
    state = pathlib.Path(os.environ["STUB_STATE"])
    args = sys.argv[1:]
    with open(state / "calls.log", "a") as log:
        log.write("kubectl " + " ".join(args) + "\\n")
    args = args[2:] if args[:1] == ["--context"] else args
    def read():
        return sys.stdin.read()
    owned = set(filter(None, os.environ.get("STUB_OWNED", "").split(",")))
    foreign = set(filter(None, os.environ.get("STUB_FOREIGN", "").split(",")))
    if args[:1] == ["get"] and args[1].startswith("--raw"):
        sys.exit(0)
    if args[:2] == ["get", "namespace"]:
        ns = args[2]
        if ns not in owned | foreign:
            sys.exit(1)
        if "-o" in args:
            print("uk8s-replica" if ns in owned else "", end="")
        sys.exit(0)
    if args[:2] == ["get", "nodes"]:
        print(os.environ.get("STUB_NODES", "replica-control-plane"))
        sys.exit(0)
    if args[:5] == ["-n", "kube-system", "get", "configmap", "uk8s-disposable-cluster"]:
        print(os.environ.get("STUB_MARKER", ""))
        sys.exit(0)
    if args[:2] == ["get", "gatewayclass"]:
        sys.exit(0)
    if args[:2] == ["get", "crd"]:
        print(json.dumps({"items": [{"metadata": {
            "name": "peerauthentications.security.istio.io",
            "annotations": {"meta.helm.sh/release-name": "istio-base",
                            "meta.helm.sh/release-namespace": "istio-system"},
        }}] if os.environ.get("STUB_ISTIO_CRD") else []}))
        sys.exit(0)
    tls_names = [a for a in args if a == "uk8s-lab-ca" or a.endswith("-tls")]
    if "secret" in args and tls_names and "--dry-run=client" not in args:
        import re
        store = state / "secrets" / tls_names[0]
        if "create" in args:
            store.mkdir(parents=True, exist_ok=True)
            for a in args:
                if a.startswith("--from-file="):
                    k, src = a.split("=", 2)[1:]
                    (store / k).write_bytes(pathlib.Path(src).read_bytes())
            sys.exit(0)
        if not store.exists():
            sys.exit(1)
        path = [a for a in args if a.startswith("jsonpath=")]
        key = re.search(r"data\\.(.+?)}", path[0]).group(1).replace("\\\\.", ".") if path else ""
        if key and (store / key).exists():
            print(base64.b64encode((store / key).read_bytes()).decode(), end="")
        sys.exit(0)
    if "secret" in args and "get" in args:
        key = state / "key.pem"
        if not key.exists():
            sys.exit(1)
        if "-o" in args:
            print(base64.b64encode(key.read_bytes()).decode(), end="")
        sys.exit(0)
    if args[:3] == ["-n", "uk8s-gateway", "create"] and "uk8s-jwt-issuer-signing" in args:
        src = [a for a in args if a.startswith("--from-file=")][0].split("=", 2)[2]
        (state / "key.pem").write_bytes(pathlib.Path(src).read_bytes())
        sys.exit(0)
    if args[:2] == ["create", "namespace"]:
        print("apiVersion: v1\\nkind: Namespace\\nmetadata:\\n  name: %s" % args[2])
        sys.exit(0)
    if "create" in args and "--dry-run=client" in args:
        print("apiVersion: v1\\nkind: ConfigMap\\nmetadata:\\n  name: %s\\n  namespace: %s" % (args[args.index("create") + 2], args[1]))
        sys.exit(0)
    if "create" in args:
        sys.exit(0)
    if args[:1] == ["label"]:
        sys.stdout.write(read())
        sys.exit(0)
    if args[:1] == ["apply"]:
        with open(state / "applied.yaml", "a") as out:
            out.write(read() + "\\n---\\n")
        sys.exit(0)
    if "agentgatewaypolicy" in args:
        conditions = [{"type": t, "status": "True", "observedGeneration": 1} for t in ("Accepted", "Attached")]
        print(json.dumps({"metadata": {"generation": 1}, "status": {"ancestors": [{"conditions": conditions}]}}))
        sys.exit(0)
    sys.exit(0)
''')

HELM = textwrap.dedent('''\
    #!/usr/bin/env bash
    echo "helm $*" >> "$STUB_STATE/calls.log"
    [[ " $* " == *" status "* ]] && exit "${STUB_HELM_STATUS:-1}"
    exit 0
''')

FREE = textwrap.dedent('''\
    #!/usr/bin/env bash
    echo "              total        used        free      shared  buff/cache   available"
    echo "Mem:             30          14           1           0          17   ${STUB_AVAILABLE_GIB}"
''')


def documents(text):
    """(kind, name, namespace) for each applied manifest document."""
    for doc in re.split(r"^---$", text, flags=re.M):
        kind = re.search(r"^kind: (\S+)", doc, flags=re.M)
        if not kind:
            continue
        meta = re.search(r"^metadata:\n((?:  .*\n?)+)", doc, flags=re.M)
        fields = dict(re.findall(r"^  (name|namespace): (\S+)", meta.group(1), flags=re.M)) if meta else {}
        yield kind.group(1), fields.get("name"), fields.get("namespace")


class ReplicaScripts(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        for name, body in (("kubectl", KUBECTL), ("helm", HELM), ("free", FREE)):
            path = bin_dir / name
            path.write_text(body)
            path.chmod(0o755)
        self.state = self.tmp / "state"
        self.state.mkdir()
        self.env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(self.tmp), "TMPDIR": str(self.tmp),
                    "STUB_STATE": str(self.state), "STUB_AVAILABLE_GIB": "15", "REPLICA_CONTEXT": "kind-replica"}

    def run_script(self, name, *args, **env):
        return subprocess.run(["bash", str(REPLICA / name), *args], env={**self.env, **env}, capture_output=True,
                              text=True, timeout=120)

    def calls(self):
        log = self.state / "calls.log"
        return log.read_text().splitlines() if log.exists() else []

    def applied(self):
        path = self.state / "applied.yaml"
        return path.read_text() if path.exists() else ""

    def test_up_adds_only_replica_namespaces(self):
        result = self.run_script("up.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.applied()
        docs = list(documents(text))
        self.assertTrue(docs)
        for kind, name, namespace in docs:
            if kind == "Namespace":
                self.assertIn(name, ALLOWED)
            else:
                self.assertIn(namespace, ALLOWED - {"istio-system"}, (kind, name))
        self.assertNotRegex(text, r"<[A-Z][A-Z0-9_]*>")
        self.assertNotIn("istio-injection", text)
        self.assertIn('"kty":"RSA"', text)
        self.assertFalse([c for c in self.calls() if " delete " in f" {c} "])
        # The lab CA lives only in the cluster: its key reached a Secret create call, never the applied manifests.
        self.assertTrue((self.state / "secrets" / "uk8s-lab-ca" / "ca.key").exists())
        self.assertNotIn("PRIVATE KEY", text)
        self.assertIn("name: https", text)
        self.assertIn("sectionName: https", text)

    def test_up_installs_the_pinned_istio(self):
        self.assertEqual(self.run_script("up.sh").returncode, 0)
        lock = json.loads((ROOT / "versions.lock.json").read_text())
        istio = lock["components"]["istio"]["version"]
        installs = [c for c in self.calls() if c.startswith("helm ") and "upgrade --install" in c]
        self.assertEqual(len(installs), 2)
        for call in installs:
            self.assertIn(f"--version {istio}", call)
            self.assertIn("--namespace istio-system", call)

    def test_up_refuses_low_memory(self):
        result = self.run_script("up.sh", STUB_AVAILABLE_GIB="5")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("GiB", result.stderr)
        self.assertFalse(self.applied())
        self.assertFalse([c for c in self.calls() if c.startswith("helm ")])

    def test_scripts_refuse_a_context_that_is_not_kind(self):
        for script in ("up.sh", "down.sh", "smoke.sh"):
            result = self.run_script(script, REPLICA_CONTEXT="work-cluster")
            self.assertNotEqual(result.returncode, 0, script)
            self.assertEqual(self.calls(), [], script)

    def test_up_refuses_a_namespace_it_did_not_create(self):
        result = self.run_script("up.sh", STUB_FOREIGN="uk8s-agents")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("uk8s-agents", result.stderr)
        self.assertFalse(self.applied())

    def test_down_removes_only_owned_namespaces(self):
        result = self.run_script("down.sh", STUB_OWNED=",".join(sorted(ALLOWED)), STUB_HELM_STATUS="0", STUB_ISTIO_CRD="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        deleted = [re.search(r" delete namespace (\S+)", c).group(1) for c in self.calls() if " delete namespace " in c]
        # uk8s-pki (the lab CA Secret) stays: the platform gateway's certificate is signed by that CA too.
        self.assertEqual(set(deleted), ALLOWED - {"uk8s-pki"})
        self.assertFalse(set(deleted) & PROTECTED)
        uninstalls = [c for c in self.calls() if " uninstall " in c]
        self.assertEqual(len(uninstalls), 2)
        self.assertIn("skipping Istio CRD deletion", result.stdout)
        self.assertFalse(any(" delete crd " in c for c in self.calls()))

    def test_down_deletes_crds_only_on_confirmed_disposable_cluster_with_owned_istio(self):
        cases = (
            ("replica", "replica-control-plane", "replica", "istio-system", "", 0, True),
            ("replica", "replica-control-plane", "replica", "", "", 0, False),
            ("replica", "replica-control-plane", "replica", "", "istio-system", 1, False),
            ("replica", "replica-control-plane", "", "istio-system", "", 2, False),
            ("replica", "foreign-control-plane", "replica", "istio-system", "", 2, False),
            ("foreign", "replica-control-plane", "replica", "istio-system", "", 2, False),
        )
        for cluster, nodes, marker, owned, foreign, code, deletes in cases:
            with self.subTest(cluster=cluster, nodes=nodes, marker=marker, owned=owned, foreign=foreign):
                (self.state / "calls.log").write_text("")
                result = self.run_script("down.sh", "--confirm-disposable", cluster, STUB_NODES=nodes,
                                         STUB_MARKER=marker, STUB_OWNED=owned, STUB_FOREIGN=foreign,
                                         STUB_ISTIO_CRD="1")
                self.assertEqual(result.returncode, code, result.stderr)
                calls = self.calls()
                self.assertEqual(any(" delete crd " in c for c in calls), deletes)
                if deletes:
                    crd = "kubectl --context kind-replica delete crd peerauthentications.security.istio.io"
                    ns = "kubectl --context kind-replica delete namespace istio-system --wait=true --timeout=300s"
                    self.assertLess(calls.index(crd), calls.index(ns))
                if code:
                    self.assertFalse(any(" delete " in c or " uninstall " in c for c in calls))

    def test_down_removes_nothing_when_a_namespace_is_foreign(self):
        result = self.run_script("down.sh", STUB_OWNED="uk8s-agents", STUB_FOREIGN="istio-system")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse([c for c in self.calls() if " delete " in c or " uninstall " in c])


if __name__ == "__main__":
    unittest.main()
