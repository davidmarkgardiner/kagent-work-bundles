"""Offline checks for the F3 lab-only stopgap (scripts/f3-stopgap, evidence/f3-stopgap.md, BACKLOG P1-18): the rendered
Substrate egress gateway config, the rule's meaning, apply and rollback, the optional rebuild step and the matrix decision."""

import importlib.util
import re
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "scripts/f3-stopgap"
BEFORE = ROOT / "evidence/f3-stopgap-before-configmap.yaml"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# By path under unique names: other tests import a different module called render.
render = _load("f3_stopgap_render", DIR / "render.py")
state = _load("f3_stopgap_state", DIR / "state.py")

_spec = importlib.util.spec_from_file_location("connectivity_run_f3", ROOT / "tests/connectivity/run.py")
sys.path.insert(0, str(ROOT / "tests/connectivity"))
matrix = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(matrix)

# Every runtime path the egress log has shown (kagent-fence caller map, f3-egress-path, this run).
RUNTIME = ["/kagent.runtime.v1.TaskStoreService/UpdateTask", "/kagent.runtime.v1.TaskStoreService/GetTask",
           "/kagent.runtime.v1.TaskStoreService/SettleTask", "/kagent.runtime.v1.TaskStoreService/CreateTask",
           "/kagent.runtime.v1.BootstrapService/GetBootstrapConfig"]


def admitted(port, method, path):
    """Python model of render.EXPR (kept in step with it by test_expression_is_the_modelled_rule)."""
    return port != 8083 or (method == "POST" and path.startswith("/kagent.runtime.v1.") and ".." not in path
                            and "%" not in path)


def before():
    doc = yaml.safe_load(BEFORE.read_text(encoding="utf-8"))
    assert doc["kind"] == "List" and len(doc["items"]) == 1, "recorded as kubectl prints it"
    return render.configmap(doc)


class Render(unittest.TestCase):
    def setUp(self):
        self.before = before()
        self.after = render.render(self.before)
        self.cfg = yaml.safe_load(self.after["data"]["config.yaml"])

    def test_before_is_substrate_helm_object_without_server_fields_or_secrets(self):
        md = self.before["metadata"]
        self.assertEqual((md["name"], md["namespace"]), ("atenet-egress-agentgateway-config", "ate-system"))
        self.assertEqual(md["labels"]["app.kubernetes.io/managed-by"], "Helm")
        for k in ("uid", "resourceVersion", "managedFields", "creationTimestamp"):
            self.assertNotIn(k, md)
        text = BEFORE.read_text(encoding="utf-8")
        self.assertNotIn("BEGIN", text)
        self.assertNotRegex(text, r"(?i)(password|token|secret)\s*:")

    def test_only_the_two_actor_routes_gain_the_rule(self):
        listeners = self.cfg["binds"][0]["listeners"]
        self.assertEqual([l["protocol"] for l in listeners], ["HTTPS", "HTTP", "TLS"])
        for l in listeners[:2]:
            (route,) = l["routes"]
            self.assertEqual(list(route["policies"]), ["authorization", "substrateEgress"])
            self.assertEqual(route["policies"]["authorization"], {"rules": [{"require": render.EXPR}]})
        self.assertNotIn("routes", listeners[2])
        self.assertEqual(self.cfg["frontendPolicies"], yaml.safe_load(self.before["data"]["config.yaml"])["frontendPolicies"])

    def test_text_insertion_only(self):
        a = self.before["data"]["config.yaml"]
        b = self.after["data"]["config.yaml"]
        added = [l for l in b.splitlines() if l not in a.splitlines()]
        self.assertEqual(len(b.splitlines()) - len(a.splitlines()), 10)
        self.assertEqual(len(set(added)), 5)
        self.assertEqual("\n".join(l for l in b.splitlines() if l not in added), "\n".join(a.splitlines()))
        self.assertEqual(self.after["metadata"], self.before["metadata"])

    def test_refuses_twice_and_wrong_object(self):
        with self.assertRaises(render.Refused):
            render.render(self.after)
        with self.assertRaises(render.Refused):
            render.render(dict(self.before, metadata={"name": "other"}))

    def test_expression_is_the_modelled_rule(self):
        self.assertEqual(render.EXPR, 'destination.port != 8083 || (request.method == "POST" && '
                         'request.path.startsWith("/kagent.runtime.v1.") && !request.path.contains("..") && '
                         '!request.path.contains("%"))')
        self.assertIn("require: '%s'" % render.EXPR, self.after["data"]["config.yaml"], "require fails closed")

    def test_rule_meaning(self):
        for p in RUNTIME:
            self.assertTrue(admitted(8083, "POST", p), p)
        for m, p in [("POST", "/agents/uk8s-hello/hello/"), ("GET", "/api/agents"), ("GET", "/health"),
                     ("GET", "/kagent.runtime.v1.TaskStoreService/GetTask"),
                     ("POST", "/kagent.runtime.v1.X/../../agents/a/b/"), ("POST", "/kagent.runtime.v1.X/%2e%2e/agents/a")]:
            self.assertFalse(admitted(8083, m, p), p)
        self.assertTrue(admitted(80, "POST", "/zai/v1/chat/completions"), "the model route is not on 8083")
        self.assertTrue(admitted(80, "POST", "/agents/a/b/"), "other destinations stay Substrate's decision")

    def test_state(self):
        b = self.before
        self.assertEqual(state.state({"data": b["data"]}, b), "before")
        self.assertEqual(state.state({"data": self.after["data"]}, b), "after")
        self.assertEqual(state.state({"data": {"config.yaml": "x"}}, b), "other")

    def test_cli(self):
        r = subprocess.run([sys.executable, str(DIR / "render.py"), "--check", str(BEFORE)], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = subprocess.run([sys.executable, str(DIR / "render.py"), str(BEFORE)], capture_output=True, text=True)
        self.assertEqual(yaml.safe_load(r.stdout), self.after)


class Scripts(unittest.TestCase):
    def text(self, name):
        return (DIR / name).read_text(encoding="utf-8")

    def test_lab_only_and_explicit_context(self):
        for name in ("apply.sh", "rollback.sh"):
            t = self.text(name)
            self.assertIn('[[ "$ctx" == kind-* ]] ||', t)
            self.assertIn('ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}', t)
            self.assertIn('K=(kubectl --context "$ctx" -n ate-system)', t)
            self.assertEqual(re.findall(r"^\s*kubectl ", t, re.M), [], "every kubectl call goes through K")
            code = "\n".join(l for l in t.splitlines() if not l.lstrip().startswith("#"))
            self.assertNotRegex(code, r"\b(rm|delete|bash -c|helm)\b")
            touched = set(re.findall(r'"\$\{K\[@\]\}" (\w+(?: \w+)?) ([\w/-]+)', t))
            for verb, obj in touched:
                self.assertIn(obj, ("atenet-egress-agentgateway-config", "-f", "deploy/atenet-egress"), (verb, obj))

    def test_apply_refuses_without_memory_or_before_state(self):
        t = self.text("apply.sh")
        self.assertIn("5 * 1024 * 1024", t)
        self.assertIn('state.py" "$BEFORE" before', t)
        self.assertIn('render.py" "$BEFORE" | "${K[@]}" replace -f -', t)

    def test_rollback_restores_exactly_before(self):
        t = self.text("rollback.sh")
        self.assertIn('"${K[@]}" replace -f "$BEFORE"', t)
        self.assertTrue(t.rstrip().splitlines()[-2].endswith('state.py" "$BEFORE" before'))

    def test_rejects_other_context(self):
        for name in ("apply.sh", "rollback.sh"):
            r = subprocess.run(["bash", str(DIR / name), "work-cluster"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, name)

    def test_optional_rebuild_step_off_by_default(self):
        t = (ROOT / "cluster/rebuild.sh").read_text(encoding="utf-8")
        steps = re.search(r"^STEPS=\((.*)\)$", t, re.M).group(1).split()
        self.assertEqual(steps[steps.index("smoke") + 1:], ["f3-stopgap", "http-hops", "lab-hardening2", "attack"])  # optional too
        self.assertIn('[[ "$s" == f3-stopgap && "${F3_STOPGAP:-0}" != 1 && "$only" != f3-stopgap && '
                      '"$from" != f3-stopgap ]] && continue', t)
        body = t[t.index("step_f3_stopgap() {"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('scripts/f3-stopgap/apply.sh" "$CTX"', body)
        self.assertIn("state.py", body)


class MatrixDecision(unittest.TestCase):
    def test_a2a_decisions(self):
        f = matrix.a2a_egress_decision
        self.assertEqual(f(200, ""), "served")
        self.assertEqual(f(403, "actor egress policy denied destination"), "egress-denied")
        self.assertEqual(f(403, "authorization failed"), "egress-path-denied")
        self.assertEqual(f(500, "authorization failed"), "http-500")
        self.assertEqual(f(404, ""), "http-404")
        # Chart path (STACK-12): the controller's own authentication refused the unauthenticated A2A call.
        self.assertEqual(f(401, ""), "controller-auth-refused")
        self.assertEqual(f(401, "upstream connect error"), "http-401")

    def test_a2a_cell_accepts_expected_refusals(self):
        t = (ROOT / "tests/connectivity/run.py").read_text(encoding="utf-8")
        self.assertIn('{"result": "refuse", "status": [403, 401], "decision": ["egress-denied", "egress-path-denied",', t)
        self.assertIn('"controller-auth-refused",', t)
        self.assertIn('"refused-403-no-egress-error"]},', t)


if __name__ == "__main__":
    unittest.main()
