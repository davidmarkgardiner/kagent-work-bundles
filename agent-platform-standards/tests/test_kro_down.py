"""Sol A8: scripts/kro/down.sh cleanup is ownership-scoped; full kro uninstall needs a verified disposable cluster
and an explicit confirmation. Offline, with stub kubectl and helm that only record calls."""

import os
import pathlib
import subprocess
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "kro" / "down.sh"

KUBECTL = textwrap.dedent('''\
    #!/usr/bin/env python3
    # Stub kubectl: instances come from $STUB_INSTANCES ("Kind:name:owner,..."; owner "-" means unlabelled); deletes
    # are recorded and remembered; $STUB_WAIT_FAIL makes namespace waits fail; $STUB_NO_CRDS hides kro's generated CRDs.
    import json, os, sys
    args = sys.argv[1:]
    with open(os.environ["STUB_LOG"], "a") as log:
        log.write("kubectl " + " ".join(args) + "\\n")
    a = args[2:]
    state = os.environ["STUB_LOG"] + ".deleted"
    deleted = open(state).read().split() if os.path.exists(state) else []
    inst = [tuple(x.split(":")) for x in os.environ.get("STUB_INSTANCES", "").split(",") if x]
    inst = [(k, n, o) for k, n, o in inst if k + "/" + n not in deleted]
    def kind_of(t):
        t = t.split(".")[0].lower().rstrip("s")
        return {"secureagent": "SecureAgent", "labplatform": "LabPlatform"}.get(t)
    def jp():
        return next((x for x in a if x.startswith("jsonpath=")), "") or (a[a.index("-o") + 1] if "-o" in a else "")
    if a[:1] == ["get"] and a[1:2] == ["nodes"]:
        print(os.environ.get("STUB_NODES", ""), end=""); sys.exit(0)
    if "get" in a and "configmap" in a:
        m = os.environ.get("STUB_MARKER", ""); print(m, end=""); sys.exit(0 if m else 1)
    if a[:2] == ["get", "crd"]:
        sys.exit(1 if os.environ.get("STUB_NO_CRDS") else 0)
    if a[:1] == ["get"] and a[1].startswith("resourcegraphdefinition"):
        print("uk8s-kro", end=""); sys.exit(0)
    if a[:1] == ["get"] and a[1] == "namespace":
        sel = a[a.index("-l") + 1]
        name = sel.split("kro.run/instance-name=")[1]
        print("namespace/" + os.environ.get("STUB_NS_OF_" + name.replace("-", "_"), name)); sys.exit(0)
    if a[:1] == ["get"] and kind_of(a[1]):
        k = kind_of(a[1])
        if "-l" in a:
            print(" ".join(n for kk, n, o in inst if kk == k and o == "uk8s-kro"), end="")
        elif len(a) > 2 and not a[2].startswith("-"):
            row = [o for kk, n, o in inst if kk == k and n == a[2]]
            if row:
                print(("x" if "-o" in a and a[a.index("-o") + 1] == "name" else (row[0] if row[0] != "-" else "")), end="")
        else:
            print(" ".join(n for kk, n, o in inst if kk == k), end="")
        sys.exit(0)
    if a[:1] == ["delete"] and kind_of(a[1]):
        open(state, "a").write(kind_of(a[1]) + "/" + a[2] + "\\n"); sys.exit(0)
    if a[:1] == ["wait"]:
        sys.exit(1 if os.environ.get("STUB_WAIT_FAIL") else 0)
    sys.exit(0)
''')
HELM = '#!/usr/bin/env bash\necho "helm $*" >> "$STUB_LOG"\n'


class DownTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.dir = pathlib.Path(holder.name)
        (self.dir / "bin").mkdir()
        for name, text in (("kubectl", KUBECTL), ("helm", HELM)):
            (self.dir / "bin" / name).write_text(text, encoding="utf-8")
            (self.dir / "bin" / name).chmod(0o755)
        self.log = self.dir / "calls.log"
        self.log.touch()

    def run_down(self, *args, context="kind-kagent-lab", nodes="kagent-lab-control-plane", marker="", env=None):
        settings = self.dir / "settings.env"
        settings.write_text(f"KRO_CONTEXT={context}\n", encoding="utf-8")
        env = {**os.environ, "KRO_SETTINGS": str(settings), "STUB_LOG": str(self.log), "STUB_NODES": nodes,
               "STUB_MARKER": marker, "PATH": f"{self.dir / 'bin'}{os.pathsep}{os.environ['PATH']}", **(env or {})}
        result = subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, env=env, timeout=30)
        return result, self.log.read_text()

    def test_all_is_refused_and_touches_nothing(self):
        result, calls = self.run_down("--all")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--all is refused", result.stderr)
        self.assertEqual(calls, "")

    def test_project_cleanup_keeps_kro(self):
        result, calls = self.run_down("--project", env={"STUB_NO_CRDS": "1"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("delete resourcegraphdefinition.kro.run uk8s-secure-agent", calls)
        self.assertIn("delete validatingadmissionpolicy uk8s-secure-agent-identity", calls)
        self.assertNotIn("helm", calls)
        self.assertNotIn("resourcegraphdefinitions.kro.run", calls)
        self.assertNotIn("namespace kro-system", calls)
        self.assertNotIn("delete crd", calls)

    # Sol A6, second review: only owned instances, CRDs only on a disposable uninstall, wait failures propagate.
    def test_project_cleanup_deletes_only_owned_instances_and_never_crds(self):
        result, calls = self.run_down("--project", env={
            "STUB_INSTANCES": "SecureAgent:uk8s-platform-hello:uk8s-kro,LabPlatform:uk8s-platform-lab:uk8s-kro"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("delete SecureAgent.kro.run uk8s-platform-hello", calls)
        self.assertIn("delete LabPlatform.kro.run uk8s-platform-lab", calls)
        self.assertIn("delete resourcegraphdefinition.kro.run uk8s-secure-agent", calls)
        self.assertNotIn("delete crd", calls)

    def test_unowned_instances_are_kept_with_the_rgds(self):
        result, calls = self.run_down("--project", env={
            "STUB_INSTANCES": "SecureAgent:uk8s-platform-hello:uk8s-kro,SecureAgent:uk8s-other-team:-,SecureAgent:billing:uk8s-kro"})
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("delete SecureAgent.kro.run uk8s-platform-hello", calls)
        self.assertNotIn("uk8s-other-team --ignore-not-found --wait", calls)
        self.assertNotIn("delete SecureAgent.kro.run billing", calls)
        self.assertIn("keeping SecureAgent uk8s-other-team: not owned", result.stderr)
        self.assertNotIn("delete resourcegraphdefinition", calls)
        self.assertNotIn("delete validatingadmissionpolicy", calls)
        self.assertNotIn("delete crd", calls)

    def test_named_instance_must_be_owned(self):
        result, calls = self.run_down("uk8s-other-team", env={"STUB_INSTANCES": "SecureAgent:uk8s-other-team:-"})
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("not owned by this project", result.stderr)
        self.assertNotIn("delete", calls)

    def test_namespace_wait_failure_propagates(self):
        result, calls = self.run_down("--project", env={
            "STUB_INSTANCES": "SecureAgent:uk8s-platform-hello:uk8s-kro", "STUB_WAIT_FAIL": "1"})
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("still present", result.stderr)
        self.assertNotIn("delete resourcegraphdefinition", calls)
        self.log.write_text("")
        result, calls = self.run_down("uk8s-platform-hello", env={
            "STUB_INSTANCES": "SecureAgent:uk8s-platform-hello:uk8s-kro", "STUB_NS_OF_uk8s_platform_hello": "kube-system"})
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("not uk8s-*", result.stderr)
        self.assertNotIn("delete SecureAgent.kro.run", calls)

    def test_uninstall_refused_without_confirmation_or_on_an_unmarked_cluster(self):
        for args, kwargs in [(("--uninstall-kro",), {}),
                             (("--uninstall-kro", "--confirm-disposable", "kagent-lab"), {}),
                             (("--uninstall-kro", "--confirm-disposable", "other"), {"marker": "other"}),
                             (("--uninstall-kro", "--confirm-disposable", "scratch"),
                              {"context": "kind-scratch", "nodes": "kagent-lab-control-plane", "marker": "scratch"})]:
            self.log.write_text("")
            with self.subTest(args=args, kwargs=kwargs):
                result, calls = self.run_down(*args, **kwargs)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertNotIn("delete", calls)
                self.assertNotIn("helm", calls)

    def test_uninstall_on_a_verified_disposable_cluster(self):
        result, calls = self.run_down("--uninstall-kro", "--confirm-disposable", "scratch", context="kind-scratch",
                                      nodes="scratch-control-plane scratch-worker", marker="scratch")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("helm uninstall kro --namespace kro-system --kube-context kind-scratch", calls)
        self.assertIn("delete crd secureagents.kro.run", calls)
        self.assertIn("delete crd resourcegraphdefinitions.kro.run", calls)
        self.assertTrue(all("--context kind-scratch" in line for line in calls.splitlines() if line.startswith("kubectl")))


if __name__ == "__main__":
    unittest.main()
