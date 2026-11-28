"""Offline checks for kagent-fence: the additive kagent NetworkPolicies, their rollback, the optional rebuild step and the
live evidence packets (docs/CLUSTER.md, kagent-fence; evidence/kagent-fence.md)."""

import json
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "policies/network/kagent-fence.yaml"
ROLLBACK = ROOT / "scripts/kagent-fence/rollback.sh"
PROVE = ROOT / "scripts/kagent-fence/prove.py"
REBUILD = ROOT / "cluster/rebuild.sh"
NAMES = ["uk8s-kagent-fence-default-deny", "uk8s-kagent-fence-controller", "uk8s-kagent-fence-tools",
         "uk8s-kagent-fence-postgresql"]
CONTROLLER = {"app.kubernetes.io/name": "kagent", "app.kubernetes.io/component": "controller"}


def load_docs():
    return [d for d in yaml.safe_load_all(MANIFEST.read_text(encoding="utf-8")) if d]


def peers(doc):
    return [p for rule in doc["spec"].get("ingress", []) for p in rule.get("from", [])]


def ports(doc):
    return sorted(p["port"] for rule in doc["spec"].get("ingress", []) for p in rule.get("ports", []))


def peer_key(p):
    return (p["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"],
            tuple(sorted(p["podSelector"]["matchLabels"].items())))


class Manifest(unittest.TestCase):
    def setUp(self):
        self.docs = load_docs()
        self.by = {d["metadata"]["name"]: d for d in self.docs}

    def test_only_additive_ingress_policies_in_kagent(self):
        self.assertEqual([d["metadata"]["name"] for d in self.docs], NAMES)
        for d in self.docs:
            self.assertEqual(d["kind"], "NetworkPolicy")
            self.assertEqual(d["apiVersion"], "networking.k8s.io/v1")
            self.assertEqual(d["metadata"]["namespace"], "<KAGENT_NAMESPACE>", "filled from the cluster settings")
            self.assertEqual(d["spec"]["policyTypes"], ["Ingress"], "never Egress: kagent's own calls stay as they are")
            self.assertNotIn("egress", d["spec"])
            self.assertEqual(d["metadata"]["labels"]["app.kubernetes.io/part-of"], "uk8s-kagent-fence")
            self.assertNotIn("ipBlock", json.dumps(d), "SEC-006: peers by namespace and pod labels, no ipBlock")
            for p in peers(d):
                self.assertIn("namespaceSelector", p)
                self.assertTrue(p.get("podSelector", {}).get("matchLabels"), "every peer names its pods")
            self.assertTrue(d["spec"]["podSelector"].get("matchLabels"), "never a namespace-wide selector")

    def test_default_deny_spares_the_substrate_worker(self):
        d = self.by["uk8s-kagent-fence-default-deny"]
        self.assertEqual(d["spec"]["podSelector"], {"matchLabels": {"app.kubernetes.io/instance": "kagent"}})
        self.assertNotIn("ingress", d["spec"])

    def test_controller_callers(self):
        d = self.by["uk8s-kagent-fence-controller"]
        self.assertEqual(d["spec"]["podSelector"]["matchLabels"], CONTROLLER)
        self.assertEqual(ports(d), [8083])
        ui = {"app.kubernetes.io/name": "kagent", "app.kubernetes.io/component": "ui"}
        self.assertEqual(sorted(peer_key(p) for p in peers(d)), sorted([
            ("uk8s-platform-gateway", (("app.kubernetes.io/name", "uk8s-platform-gateway"),)),
            ("ate-system", (("app", "atenet-egress"),)),
            ("kagent", tuple(sorted(ui.items()))),
            ("kagent", tuple(sorted(CONTROLLER.items()))),
        ]))

    def test_tools_only_from_the_controller(self):
        d = self.by["uk8s-kagent-fence-tools"]
        self.assertEqual(ports(d), [8084], "the metrics port 8085 admits nobody")
        self.assertEqual([peer_key(p) for p in peers(d)], [("kagent", tuple(sorted(CONTROLLER.items())))])

    def test_postgres_only_from_controller_and_substrate_api(self):
        d = self.by["uk8s-kagent-fence-postgresql"]
        self.assertEqual(ports(d), [5432])
        self.assertEqual(sorted(peer_key(p) for p in peers(d)), sorted([
            ("kagent", tuple(sorted(CONTROLLER.items()))), ("ate-system", (("app", "ate-api-server"),))]))

    def test_ui_admits_nobody(self):
        for d in self.docs:
            if peers(d):
                self.assertNotEqual(d["spec"]["podSelector"]["matchLabels"].get("app.kubernetes.io/component"), "ui")


class Rollback(unittest.TestCase):
    def test_deletes_exactly_the_added_policies_by_name(self):
        body = ROLLBACK.read_text(encoding="utf-8").split("set -euo pipefail", 1)[1]
        deletes = re.findall(r'^kubectl --context "\$ctx" -n kagent delete networkpolicy (\S+) --ignore-not-found$', body, re.M)
        self.assertEqual(sorted(deletes), sorted(NAMES))
        self.assertEqual(len(re.findall(r"\bdelete\b", body)), len(NAMES))
        for bad in ("rm ", "bash -c", "sh -c", "substrate-kagent-default", "--all", " -l "):
            self.assertNotIn(bad, body)
        self.assertIn('[[ "$ctx" == kind-* ]]', body)


class RebuildStep(unittest.TestCase):
    def test_optional_and_off_by_default(self):
        text = REBUILD.read_text(encoding="utf-8")
        steps = re.search(r"^STEPS=\((.*)\)$", text, re.M).group(1).split()
        self.assertEqual(steps[steps.index("tools") + 1], "kagent-fence")
        self.assertEqual(steps[steps.index("kagent-fence") + 1], "smoke")
        # Off by default on the legacy path; on by default on the chart path (chart hardening, STACK-15,
        # tests/test_chart_hardening.py covers the planner on both paths).
        self.assertIn('[[ "$s" == kagent-fence && "${KAGENT_FENCE:-$([[ "$REBUILD_PATH" == chart ]] && echo 1 || echo 0)}" != 1 '
                      '&& "$only" != kagent-fence && "$from" != kagent-fence ]] && continue', text)
        body = text.split("step_kagent_fence() {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn('render "$manifest" | "${K[@]}" apply -f -', body)
        self.assertIn("scripts/kagent-fence/prove.py", body)
        self.assertIn('--context "$CTX"', body)
        self.assertNotIn("delete", body)


class ProveScript(unittest.TestCase):
    def test_guards_and_cleanup(self):
        text = PROVE.read_text(encoding="utf-8")
        self.assertIn('startswith("kind-")', text)
        self.assertIn("free_gib() < 5", text)
        self.assertIn('["kubectl", "--context", ctx]', text)
        self.assertIn('"delete", "networkpolicy", OPEN_POLICY', text)
        self.assertNotIn("Authorization", text, "the probes model callers holding no token")


class Evidence(unittest.TestCase):
    IP = re.compile(r"\b10\.(?:96|244)\.\d+\.\d+\b")

    def test_packets(self):
        for phase, want in (("before", "reach"), ("after", "drop")):
            path = ROOT / ("evidence/kagent-fence-probe-%s.json" % phase)
            text = path.read_text(encoding="utf-8")
            packet = json.loads(text)
            self.assertEqual(packet["result"], "PASS", phase)
            self.assertFalse(self.IP.search(text), "no cluster IP addresses")
            main = [c for c in packet["cells"] if not c["id"].endswith(("-control-opened", "-reclosed"))]
            self.assertEqual(len(main), 7)
            self.assertTrue(all(c["expected"] == want and c["met"] for c in main))
            if phase == "after":
                controls = [c for c in packet["cells"] if c["id"].endswith("-control-opened")]
                self.assertEqual(len(controls), 7)
                self.assertTrue(all(c["met"] for c in controls), "a drop counts only with a matched positive control")
                self.assertEqual(packet["host"]["port-forward-ui"]["status"], 200)
                self.assertEqual(packet["host"]["ui-to-controller"]["status"], 200)
                self.assertEqual(sorted(p for p in packet["kagent_policies"] if p.startswith("uk8s-kagent-fence-")),
                                 sorted(NAMES))

    def test_before_state_recorded_and_redacted(self):
        text = (ROOT / "evidence/kagent-fence-before-netpol.yaml").read_text(encoding="utf-8")
        self.assertIn("substrate-kagent-default", text)
        self.assertNotIn("kagent-fence-", text.split("\n", 2)[2])
        self.assertNotRegex(text, r"(?m)^\s+uid:")


class ConnectivityRunnerFixes(unittest.TestCase):
    """Two runner defects the fence exposed (kagent-fence run, 2026-11-28): the in-cluster source control was the
    kagent controller's /healthz, reachable only because of finding F1; and the actor and function phases reused the
    front door's five-minute caller tokens, so the last function cell got 401 ExpiredSignature on a long run."""

    RUN = ROOT / "tests/connectivity/run.py"
    PROBES = ROOT / "tests/connectivity/probes.yaml"

    def test_source_control_is_the_probe_namespace_echo_server(self):
        text = self.RUN.read_text(encoding="utf-8")
        line = next(l for l in text.splitlines() if '"IC-%s-source-control"' in l)
        nxt = text.splitlines()[text.splitlines().index(line) + 1]
        self.assertIn("echo", nxt)
        self.assertNotIn("kc +", nxt, "the source control must not depend on the kagent controller being open")
        docs = [d for d in yaml.safe_load_all(self.PROBES.read_text(encoding="utf-8")) if d]
        echo = [d for d in docs if d["metadata"]["name"] == "uk8s-conn-echo"]
        self.assertEqual(sorted(d["kind"] for d in echo), ["Pod", "Service"])
        pod = next(d for d in echo if d["kind"] == "Pod")
        self.assertEqual(pod["metadata"]["labels"]["sidecar.istio.io/inject"], "false")
        self.assertTrue(pod["spec"]["containers"][0]["securityContext"]["readOnlyRootFilesystem"])

    def test_later_phases_mint_fresh_tokens(self):
        text = self.RUN.read_text(encoding="utf-8")
        self.assertIn("egress = actor(L, M, inv, fresh_tokens(L, inv))", text)
        self.assertIn("function_proof.run(L, M, inv, fresh_tokens(L, inv))", text)


if __name__ == "__main__":
    unittest.main()
