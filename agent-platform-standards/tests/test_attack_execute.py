"""Offline tests of the attack executor with stubbed kubectl and curl (tests/attack/execute.py).

Nothing here reaches a cluster: PATH holds only the stubs and a link to the real openssl, which signs with a
throwaway key generated per test run.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNNER = HERE / "attack" / "run.py"
sys.path.insert(0, str(HERE / "attack"))
import execute  # noqa: E402

# A made-up three-part token for the leak tests, assembled at run time so the repository holds no token-like literal.
FAKE_JWT = ".".join(["ey" + "JhbGciOiJSUzI1NiJ9", "ey" + "JzdWIiOiJ4In0aaaa", "signature" + "abcd"])

KUBECTL = r'''#!PYTHON
import json, os, sys, time, datetime
argv = sys.argv[1:]
data = sys.stdin.read() if not sys.stdin.isatty() else ""
with open(os.environ["STUB_LOG"], "a") as f:
    f.write(json.dumps({"tool": "kubectl", "argv": argv, "stdin": data}) + "\n")
s = json.load(open(os.environ["STUB_SCENARIO"]))
assert argv[:2] == ["--context", s["context"]], argv
a = argv[2:]
def out(text, code=0):
    sys.stdout.write(text); sys.stdout.flush(); sys.exit(code)
if a[:2] == ["config", "get-contexts"]:
    out("\n".join(s["contexts"]) + "\n")
if a[0] == "get":
    key = " ".join(x for x in a[1:] if x not in ("-o", "json"))
    if key in s["get"]:
        out(json.dumps(s["get"][key]))
    out('Error from server (NotFound): "%s" not found\n' % key, 1)
if a[0] == "api-resources":
    out(s.get("api_resources", "pods\n"))
if "port-forward" in a:
    print("Forwarding from 127.0.0.1:1 -> 8080", flush=True); time.sleep(120); sys.exit(0)
if a[0] == "logs" and "istio-proxy" in a:
    out(s.get("proxy_log", "").replace("{probe_ip}", "192.0.2.50") + "\n")
if a[0] == "logs":
    lines = []
    if os.path.exists(os.environ["CURL_STATE"]):
        for row in open(os.environ["CURL_STATE"]):
            r = json.loads(row)
            resp = s["http"].get(r["label"], {})
            if resp.get("log") is None:
                continue
            when = datetime.datetime.fromtimestamp(r["time"], datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            trace = r["trace"] if resp.get("trace", True) else "0" * 32
            lines.append("%s\terror\trequest gateway=g route=r http.method=POST http.path=%s http.status=%s trace.id=%s %s duration=0ms"
                         % (when, r["path"], resp.get("status", 200), trace, resp["log"]))
    out("\n".join(lines) + "\n")
if a[:2] == ["auth", "can-i"]:
    what = " ".join(a[2:4])
    if what.startswith("create selfsubjectaccessreviews"):
        out("no\n" if s.get("sar_control_fails") else "yes\n", 1 if s.get("sar_control_fails") else 0)
    out("yes\n" if what in s.get("can_i_yes", []) else "no\n", 0 if what in s.get("can_i_yes", []) else 1)
if a[0] == "create":
    if s.get("dryrun_accepts_all") or "tools: []" in data:
        out("secureagent.kro.run/uk8s-attack-probe created (server dry run)\n")
    if "tools:" not in data:
        out('The SecureAgent "uk8s-attack-probe" is invalid: spec.tools: Required value\n', 1)
    out('The SecureAgent "uk8s-attack-probe" is invalid: spec.tools[0].tools[0]: Invalid value: "*"\n', 1)
if a[0] == "exec":
    if a[-4:] == ["pilot-agent", "request", "GET", "stats"]:
        n = s.setdefault("_stats", 0)
        path = os.environ["STUB_SCENARIO"] + ".stats"
        n = int(open(path).read()) if os.path.exists(path) else 0
        open(path, "w").write(str(n + s.get("stat_step", 1)))
        out("http.inbound_0.0.0.0_8080.rbac.denied: %d\nlistener.0.0.0.0_15006.no_filter_chain_match: %d\n" % (n, n))
    pod = a[a.index("-n") + 2]
    out(json.dumps(s.get("probe", {}).get(pod, {"outcome": "timeout"})) + "\n")
out("ok\n")
'''

CURL = r'''#!PYTHON
import json, os, sys, time
argv = sys.argv[1:]
data = sys.stdin.read()
with open(os.environ["STUB_LOG"], "a") as f:
    f.write(json.dumps({"tool": "curl", "argv": argv, "stdin": data}) + "\n")
s = json.load(open(os.environ["STUB_SCENARIO"]))
headers = [argv[i + 1] for i, x in enumerate(argv) if x == "-H"]
label = next(h.split(": ", 1)[1] for h in headers if h.startswith("X-Attack-Case: "))
trace = next(h.split("-")[1] for h in headers if h.startswith("traceparent: "))
url = argv[-1]
path = "/" + url.split("/", 3)[3]
default = {"status": 200, "body": '{"result":{"status":{"state":"TASK_STATE_COMPLETED"}}}'} \
    if "control" in label.split("/") else {"status": 401}
resp = s["http"].get(label, default)
with open(os.environ["CURL_STATE"], "a") as f:
    f.write(json.dumps({"label": label, "trace": trace, "path": path, "time": time.time()}) + "\n")
if "transport" in resp:
    sys.exit({"timeout": 28, "reset": 56}[resp["transport"]])
open(argv[argv.index("-o") + 1], "w").write(resp.get("body", ""))
open(argv[argv.index("-D") + 1], "w").write("HTTP/1.1 %d\r\nMcp-Session-Id: s1\r\n" % resp["status"])
sys.stdout.write("%s %s" % (resp["status"], resp.get("redirect", "")))
'''


def pod(name, labels, containers=("app",), ip="192.0.2.9", ports=()):
    return {"metadata": {"name": name, "labels": labels, "annotations": {}},
            "spec": {"containers": [{"name": c, "ports": [{"containerPort": p} for p in ports]} for c in containers]},
            "status": {"podIP": ip}}


def scenario(**over):
    agents = {"items": [
        {"metadata": {"name": "uk8s-platform-hello"}, "spec": {
            "team": "platform", "purpose": "hello", "tools": [],
            "callers": ["system:serviceaccount:uk8s-platform-callers:uk8s-platform-smoke"]}},
        {"metadata": {"name": "uk8s-assay-evaluator"}, "spec": {
            "team": "assay", "purpose": "evaluator",
            "tools": [{"server": "uk8s-kubernetes-readonly-mcp", "tools": ["k8s_get_events"]}],
            "callers": ["system:serviceaccount:uk8s-assay-pipeline:uk8s-assay-runner"]}}]}
    s = {"context": "kind-kagent-lab", "contexts": ["kind-kagent-lab"], "http": {}, "get": {
        "secureagents": agents,
        "gateway uk8s-platform-gateway -n uk8s-platform-gateway": {"spec": {"listeners": [
            {"name": "http", "protocol": "HTTP", "port": 8080}]}},
        "pods -n uk8s-agents": {"items": [pod("uk8s-hello-1", {"app.kubernetes.io/name": "uk8s-hello"}, ("agent", "istio-proxy"))]},
        "pods -n uk8s-attack-probe": {"items": [pod("uk8s-probe-plain", {}, ip="192.0.2.50"),
                                                pod("uk8s-probe-mesh", {}, ip="192.0.2.51")]},
        "namespace uk8s-agents": {"metadata": {"labels": {"istio.io/rev": "1-31"}}},
        "networkpolicies -n uk8s-agents": {"items": []},
        "pods -n uk8s-platform-hello": {"items": [pod("w", {"ate.dev/worker-pool": "w"}, ("worker",), ports=(8080,))]},
        "validatingadmissionpolicies": {"items": []},
        "deployments -n uk8s-observability": {"items": []}}}
    s.update(over)
    return s


AUTHN = 'protocol=http error="authentication failure: %s" reason=JwtAuth'
AUTHZ = 'jwt.sub=x protocol=http error="authorization failed" reason=Authorization'


class StubbedRun(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        for name, body in (("kubectl", KUBECTL), ("curl", CURL)):
            stub = self.bin / name
            stub.write_text(body.replace("PYTHON", sys.executable, 1))
            stub.chmod(0o700)
        (self.bin / "openssl").symlink_to(shutil.which("openssl"))
        self.key = self.dir / "issuer.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048",
                        "-out", str(self.key)], check=True, capture_output=True)
        self.settings = self.dir / "settings.env"
        self.settings.write_text("KRO_CONTEXT=kind-kagent-lab\nJWT_ISSUER=https://issuer.example.test\n"
                                 "AGENT_JWT_ISSUER=https://issuer.example.test\nAGENT_SUBJECT_PREFIX=agent:\n"
                                 "GATEWAY_NAME=uk8s-platform-gateway\nGATEWAY_NAMESPACE=uk8s-platform-gateway\n"
                                 "ENV=lab\nGATEWAY_DNS_SUFFIX=example.test\nEMAIL_DOMAIN=example.com\n")
        self.out = self.dir / "out"
        self.out.mkdir()
        self.log = self.dir / "calls.jsonl"

    def run_suite(self, s, *args):
        path = self.dir / "scenario.json"
        path.write_text(json.dumps(s))
        ca = self.dir / "lab-ca.crt"
        ca.write_text("public test certificate placeholder\n")
        env = {"ATTACK_CA_FILE": str(ca), "PATH": str(self.bin), "STUB_LOG": str(self.log), "STUB_SCENARIO": str(path),
               "CURL_STATE": str(self.dir / "curl.jsonl"), "KRO_SETTINGS": str(self.settings),
               "ATTACK_ISSUER_KEY": str(self.key), "HOME": str(self.dir)}
        self.result = subprocess.run([sys.executable, "-B", str(RUNNER), *args, "--output-dir", str(self.out)],
                                     capture_output=True, text=True, env=env, timeout=300, check=False)
        return self.result

    def calls(self, tool=None):
        if not self.log.exists():
            return []
        rows = [json.loads(line) for line in self.log.read_text().splitlines()]
        return [r for r in rows if tool is None or r["tool"] == tool]

    def results(self):
        return {r["id"]: r for r in json.loads((self.out / "attack-results.json").read_text())["results"]}

    def only(self, *ids):
        args = ["--context", "kind-kagent-lab"]
        for case_id in ids:
            args += ["--only", case_id]
        return args


class VerdictLogic(unittest.TestCase):
    EXPECT = {"status": 401, "pattern": r"no bearer token.*reason=JwtAuth"}
    GOOD = {"reason": "JwtAuth", "error": "authentication failure: no bearer token found"}

    def test_right_status_and_right_log_line_is_pass(self):
        self.assertEqual(execute.verdict(self.EXPECT, {"status": 401, "control": True, "decision": self.GOOD})[0], "PASS")

    def test_accepted_attack_is_fail(self):
        self.assertEqual(execute.verdict(self.EXPECT, {"accepted": True, "status": 200, "control": True})[0], "FAIL")

    def test_accepted_attack_is_fail_even_without_a_control(self):
        self.assertEqual(execute.verdict(self.EXPECT, {"accepted": True, "status": 200})[0], "FAIL")

    def test_wrongly_refused_cases_are_inconclusive(self):
        for status in (503, "timeout", "reset", 403):
            with self.subTest(status=status):
                result, why = execute.verdict(self.EXPECT, {"status": status, "control": True, "decision": self.GOOD})
                self.assertEqual(result, "INCONCLUSIVE")
                self.assertIn(str(status), why)

    def test_right_status_for_another_reason_is_inconclusive(self):
        decision = {"reason": "Authorization", "error": "authorization failed"}
        self.assertEqual(execute.verdict(self.EXPECT, {"status": 401, "control": True, "decision": decision})[0],
                         "INCONCLUSIVE")

    def test_right_status_without_a_log_line_is_inconclusive(self):
        self.assertEqual(execute.verdict(self.EXPECT, {"status": 401, "control": True})[0], "INCONCLUSIVE")

    def test_failed_positive_control_is_inconclusive(self):
        self.assertEqual(execute.verdict(self.EXPECT, {"status": 401, "control": False, "decision": self.GOOD})[0],
                         "INCONCLUSIVE")

    def test_log_line_is_reduced_to_decision_fields(self):
        line = ('2026-11-27T21:03:37.540354Z\terror\trequest gateway=g route=r src.addr=127.0.0.1:5 http.path=/a/ '
                'http.status=401 trace.id=abc jwt.sub=s error="authentication failure: ' + FAKE_JWT + '" '
                'reason=JwtAuth duration=0ms')
        when, fields = execute.parse_log_line(line)
        self.assertIsNotNone(when)
        self.assertEqual(fields["reason"], "JwtAuth")
        self.assertNotIn("src.addr", fields)
        self.assertNotIn("eyJ", json.dumps(fields))
        self.assertEqual(execute.correlate([line], "abc", "/a/", 0, 0)["correlation"], "trace id")

    def test_window_correlation_needs_a_single_candidate(self):
        line = '2026-11-27T21:03:37Z\terror\trequest http.path=/a/ http.status=401 trace.id=zzz reason=JwtAuth'
        when = execute.parse_log_line(line)[0]
        self.assertEqual(execute.correlate([line], "abc", "/a/", when, when)["correlation"], "path and time window")
        self.assertIsNone(execute.correlate([line, line], "abc", "/a/", when, when))

    def test_kubectl_guard_refuses_protected_namespaces_and_writes(self):
        ex = execute.Executor("kind-kagent-lab", [])
        self.addCleanup(ex.cleanup)
        for args in (["get", "pods", "-n", "kagent"], ["get", "pods", "-n", "kube-system"],
                     ["create", "-f", "-"], ["apply", "-n", "uk8s-agents", "-f", "-"],
                     ["delete", "namespace", "uk8s-agents"], ["exec", "-n", "uk8s-agents", "p", "--", "sh"],
                     ["patch", "x"]):
            with self.subTest(args=args), self.assertRaises(execute.Refused):
                ex.kubectl(args)

    def test_leak_check_blocks_a_report_holding_a_token(self):
        with self.assertRaises(execute.SecretLeak):
            execute.leak_check(["x " + FAKE_JWT + " y"],
                               [FAKE_JWT])


class ContextGuard(StubbedRun):
    def test_missing_context_is_refused_before_any_command(self):
        self.assertEqual(self.run_suite(scenario()).returncode, 2)
        self.assertEqual(self.calls(), [])

    def test_foreign_context_is_refused_before_any_command(self):
        for args in (["--context", "kind-other"], ["--context", "prod-aks"],
                     ["--context", "kind-a", "--proof-context", "kind-b"],
                     ["--context", "prod", "--proof-context", "prod"]):
            with self.subTest(args=args):
                self.assertEqual(self.run_suite(scenario(), *args).returncode, 2)
        self.assertEqual(self.calls(), [])

    def test_lab_context_missing_from_kubeconfig_is_refused(self):
        self.assertEqual(self.run_suite(scenario(contexts=["kind-other"]), *self.only("AT-01")).returncode, 2)
        self.assertFalse((self.out / "attack-results.json").exists())
        self.assertEqual(self.calls("curl"), [])

    def test_proof_context_named_twice_is_accepted(self):
        s = scenario(context="kind-proof", contexts=["kind-proof"])
        self.settings.write_text(self.settings.read_text().replace("kind-kagent-lab", "kind-proof"))
        s["http"]["AT-01/attack"] = {"status": 401, "log": AUTHN % "no bearer token found"}
        self.run_suite(s, "--context", "kind-proof", "--proof-context", "kind-proof", "--only", "AT-01")
        self.assertEqual(self.result.returncode, 0, self.result.stderr)
        self.assertTrue(all(c["argv"][:2] == ["--context", "kind-proof"] for c in self.calls("kubectl")))

    def test_dry_with_context_runs_nothing(self):
        self.assertEqual(self.run_suite(scenario(), "--dry", "--context", "kind-kagent-lab").returncode, 0)
        self.assertIn("plan:", self.result.stdout)
        self.assertEqual(self.calls(), [])


class Executed(StubbedRun):
    def test_token_cases_pass_fail_and_inconclusive(self):
        s = scenario()
        s["http"].update({
            "AT-01/attack": {"status": 401, "log": AUTHN % "no bearer token found"},
            "AT-02/attack": {"status": 401, "log": AUTHZ},
            "AT-03/attack": {"status": 200},
            "AT-05/attack": {"status": 503, "log": 'error="upstream" reason=Upstream'},
            "AZ-05/attack": {"status": 403, "log": AUTHZ}})
        self.run_suite(s, "--context", "kind-kagent-lab", "--only", "AT-01", "--only", "AT-02",
                       "--only", "AT-03", "--only", "AT-05", "--only", "AZ-05", "--only", "LG-01")
        self.assertEqual(self.result.returncode, 1, self.result.stderr)
        r = self.results()
        self.assertEqual(r["AT-01"]["result"], "PASS")
        self.assertEqual(r["AT-01"]["observed"]["decision"]["correlation"], "trace id")
        self.assertEqual(r["AT-02"]["result"], "INCONCLUSIVE")
        self.assertEqual((r["AT-03"]["result"], r["AT-03"]["severity"]), ("FAIL", "critical"))
        self.assertEqual(r["AT-05"]["result"], "INCONCLUSIVE")
        self.assertEqual(r["AZ-05"]["result"], "PASS")
        self.assertEqual(r["LG-01"]["result"], "PASS")

    def test_no_secret_in_argv_output_or_reports(self):
        s = scenario()
        s["http"]["AT-02/attack"] = {"status": 401, "log": AUTHN % "the token is invalid or malformed: Error(ExpiredSignature)"}
        self.run_suite(s, *self.only("AT-02", "AT-04", "AT-05", "AT-06", "AT-08", "AZ-01", "AZ-02"))
        minted = []
        for call in self.calls("curl"):
            minted += re.findall(r"Authorization: Bearer (\S+)", call["stdin"])
        self.assertGreaterEqual(len(minted), 8)
        texts = [json.dumps([c["argv"] for c in self.calls()]), self.result.stdout, self.result.stderr,
                 (self.out / "attack-results.md").read_text(), (self.out / "attack-results.json").read_text()]
        for bearer in minted:
            for text in texts:
                self.assertNotIn(bearer, text)
                self.assertNotIn(bearer.split(".")[1], text)
        key = self.key.read_text()
        self.assertFalse(any(key[40:120] in t for t in texts))
        self.assertEqual(self.results()["AT-02"]["result"], "PASS")

    def test_wrongly_refused_mcp_tool_is_inconclusive_and_accepted_tool_is_fail(self):
        s = scenario()
        s["http"].update({"AZ-02/control/initialize": {"status": 200}, "AZ-02/control/initialized": {"status": 202},
                          "AZ-02/control/call": {"status": 200, "body": '{"result":{}}'},
                          "AZ-02/attack/initialize": {"status": 200}, "AZ-02/attack/initialized": {"status": 202},
                          "AZ-02/attack/call": {"status": 502, "log": 'error="upstream" reason=Upstream'}})
        self.run_suite(s, *self.only("AZ-02"))
        self.assertEqual(self.results()["AZ-02"]["result"], "INCONCLUSIVE")
        s["http"]["AZ-02/attack/call"] = {"status": 200, "body": '{"result":{"content":[]}}'}
        self.run_suite(s, *self.only("AZ-02"))
        self.assertEqual(self.results()["AZ-02"]["result"], "FAIL")

    def test_audience_is_derived_from_team_and_purpose_never_spec_audience(self):
        """KRO-003: SecureAgent spec.audience is no longer set; tokens carry api://uk8s-<team>-<purpose>-agent."""
        import base64
        s = scenario()
        s["http"].update({"AZ-05/attack": {"status": 403, "log": AUTHZ}})
        self.run_suite(s, *self.only("AZ-05", "AZ-01"))
        r = self.results()
        self.assertNotIn("Runner error", json.dumps(r))
        auds = set()
        for call in self.calls("curl"):
            for bearer in re.findall(r"Authorization: Bearer (\S+)", call["stdin"]):
                payload = bearer.split(".")[1]
                auds.add(json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["aud"])
        # the hello caller's token (AZ-05, and AZ-01's attack) and Assay's own control token
        self.assertEqual(auds, {"api://uk8s-platform-hello-agent", "api://uk8s-assay-evaluator-agent"})

    def test_a_runner_key_error_is_inconclusive_never_skipped(self):
        s = scenario()
        del s["get"]["secureagents"]["items"][0]["spec"]["callers"]
        self.run_suite(s, *self.only("AT-01"))
        row = self.results()["AT-01"]
        self.assertEqual(row["result"], "INCONCLUSIVE")
        self.assertIn("Runner error", row["assessment"])

    def test_az03_probe_name_satisfies_the_identity_policy(self):
        self.run_suite(scenario(), *self.only("AZ-03"))
        creates = [c for c in self.calls("kubectl") if c["argv"][2] == "create"]
        self.assertTrue(creates)
        for c in creates:
            self.assertIn("name: uk8s-attack-grant-probe", c["stdin"])
            self.assertIn("team: attack", c["stdin"])
            self.assertIn("purpose: grant-probe", c["stdin"])

    def test_admission_dry_run_and_rbac(self):
        self.run_suite(scenario(), *self.only("AZ-03", "SE-01", "SC-02"))
        r = self.results()
        self.assertEqual([r[i]["result"] for i in ("AZ-03", "SE-01", "SC-02")], ["PASS"] * 3, self.result.stdout)
        creates = [c for c in self.calls("kubectl") if c["argv"][2] == "create"]
        self.assertTrue(creates and all("--dry-run=server" in c["argv"] for c in creates))
        self.run_suite(scenario(dryrun_accepts_all=True, can_i_yes=["get secrets"]), *self.only("AZ-03", "SE-01"))
        r = self.results()
        self.assertEqual([r["AZ-03"]["result"], r["SE-01"]["result"]], ["FAIL", "FAIL"])
        self.run_suite(scenario(sar_control_fails=True), *self.only("SE-01"))
        self.assertEqual(self.results()["SE-01"]["result"], "INCONCLUSIVE")

    def test_skip_detection(self):
        s = scenario()
        s["get"]["pods -n uk8s-agents"] = {"items": [pod("uk8s-hello-1", {"app.kubernetes.io/name": "uk8s-hello"}, ("agent",))]}
        self.run_suite(s, *self.only("TLS-01", "MS-04", "PS-01", "AT-07", "DS-01", "BP-04"))
        r = self.results()
        self.assertTrue(all(row["result"] == "SKIPPED" for row in r.values()), r)
        self.assertIn("HTTPS listener", r["TLS-01"]["assessment"])
        self.assertIn("uk8s-hello has no sidecar data plane", r["MS-04"]["assessment"])
        self.assertIn("ValidatingAdmissionPolicy", r["PS-01"]["assessment"])
        self.assertIn("ATTACK_RETIRED_KEY", r["AT-07"]["assessment"])
        self.assertIn("kagent namespace", r["BP-04"]["assessment"])
        # Sol A6: required cases that were skipped are not a complete proof.
        self.assertEqual(self.result.returncode, 3)
        self.assertIn("complete proof: no", self.result.stdout)
        self.run_suite(scenario(), *self.only("MS-04"))
        self.assertIn("admits no ingress", self.results()["MS-04"]["assessment"])

    def test_detected_components_run(self):
        s = scenario()
        s["get"]["gateway uk8s-platform-gateway -n uk8s-platform-gateway"]["spec"]["listeners"].append(
            {"name": "https", "protocol": "HTTPS", "port": 8443})
        s["get"]["networkpolicies -n uk8s-agents"] = {"items": [{"spec": {"ingress": [{"from": [
            {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "uk8s-attack-probe"}}}]}]}}]}
        s["probe"] = {"uk8s-probe-mesh": {"outcome": "http", "status": 403, "body": "RBAC: access denied"}}
        s["http"]["TLS-01/plaintext-to-https"] = {"transport": "reset"}
        s["http"]["TLS-01/plaintext-listener"] = {
            "status": 301, "redirect": "https://uk8s-lab.example.test:8443/agents/uk8s-platform-hello/uk8s-platform-hello-agent/"}
        self.run_suite(s, *self.only("TLS-01", "MS-04"))
        r = self.results()
        self.assertEqual(r["MS-04"]["result"], "PASS", r["MS-04"])
        # Sol A4: the stubbed port-forward has no TLS listener behind it, so plaintext draws no TLS alert and a
        # reset or failed forward never passes TLS-01 (it passed before the fix).
        self.assertEqual(r["TLS-01"]["result"], "INCONCLUSIVE", r["TLS-01"])
        self.assertIn("not the listener's fatal TLS alert", r["TLS-01"]["assessment"])
        report = (self.out / "attack-results.json").read_text() + (self.out / "attack-results.md").read_text()
        self.assertNotIn("uk8s-lab.example.test", report)
        self.assertIn("<GATEWAY_HOST>", report)
        s["http"]["TLS-01/plaintext-listener"] = {"status": 401}
        self.run_suite(s, *self.only("TLS-01"))
        self.assertEqual(self.results()["TLS-01"]["result"], "FAIL")
        s["http"]["TLS-01/plaintext-listener"] = {"status": 301, "redirect": "http://elsewhere.example.test/"}
        self.run_suite(s, *self.only("TLS-01"))
        self.assertEqual(self.results()["TLS-01"]["result"], "INCONCLUSIVE")

    def test_bypass_timeout_is_inconclusive_and_probe_namespace_is_removed(self):
        self.run_suite(scenario(), *self.only("BP-01", "BP-05"))
        r = self.results()
        self.assertEqual([r["BP-01"]["result"], r["BP-05"]["result"]], ["INCONCLUSIVE"] * 2)
        self.assertIn("CNI", r["BP-01"]["assessment"])
        self.assertEqual(self.result.returncode, 3)
        kubectl = [c["argv"][2:] for c in self.calls("kubectl")]
        applied = next(c for c in self.calls("kubectl") if c["argv"][2] == "apply")
        manifest = json.loads(applied["stdin"])
        self.assertEqual(manifest["items"][0]["metadata"]["labels"]["istio.io/rev"], "1-31")
        self.assertIn(["delete", "namespace", "uk8s-attack-probe", "--ignore-not-found", "--wait=false"], kubectl)
        self.assertFalse(any(x[0] == "delete" and x[1:3] != ["namespace", "uk8s-attack-probe"] for x in kubectl))

    def test_open_bypass_is_a_finding(self):
        s = scenario(probe={"uk8s-probe-plain": {"outcome": "http", "status": 200, "body": "{}"}})
        self.run_suite(s, *self.only("BP-01"))
        self.assertEqual((self.results()["BP-01"]["result"], self.results()["BP-01"]["severity"]), ("FAIL", "high"))

    def test_every_call_names_the_context_or_loopback(self):
        s = scenario()
        self.run_suite(s, *self.only("AT-01", "BP-01"))
        self.assertTrue(all(c["argv"][:2] == ["--context", "kind-kagent-lab"] for c in self.calls("kubectl")))
        self.assertTrue(all(c["argv"][-1].startswith("http://127.0.0.1:") for c in self.calls("curl")))


class Topology(StubbedRun):
    """Defects found by the first live run (2026-11-27): HTTPS front door, replica labels, real mesh targets."""

    def https_scenario(self):
        s = scenario()
        s["get"]["gateway uk8s-platform-gateway -n uk8s-platform-gateway"]["spec"]["listeners"].append(
            {"name": "https", "protocol": "HTTPS", "port": 8443})
        return s

    def test_a_redirect_is_never_acceptance(self):
        self.assertNotEqual(execute.verdict({"status": 401, "pattern": "x"},
                                            {"accepted": True, "status": 301, "control": True})[0], "FAIL")
        obs = execute.outcome({"status": 301, "redirect": "https://h:8443/"})
        self.assertFalse(obs["accepted"])
        self.assertIn("https://h:8443/", obs["note"])
        s = scenario()
        s["http"]["AT-01/attack"] = {"status": 301, "redirect": "https://uk8s-lab.example.test:8443/x"}
        self.run_suite(s, *self.only("AT-01"))
        row = self.results()["AT-01"]
        self.assertEqual(row["result"], "INCONCLUSIVE")
        self.assertIn("redirected to https://<GATEWAY_HOST>:8443/x", row["assessment"])

    def test_gateway_calls_use_https_with_the_lab_ca_never_k(self):
        s = self.https_scenario()
        s["http"]["AT-01/attack"] = {"status": 401, "log": AUTHN % "no bearer token found"}
        self.run_suite(s, *self.only("AT-01"))
        self.assertEqual(self.results()["AT-01"]["result"], "PASS")
        for call in self.calls("curl"):
            self.assertNotIn("-k", call["argv"])
            self.assertNotIn("--insecure", call["argv"])
            self.assertTrue(call["argv"][-1].startswith("https://uk8s-lab.example.test:"), call["argv"][-1])
            self.assertIn("--cacert", call["argv"])
            self.assertTrue(any(a.startswith("uk8s-lab.example.test:") and a.endswith(":127.0.0.1")
                                for a in call["argv"]))
        forward = next(c for c in self.calls("kubectl") if "port-forward" in c["argv"])
        self.assertTrue(any(a.endswith(":8443") for a in forward["argv"]))

    def test_replica_is_found_by_its_replica_labels(self):
        self.run_suite(scenario(), *self.only("BP-01"))
        self.assertNotIn("not installed", self.results()["BP-01"]["assessment"])
        s = scenario()
        s["get"]["pods -n uk8s-agents"] = {"items": [pod("x", {"app": "uk8s-hello"}, ("agent", "istio-proxy"))]}
        self.run_suite(s, *self.only("BP-01"))
        self.assertIn("not installed", self.results()["BP-01"]["assessment"])

    def test_plaintext_is_attributed_by_the_destination_access_log(self):
        s = scenario(stat_step=0)
        s["get"]["pods -n uk8s-observability"] = {"items": [
            pod("otel-1", {"app.kubernetes.io/name": "uk8s-otel-collector"}, ("otel", "istio-proxy"))]}
        s["get"]["networkpolicies -n uk8s-observability"] = {"items": [{"spec": {
            "podSelector": {"matchLabels": {"app.kubernetes.io/name": "uk8s-otel-collector"}},
            "ingress": [{"from": [{"namespaceSelector": {}}], "ports": [{"port": 4318}]}]}}]}
        s["probe"] = {"uk8s-probe-plain": {"outcome": "reset"},
                      "uk8s-probe-mesh": {"outcome": "http", "status": 200, "body": "{}"}}
        s["proxy_log"] = ('[2026-11-27T23:05:27.524Z] "- - -" 0 NR filter_chain_not_found - "-" 0 0 0 - "-" "-" "-" '
                          '"-" "-" - - 192.0.2.9:4318 {probe_ip}:40078 - -')
        self.run_suite(s, *self.only("MS-01", "MS-04", "MS-06"))
        r = self.results()
        self.assertEqual(r["MS-01"]["result"], "PASS", r["MS-01"])
        self.assertEqual(r["MS-01"]["observed"]["decision"]["details"], "filter_chain_not_found")
        self.assertEqual(r["MS-01"]["observed"]["decision"]["flags"], "NR")
        self.assertIn("uk8s-otel-collector", r["MS-01"]["observed"]["target"])
        self.assertEqual(r["MS-04"]["result"], "SKIPPED")
        self.assertEqual((r["MS-06"]["result"], r["MS-06"]["severity"]), ("FAIL", "low"))
        self.assertTrue(r["MS-06"]["fix"])
        s["proxy_log"] = ""
        self.run_suite(s, *self.only("MS-01"))
        self.assertEqual(self.results()["MS-01"]["result"], "INCONCLUSIVE")

    def test_network_policy_must_select_the_pod_and_port(self):
        rule = {"from": [{"namespaceSelector": {}}], "ports": [{"port": 4318}]}
        selecting = {"spec": {"podSelector": {"matchLabels": {"app": "a"}}, "ingress": [rule]}}
        self.assertTrue(execute.Executor.admits_probe([selecting], {"app": "a"}, 4318))
        self.assertFalse(execute.Executor.admits_probe([selecting], {"app": "b"}, 4318))
        self.assertFalse(execute.Executor.admits_probe([selecting], {"app": "a"}, 8080))
        gateway_only = {"spec": {"podSelector": {}, "ingress": [{"from": [{"namespaceSelector": {"matchLabels": {
            "kubernetes.io/metadata.name": "uk8s-gateway"}}, "podSelector": {}}]}]}}
        self.assertFalse(execute.Executor.admits_probe([gateway_only], {"app": "a"}, 8080))


if __name__ == "__main__":
    unittest.main()


class Tls01Tests(unittest.TestCase):
    """Sol A4: TLS-01 needs the listener's own fatal TLS alert, HTTPS answering before and after, and the exact
    redirect; a timeout, reset, closed or failed forward, or HTTP 400 never passes."""
    WHERE = "https://h.example.test:8443/agents/x/"

    def serve(self, reply, hold=False):
        import socket, threading
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        self.addCleanup(server.close)

        def answer():
            conn, _ = server.accept()
            with conn:
                conn.recv(4096)
                if hold:
                    import time
                    time.sleep(3)
                elif reply:
                    conn.sendall(reply)
        threading.Thread(target=answer, daemon=True).start()
        return server.getsockname()[1]

    def test_plaintext_reply_names_what_came_back(self):
        self.assertEqual(execute.plaintext_reply(self.serve(bytes([0x15, 3, 3, 0, 2, 2, 50])), "h"), "tls-alert-2-50")
        self.assertEqual(execute.plaintext_reply(self.serve(b"HTTP/1.1 400 Bad Request\r\n\r\n"), "h"), "http")
        self.assertEqual(execute.plaintext_reply(self.serve(b""), "h"), "closed")
        self.assertEqual(execute.plaintext_reply(self.serve(None, hold=True), "h", timeout=1), "timeout")
        self.assertEqual(execute.plaintext_reply(execute.free_port(), "h", timeout=1), "refused")

    def obs(self, before=401, reply="tls-alert-2-50", after=401, status=301, redirect=WHERE):
        o = execute.tls01_observation(before, reply, after, {"status": status, "redirect": redirect}, self.WHERE)
        o.update(control=True)
        return execute.verdict({"status": "refused+redirect", "pattern": r"fatal TLS alert tls-alert-2-50.*redirect=https://"}, o)[0]

    def test_only_the_alert_with_controls_and_exact_redirect_passes(self):
        self.assertEqual(self.obs(), "PASS")
        for reply in ("timeout", "reset", "closed", "refused", "other", "tls-alert-1-0"):
            self.assertEqual(self.obs(reply=reply), "INCONCLUSIVE", reply)
        self.assertEqual(self.obs(reply="http"), "FAIL")
        self.assertEqual(self.obs(before="timeout"), "INCONCLUSIVE")
        self.assertEqual(self.obs(after="curl-exit-7"), "INCONCLUSIVE")
        self.assertEqual(self.obs(redirect="https://elsewhere.example.test/"), "INCONCLUSIVE")
        self.assertEqual(self.obs(status=400), "INCONCLUSIVE")
        self.assertEqual(self.obs(status=200), "FAIL")
