"""Offline tests for cluster/rebuild.sh and cluster/destroy.sh.

Stubbed kind, kubectl, helm, docker, free and the kagent CLI record every call in a temporary directory; the
replica, observability, kro and smoke scripts are replaced by recorders in a temporary copy of the repository (they have their own
tests). The kubectl and helm stubs are strict: a call without an explicit context, or with a context other than
kind-<the cluster under build>, is recorded as a violation and fails. No cluster or container is ever contacted.
"""

import base64
import ipaddress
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
KEY = "FAKE-MODEL-KEY-0123456789-do-not-use"
REGISTRY_IP = str(ipaddress.IPv4Address(0x0A60000A))
STEPS = ["preflight", "cluster", "gateway-api", "agentgateway", "model-route", "substrate", "kagent", "replica",
         "observability", "admission", "kro", "platform", "skills", "agents", "tools", "smoke", "attack"]

STUB = textwrap.dedent(r'''
    #!/usr/bin/env python3
    import json, os, pathlib, signal, sys
    state_dir = pathlib.Path(os.environ["STUB_STATE"])
    tool = pathlib.Path(sys.argv[0]).name
    args = sys.argv[1:]
    path = state_dir / "state.json"
    state = json.loads(path.read_text())
    with open(state_dir / "calls.log", "a") as log:
        log.write(json.dumps([tool] + args) + "\n")
    if os.environ.get("MODEL_API_KEY") or (tool != "kagent-cli" and os.environ.get("OPENAI_API_KEY")):
        with open(state_dir / "env-leaks.log", "a") as log:
            log.write(tool + "\n")

    def save():
        path.write_text(json.dumps(state))

    def violation(message):
        with open(state_dir / "violations.log", "a") as log:
            log.write(message + ": " + " ".join([tool] + args) + "\n")
        sys.exit(97)

    expected = "kind-" + os.environ["STUB_CLUSTER"]

    def context(flag):
        if flag not in args:
            return None
        i = args.index(flag)
        return args[i + 1] if i + 1 < len(args) else None

    if tool == "free":
        print("              total        used        free      shared  buff/cache   available")
        print("Mem:             30          14           1           0          17   " + os.environ.get("STUB_GIB", "15"))
        sys.exit(0)

    if tool == "kind":
        if args[:2] == ["get", "clusters"]:
            if os.environ.get("STUB_KIND_LIST_ERROR"):
                sys.exit(1)
            if not state["clusters"]:
                print("No kind clusters found.", file=sys.stderr)
            for name in state["clusters"]:
                print(name)
        elif args[:2] == ["get", "kubeconfig"]:
            name = args[args.index("--name") + 1]
            if name in state["clusters"]:
                print("server-kind-" + name)
        elif args[:2] == ["get", "nodes"]:
            print(args[args.index("--name") + 1] + "-control-plane")
        elif args[:2] == ["create", "cluster"]:
            name = args[args.index("--name") + 1]
            state["clusters"].append(name)
            state["cluster"].setdefault(name, {"markers": {}, "releases": [], "crds": []})
            save()
        elif args[:2] == ["delete", "cluster"]:
            state["clusters"].remove(args[args.index("--name") + 1])
            save()
        sys.exit(0)

    if tool == "docker":
        if args[:1] == ["ps"]:
            label = next(a for a in args if a.startswith("label=io.x-k8s.kind.cluster="))
            name = label.split("=", 2)[2]
            if name in state["clusters"] and name not in state.get("stopped", []):
                print("id-" + name)
            sys.exit(0)
        if args[:1] == ["exec"]:
            if args[1] == "-i":
                state["resolv"][args[2]] = sys.stdin.read()
                save()
            else:
                sys.stdout.write(state["resolv"].get(args[1], "nameserver 0.0.0.0\n"))
        sys.exit(0)

    if tool == "kagent-cli":
        if os.environ.get("OPENAI_API_KEY") == os.environ.get("STUB_KEY"):
            with open(state_dir / "cli-key.log", "a") as log:
                log.write("key-in-env\n")
        if pathlib.Path(os.environ["KUBECONFIG"]).read_text().strip() != "context: " + expected:
            violation("wrong CLI kubeconfig")
        config = open(args[args.index("--config") + 1]).read()
        values = next(line.split('"')[1] for line in config.splitlines() if "valuesFiles:" in line)
        (state_dir / "cli-values.yaml").write_text(pathlib.Path(values).read_text())
        versions = [line.split('"')[1] for line in config.splitlines() if "version:" in line]
        cluster = state["cluster"][os.environ["STUB_CLUSTER"]]
        for name, version in (("kagent", versions[0]), ("kagent-crds", versions[0]),
                              ("substrate", versions[1]), ("substrate-crds", versions[1])):
            cluster["releases"] = [r for r in cluster["releases"] if r["name"] != name]
            cluster["releases"].append({"name": name, "namespace": "x", "chart": name + "-" + version, "status": "deployed"})
        save()
        sys.exit(0)

    if tool == "kubectl":
        if args[:2] in (["config", "current-context"], ["config", "use-context"]):
            if args[1] == "current-context":
                print("kind-live")
            sys.exit(0)
        ctx = context("--context")
        if ctx is None:
            violation("no explicit context")
        if ctx != expected:
            violation("wrong context " + ctx)
        name = ctx[len("kind-"):]
        i = args.index("--context")
        args = args[:i] + args[i + 2:]
        if args[:2] == ["config", "view"]:
            if "--kubeconfig" in args:
                sys.stdout.write(sys.stdin.read().strip())
            elif "-o" in args:
                if name not in state["clusters"]:
                    sys.exit(1)
                print("server-" + state.get("context_points", {}).get(ctx, ctx), end="")
            else:
                print("context: " + ctx)
            sys.exit(0)
        cluster = state["cluster"].get(name)
        if cluster is None or name not in state["clusters"]:
            sys.exit(1)
        if args[:2] == ["get", "--raw=/readyz"]:
            sys.exit(0)
        if "get" in args and "configmap" in args and "cluster-rebuild-state" in args:
            key = [a for a in args if a.startswith("jsonpath=")][0].split(".data.")[1].rstrip("}")
            if key not in cluster["markers"]:
                sys.exit(1)
            print(cluster["markers"][key], end="")
            sys.exit(0)
        if args[:2] == ["get", "crd"]:
            sys.exit(0 if args[2] in cluster["crds"] else 1)
        if "wait" in args and os.environ.get("STUB_BLOCKED_WAIT") in args:
            sys.exit(1)
        if "port-forward" in args:
            port = args[-1].split(":")[0]
            if "deploy/ai-gateway" in args and os.environ.get("STUB_FORWARD_FAILURE"):
                sys.exit(1)
            print(f"Forwarding from 127.0.0.1:{port} -> {args[-1].split(':')[1]}", flush=True)
            signal.pause()
            sys.exit(0)
        if args[:2] == ["api-resources", "--api-group=admissionregistration.k8s.io"]:
            print("validatingadmissionpolicies.admissionregistration.k8s.io")
            sys.exit(0)
        if "get" in args and "validatingadmissionpolicies" in args and os.environ.get("STUB_ADMISSION_PENDING"):
            print('{"items":[{"metadata":{"generation":2},"status":{"observedGeneration":1}}]}')
            sys.exit(0)
        if "wait" in args and "secureagent/uk8s-platform-hello" in args:
            if os.environ.get("STUB_AGENT_TIMEOUT"):
                sys.exit(1)
            cluster["agents_ready"] = True
            save()
        if "get" in args and "svc" in args and "uk8s-skills-registry" in args:
            if not cluster.get("skills_ip"):
                sys.exit(1)
            print(cluster["skills_ip"], end="")
            sys.exit(0)
        if "get" in args and "pods" in args and "uk8s-platform-skills" in args:
            print("istio-proxy")
            sys.exit(0)
        if "create" in args and "uk8s-skills-code" in args:
            print('{"kind":"ConfigMap"}')
            sys.exit(0)
        if "get" in args and "uk8s-adm-deny-probe" in args:
            sys.exit(0 if cluster.get("deny_probe") else 1)
        if "create" in args and any(a.endswith("admission-live/deny-probe.yaml") for a in args):
            cluster["deny_probe"] = True
            save()
            sys.exit(0)
        if args[:1] == ["apply"]:
            source = args[args.index("-f") + 1]
            text = sys.stdin.read() if source == "-" else (source if source.startswith("https://") else open(source).read())
            if "kind: Service" in text and "uk8s-skills-registry" in text and "--dry-run=server" not in args:
                if os.environ.get("STUB_SKILLS_FAILURE"):
                    sys.exit(1)
                cluster["skills_ip"] = next(line.split()[-1] for line in text.splitlines() if "clusterIP:" in line)
            if "kind: Gateway" in text and "name: ai-gateway" in text:
                if "type: ClusterIP" not in text or "parametersRef:" not in text:
                    violation("model gateway must use a ClusterIP in kind")
            if "gateway-api" in text:
                cluster["crds"].append("gateways.gateway.networking.k8s.io")
            if source == "-" and '"cluster-rebuild-state"' in text:
                cluster["markers"].update(json.loads(text)["data"])
            with open(state_dir / "applies.log", "a") as log:
                log.write(json.dumps(text) + "\n")
            save()
        sys.exit(0)

    if tool == "helm":
        ctx = context("--kube-context")
        if ctx is None:
            violation("no explicit context")
        if ctx != expected:
            violation("wrong context " + ctx)
        cluster = state["cluster"][ctx[len("kind-"):]]
        if "list" in args:
            ns = args[args.index("-n") + 1] if "-n" in args else None
            print(json.dumps([r for r in cluster["releases"] if ns is None or r["namespace"] == ns]))
            sys.exit(0)
        if "upgrade" in args and "--install" in args:
            i = args.index("--install")
            name, chart = args[i + 1], args[i + 2].rsplit("/", 1)[-1]
            ns = context("-n") or context("--namespace")
            version = args[args.index("--version") + 1]
            cluster["releases"] = [r for r in cluster["releases"] if r["name"] != name]
            cluster["releases"].append({"name": name, "namespace": ns, "chart": chart + "-" + version, "status": "deployed"})
            save()
        sys.exit(0)
    sys.exit(0)
''').lstrip()

# Recorders that replace the layer scripts in the repository copy. Each leaves the helm release its real
# counterpart would, through the strict helm stub, so the context checks cover them too.
RECORDER = textwrap.dedent('''\
    #!/usr/bin/env bash
    set -euo pipefail
    echo "{name} REPLICA_CONTEXT=${{REPLICA_CONTEXT:-}} KRO_SETTINGS=${{KRO_SETTINGS:-}} CLUSTER_CONTEXT=${{CLUSTER_CONTEXT:-}} OBS_CONTEXT=${{OBS_CONTEXT:-}} args=$*" >> "$STUB_STATE/scripts.log"
    {body}
''')
KRO_CTX = 'ctx=$(sed -n "s/^KRO_CONTEXT=//p" "$KRO_SETTINGS" | tail -n 1)'
RECORDERS = {
    "scripts/replica/up.sh": 'helm --kube-context "$REPLICA_CONTEXT" upgrade --install istio-base base --version 1.31.4 -n istio-system',
    "scripts/observability/up.sh": 'kubectl --context "$OBS_CONTEXT" get --raw=/readyz',
    "scripts/replica/smoke.sh": 'kubectl --context "$REPLICA_CONTEXT" get --raw=/readyz',
    "scripts/kro/install.sh": "KRO_VERSION=0.10.0\n" + KRO_CTX
                              + '\nhelm --kube-context "$ctx" upgrade --install kro oci://registry.k8s.io/kro/charts/kro -n kro-system --version 0.10.0',
    "scripts/kro/prove.sh": KRO_CTX + '\nkubectl --context "$ctx" get --raw=/readyz',
    "scripts/real-tools/install.sh": KRO_CTX + '\nkubectl --context "$ctx" get --raw=/readyz',
    "scripts/real-tools/prove.sh": KRO_CTX + '\nkubectl --context "$ctx" get --raw=/readyz',
    "scripts/kro/lab.sh": KRO_CTX + """
      kubectl --context "$ctx" get --raw=/readyz
      (umask 077; mkdir -p "$(dirname "$KRO_LAB_KEY")"; touch "$KRO_LAB_KEY")
    """,
    "scripts/admission/up.sh": '[ "$*" = "--mode deny" ]\nkubectl --context "$ADMISSION_CONTEXT" get --raw=/readyz',
    "tests/attack/run.sh": KRO_CTX + """
      [ "$ctx" = "$CLUSTER_CONTEXT" ]
      [ -f "$ATTACK_ISSUER_KEY" ]
      [ "$#" = 0 ] && [ -d "$ATTACK_OUTPUT_DIR" ] && [[ "$ATTACK_OUTPUT_DIR" != *"/repo/"* ]]
      kubectl --context "$CLUSTER_CONTEXT" get --raw=/readyz
      exit "${STUB_ATTACK_EXIT:-0}"
    """,
    "cluster/smoke.sh": 'helm --kube-context "kind-$CLUSTER" list -A -o json >/dev/null',
}


class ClusterRebuild(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        for name in ("cluster", "scripts", "rgd", "policies/kro", "examples", "dashboards", "versions.lock.json"):
            src = ROOT / name
            if src.is_dir():
                shutil.copytree(src, self.repo / name, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                shutil.copy(src, self.repo / name)
        for rel, body in RECORDERS.items():
            target = self.repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(RECORDER.format(name=rel, body=body))
        (self.repo / "scripts/admission/check.py").write_text(textwrap.dedent("""
            import json, os, pathlib, subprocess, sys
            directory = pathlib.Path(os.environ["STUB_STATE"])
            state = json.loads((directory / "state.json").read_text())
            context = sys.argv[2]
            assert sys.argv[1:] == ["--context", context, "--mode", "deny"]
            assert state["cluster"][context.removeprefix("kind-")]["agents_ready"]
            with (directory / "scripts.log").open("a") as log:
                print("scripts/admission/check.py", context, file=log)
            subprocess.run(["kubectl", "--context", context, "get", "--raw=/readyz"], check=True)
        """))
        (self.repo / "scripts/admission/gate.py").write_text(textwrap.dedent("""
            import os, pathlib, sys
            assert sys.argv[1:3] == ["--context", sys.argv[2]] and "--worker-image" in sys.argv
            with (pathlib.Path(os.environ["STUB_STATE"]) / "scripts.log").open("a") as log:
                print("scripts/admission/gate.py", sys.argv[2], file=log)
            sys.exit(int(os.environ.get("STUB_GATE_EXIT", "0")))
        """))
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        stub = bin_dir / "stub.py"
        stub.write_text(STUB)
        stub.chmod(0o755)
        for name in ("kind", "kubectl", "helm", "docker", "free", "kagent-cli"):
            (bin_dir / name).symlink_to(stub)
        jq = shutil.which("jq")
        (bin_dir / "jq").write_text(f'#!/usr/bin/env bash\nprintf "%s\\n" "jq $*" >> "$STUB_STATE/jq.log"\nexec {jq} "$@"\n')
        (bin_dir / "jq").chmod(0o755)
        self.state = self.tmp / "state"
        self.state.mkdir()
        self.settings = self.tmp / "cluster-settings.env"
        self.fill_settings((self.repo / "cluster/settings.example.env").read_text())
        self.set_state([])
        self.env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(self.tmp), "TMPDIR": str(self.tmp),
                    "KUBECONFIG": str(self.tmp / "no-kubeconfig"), "STUB_STATE": str(self.state),
                    "STUB_KEY": KEY, "STUB_CLUSTER": "kagent-lab", "CLUSTER_SETTINGS": str(self.settings),
                    "KAGENT_CLI": str(bin_dir / "kagent-cli"), "MODEL_API_KEY": KEY, "STUB_GIB": "15",
                    "INOTIFY_INSTANCES_FILE": str(self.inotify_file("8192")),
                    # These stubs exercise the legacy steps (kept for the workbench); the chart path, the default for
                    # every other cluster since STACK-10, is covered by tests/test_stack_one_path.py.
                    "REBUILD_PATH": "legacy"}

    def inotify_file(self, value):
        path = self.tmp / f"inotify-{value}"
        path.write_text(value + "\n")
        return path

    def fill_settings(self, template):
        values = {"MODEL_HOST": "models.example.com", "MODEL_PATH_PREFIX": "/v1", "MODEL_NAME": "demo-model",
                  "MODEL_GATEWAY_HOST": "model-proxy.model-system", "NODE_DNS_SERVERS": "192.0.2.53", "SNAPSHOT_LOCATION": "file:///snapshots",
                  "SKILLS_REGISTRY_IP": REGISTRY_IP}
        for key, value in values.items():
            template = template.replace(f"{key}=<{key}>", f"{key}={value}")
        self.settings.write_text(template)

    def kro_state(self, name):
        return self.tmp / ".local/state/agent-platform-standards/cluster" / name / "kro-settings.env"

    def set_state(self, clusters, extra=None):
        state = {"clusters": list(clusters), "resolv": {},
                 "cluster": {name: {"markers": {}, "releases": [], "crds": []} for name in clusters}}
        state.update(extra or {})
        (self.state / "state.json").write_text(json.dumps(state))

    def run_tool(self, script, *args, **env):
        return subprocess.run(["bash", str(self.repo / "cluster" / script), *args], env={**self.env, **env},
                              capture_output=True, text=True, timeout=120)

    def read(self, name):
        path = self.state / name
        return path.read_text() if path.exists() else ""

    def calls(self):
        return [json.loads(line) for line in self.read("calls.log").splitlines()]

    @staticmethod
    def mutations(calls):
        out = []
        for call in calls:
            if (call[:3] in (["kind", "create", "cluster"], ["kind", "delete", "cluster"], ["docker", "exec", "-i"])
                    or call[0] == "kagent-cli" or (call[0] == "helm" and ("upgrade" in call or "uninstall" in call))
                    or "restart" in call or (call[0] == "kubectl" and ("delete" in call or "create" in call))):
                out.append(" ".join(call))
        return out

    def assert_no_violations(self):
        self.assertEqual(self.read("violations.log"), "", "a kubectl or helm call lacked kind-<cluster> as its context")

    @staticmethod
    def steps_run(result):
        return re.findall(r"^rebuild: step (\S+)$", result.stdout, flags=re.M)

    def test_fresh_build_runs_every_step_in_order(self):
        result = self.run_tool("rebuild.sh")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(self.steps_run(result), STEPS)
        calls = self.calls()
        lock = json.loads((ROOT / "versions.lock.json").read_text())["components"]
        node = lock["kindest-node"]
        creates = [c for c in calls if c[:3] == ["kind", "create", "cluster"]]
        self.assertEqual(len(creates), 1)
        self.assertEqual(creates[0][3:5], ["--name", "kagent-lab"])
        self.assertIn(f"{node['image']}:{node['version']}@{node['digest']}", creates[0])
        installs = [c for c in calls if c[0] == "helm" and "upgrade" in c]
        self.assertEqual([c[c.index("--install") + 1] for c in installs][:2], ["agentgateway-crds", "agentgateway"])
        for call in installs[:2]:
            self.assertEqual(call[call.index("--version") + 1], lock["agentgateway"]["version"])
        scripts = [line.split()[0] for line in self.read("scripts.log").splitlines()]
        # Second review A1: admission before kro, and the worker admission gate right before the instances.
        self.assertEqual(scripts, ["scripts/replica/up.sh", "scripts/observability/up.sh", "scripts/admission/up.sh", "scripts/kro/install.sh", "scripts/kro/lab.sh",
                                   "scripts/admission/gate.py", "scripts/real-tools/install.sh", "scripts/real-tools/prove.sh",
                               "scripts/admission/check.py", "cluster/smoke.sh", "scripts/replica/smoke.sh",
                                   "scripts/kro/prove.sh", "tests/attack/run.sh"])
        self.assertIn("OBS_CONTEXT=kind-kagent-lab", self.read("scripts.log").splitlines()[1])
        self.assertIn("gateway-api/releases/download/" + lock["gateway-api"]["version"], self.read("applies.log"))
        resolv = json.loads((self.state / "state.json").read_text())["resolv"]["kagent-lab-control-plane"]
        self.assertIn("nameserver 192.0.2.53", resolv)
        self.assertEqual(self.read("cli-key.log"), "key-in-env\n")
        gateway_url = "http://model-proxy.model-system.svc.cluster.local/model/v1"
        self.assertIn(f"baseUrl: {gateway_url}", self.read("cli-values.yaml"))
        self.assertIn(f"MODEL_GATEWAY_URL={gateway_url}\n", self.kro_state("kagent-lab").read_text())
        self.assertIn("args=assay guard hello lookout overseer sentinel warden", self.read("scripts.log"))
        self.assertIn("crd/httproutes.gateway.networking.k8s.io", self.read("calls.log"))
        self.assertIn("gatewayclass/agentgateway", self.read("calls.log"))
        self.assertIn("httproute/model", self.read("calls.log"))
        self.assert_no_violations()

    def test_second_run_changes_nothing(self):
        first = self.run_tool("rebuild.sh")
        self.assertEqual(first.returncode, 0, first.stderr)
        before = len(self.calls())
        first_applies = set(self.read("applies.log").splitlines())
        (self.state / "applies.log").write_text("")
        (self.state / "scripts.log").write_text("")
        second = self.run_tool("rebuild.sh", "--cluster", "kagent-lab")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(self.mutations(self.calls()[before:]), [])
        # Server-side applies of identical content are no-ops; nothing new was applied.
        self.assertLessEqual(set(self.read("applies.log").splitlines()), first_applies)
        installers = [line for line in self.read("scripts.log").splitlines()
                      if not line.split()[0].endswith(("smoke.sh", "prove.sh", "check.py", "gate.py", "attack/run.sh",
                                                       # server-side applies only, identical content is a no-op
                                                       "real-tools/install.sh"))]
        self.assertEqual(installers, [])
        self.assert_no_violations()

    def test_refuses_when_another_kind_cluster_exists(self):
        self.set_state(["someone-else"])
        result = self.run_tool("rebuild.sh")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ONE CLUSTER ONLY", result.stderr)
        self.assertEqual(self.mutations(self.calls()), [])
        self.assertNotIn("rebuild: step cluster", result.stdout)

    def test_kind_list_failure_stops_before_creation(self):
        result = self.run_tool("rebuild.sh", STUB_KIND_LIST_ERROR="1")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("cannot list kind clusters", result.stderr)
        self.assertEqual(self.mutations(self.calls()), [])

    def test_existing_cluster_must_be_named_explicitly(self):
        self.set_state(["kagent-lab"])
        refused = self.run_tool("rebuild.sh", "--only", "gateway-api")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("--cluster kagent-lab", refused.stderr)
        allowed = self.run_tool("rebuild.sh", "--only", "gateway-api", "--cluster", "kagent-lab")
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertEqual(self.steps_run(allowed), ["preflight", "gateway-api"])

    def test_refuses_a_context_swapped_to_another_cluster(self):
        self.set_state(["kagent-lab"], {"context_points": {"kind-kagent-lab": "kind-stub-alias-target"}})
        result = self.run_tool("rebuild.sh", "--cluster", "kagent-lab")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("does not point at", result.stderr)
        self.assertEqual(self.mutations(self.calls()), [])

    def test_model_key_never_in_arguments_or_output(self):
        result = self.run_tool("rebuild.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ("calls.log", "jq.log", "scripts.log", "violations.log"):
            self.assertNotIn(KEY, self.read(name), name)
        self.assertNotIn(KEY, result.stdout + result.stderr)
        self.assertEqual(self.read("env-leaks.log"), "", "a tool other than the kagent CLI inherited the key")
        self.assertEqual(self.read("cli-key.log"), "key-in-env\n")
        # The Secret got the key through stdin, and no file outside the stub's own records holds it.
        for line in self.read("applies.log").splitlines():
            applied = json.loads(line)
            if '"model-api-key"' in applied and applied.startswith("{"):
                encoded = json.loads(applied)["data"]["Authorization"]
                self.assertEqual(base64.b64decode(encoded).decode(), f"Bearer {KEY}")
                break
        else:
            self.fail("model API key Secret was not applied")
        for path in self.tmp.rglob("*"):
            if path.is_file() and self.state not in path.parents:
                self.assertNotIn(KEY, path.read_text(errors="replace"), str(path))

    def test_missing_key_stops_before_any_change(self):
        result = self.run_tool("rebuild.sh", MODEL_API_KEY="")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("MODEL_API_KEY", result.stderr)
        self.assertEqual(self.mutations(self.calls()), [])

    def test_placeholder_settings_stop_before_any_change(self):
        result = self.run_tool("rebuild.sh", CLUSTER_SETTINGS=str(self.repo / "cluster/settings.example.env"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("MODEL_HOST", result.stderr)
        self.assertEqual(self.mutations(self.calls()), [])
        self.assertFalse([c for c in self.calls() if c[0] in ("kind", "kubectl", "helm")])

    def test_tag_only_worker_image_stops_before_creation(self):
        # The first cold VM proof carried WORKER_IMAGE=<repo>:v1.0.1 and failed 13 minutes in, at admission.
        self.settings.write_text(self.settings.read_text().replace(
            "WORKER_IMAGE=<WORKER_IMAGE>", "WORKER_IMAGE=ghcr.io/kagent-dev/substrate/ateworker-gvisor:v1.0.1"))
        result = self.run_tool("rebuild.sh")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("WORKER_IMAGE must be pinned by digest", result.stderr)
        self.assertEqual(self.mutations(self.calls()), [])
        self.assertFalse([c for c in self.calls() if c[:3] == ["kind", "create", "cluster"]])

    def test_smoke_creates_the_live_deny_probe_once(self):
        # A fresh cluster has no uk8s-adm-deny-probe; the live admission cases need it (cold VM proof, 2026-11-28).
        result = self.run_tool("rebuild.sh")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        creates = [c for c in self.mutations(self.calls()) if "deny-probe.yaml" in c]
        self.assertEqual(len(creates), 1, creates)
        before = len(self.calls())
        again = self.run_tool("rebuild.sh", "--cluster", "kagent-lab", "--only", "smoke")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertFalse([c for c in self.mutations(self.calls()[before:]) if "deny-probe.yaml" in c])
        self.assert_no_violations()

    def test_full_model_gateway_host_stops_before_creation(self):
        # The cold VM proof's settings named the full Service DNS name; the model URL got .svc.cluster.local twice.
        self.settings.write_text(self.settings.read_text().replace(
            "MODEL_GATEWAY_HOST=model-proxy.model-system", "MODEL_GATEWAY_HOST=model-proxy.model-system.svc.cluster.local"))
        result = self.run_tool("rebuild.sh")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("MODEL_GATEWAY_HOST must be <service>.<namespace>", result.stderr)
        self.assertEqual(self.mutations(self.calls()), [])

    def test_model_gateway_host_is_required_in_the_settings_file(self):
        self.settings.write_text(self.settings.read_text().replace("MODEL_GATEWAY_HOST=model-proxy.model-system\n", ""))
        result = self.run_tool("rebuild.sh", MODEL_GATEWAY_HOST="ignored.example.test")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("settings still need a value: MODEL_GATEWAY_HOST", result.stderr)
        self.assertEqual(self.mutations(self.calls()), [])

    def test_from_and_only(self):
        self.assertEqual(self.run_tool("rebuild.sh").returncode, 0)
        result = self.run_tool("rebuild.sh", "--cluster", "kagent-lab", "--from", "smoke")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.steps_run(result), ["preflight", "smoke", "attack"])
        self.assertEqual(self.run_tool("rebuild.sh", "--only", "nonsense").returncode, 2)

    def test_reports_inconclusive_attack_separately(self):
        result = self.run_tool("rebuild.sh", STUB_ATTACK_EXIT="3")
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("break-in suite inconclusive", result.stdout)

    def test_full_named_proof_from_helper_settings(self):
        self.set_state(["kagent-lab"])
        printed = self.run_tool("proof-settings.sh", "named-proof")
        self.assertEqual(printed.returncode, 0, printed.stderr)
        self.assertEqual(self.calls(), [])
        self.assertNotIn(KEY, printed.stdout + printed.stderr)
        self.assertIn("KRO_CONTEXT=kind-named-proof", printed.stdout)
        self.fill_settings(printed.stdout)
        # Exercise the real kro RGD renderer and skills deployment with stubbed clients.
        shutil.copyfile(ROOT / "scripts/kro/install.sh", self.repo / "scripts/kro/install.sh")
        # install.sh builds the grant-matrix ConfigMap with tools/kro/grant_matrix.py (scan-fixes 2026-11-28).
        (self.repo / "tools/kro").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "tools/kro/grant_matrix.py", self.repo / "tools/kro/grant_matrix.py")
        result = self.run_tool("rebuild.sh", "--prove-as", "named-proof", STUB_CLUSTER="named-proof")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(self.steps_run(result), STEPS)
        self.assert_no_violations()
        for name in ("calls.log", "jq.log", "scripts.log"):
            self.assertNotIn(KEY, self.read(name), name)
        self.assertEqual(self.read("env-leaks.log"), "")
        state = self.kro_state("named-proof")
        self.assertEqual(state.stat().st_mode & 0o777, 0o600)
        ref = re.search(r"^SKILLS_OCI_REF=(.+)$", state.read_text(), re.M).group(1)
        self.assertRegex(ref, rf"^{re.escape(REGISTRY_IP)}:5000/uk8s-skills@sha256:[0-9a-f]{{64}}$")
        self.assertIn(f"SKILLS_REGISTRY_IP={REGISTRY_IP}", state.read_text())
        self.assertIn("KRO_CONTEXT=kind-named-proof", state.read_text())
        self.assertNotIn(KEY, state.read_text())
        applies = [json.loads(line) for line in self.read("applies.log").splitlines()]
        rgd = next(i for i, body in enumerate(applies) if ref in body)
        registry = next(i for i, body in enumerate(applies) if "kind: Deployment" in body and "uk8s-skills-registry" in body)
        agent = next(i for i, body in enumerate(applies) if "\nkind: SecureAgent\n" in body)
        self.assertLess(rgd, registry)
        self.assertLess(registry, agent)
        before = state.stat().st_mtime_ns
        again = self.run_tool("rebuild.sh", "--prove-as", "named-proof", STUB_CLUSTER="named-proof")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("skills registry already up to date", again.stdout)
        self.assertEqual(state.stat().st_mtime_ns, before)

    def test_admission_gate_failure_applies_no_agent(self):
        """Second review A1: a failing worker admission gate stops the build before any SecureAgent is applied."""
        result = self.run_tool("rebuild.sh", STUB_GATE_EXIT="1")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("worker admission gate failed; no SecureAgent applied", result.stderr)
        self.assertNotIn("kind: SecureAgent", self.read("applies.log") if (self.state / "applies.log").exists() else "")

    def test_skills_failure_stops_before_agents_and_does_not_publish_state(self):
        result = self.run_tool("rebuild.sh", STUB_SKILLS_FAILURE="1")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.steps_run(result), STEPS[:STEPS.index("skills") + 1])
        self.assertFalse(self.kro_state("kagent-lab").exists())
        retry = self.run_tool("rebuild.sh", "--cluster", "kagent-lab", "--from", "skills")
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertTrue(self.kro_state("kagent-lab").is_file())

    def test_skills_change_reapplies_kro_and_publishes_new_digest(self):
        first = self.run_tool("rebuild.sh")
        self.assertEqual(first.returncode, 0, first.stderr)
        state = self.kro_state("kagent-lab")
        initial = re.search(r"^SKILLS_OCI_REF=(.+)$", state.read_text(), re.M).group(1)
        skill = next((self.repo / "examples/gitops/skills").rglob("SKILL.md"))
        with skill.open("a") as handle:
            handle.write("\nUpdated skill content.\n")
        before = len(self.calls())
        repair = self.run_tool("rebuild.sh", "--cluster", "kagent-lab", "--only", "skills")
        self.assertEqual(repair.returncode, 0, repair.stderr)
        self.assertNotIn(initial, state.read_text())
        calls = self.calls()[before:]
        self.assertTrue(any(c[0] == "helm" and "--install" in c and "kro" in c for c in calls))
        self.assertTrue(any("rollout" in c and "deployment/uk8s-skills-registry" in c for c in calls))
        self.assert_no_violations()

    def test_gateway_class_timeout_stops_before_model_route(self):
        result = self.run_tool("rebuild.sh", STUB_BLOCKED_WAIT="gatewayclass/agentgateway")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.steps_run(result), STEPS[:STEPS.index("model-route")])
        self.assertIn("GatewayClass was not Accepted", result.stderr)

    def test_real_admission_script_fails_when_type_checking_never_finishes(self):
        self.set_state(["kagent-lab"])
        shutil.copyfile(ROOT / "scripts/admission/up.sh", self.repo / "scripts/admission/up.sh")
        shutil.copytree(ROOT / "policies/admission", self.repo / "policies/admission")
        sleep = self.tmp / "bin/sleep"
        sleep.write_text("#!/usr/bin/env bash\nexit 0\n")
        sleep.chmod(0o755)
        result = self.run_tool("rebuild.sh", "--cluster", "kagent-lab", "--only", "admission",
                               STUB_ADMISSION_PENDING="1")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("admission policy type-checking did not finish", result.stderr)
        self.assert_no_violations()

    def test_replica_only_repair_invalidates_observability_marker(self):
        self.assertEqual(self.run_tool("rebuild.sh").returncode, 0)
        repaired = self.run_tool("rebuild.sh", "--cluster", "kagent-lab", "--only", "replica", FORCE="1")
        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        (self.state / "scripts.log").write_text("")
        result = self.run_tool("rebuild.sh", "--cluster", "kagent-lab", "--only", "observability")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("scripts/observability/up.sh", self.read("scripts.log"))

    def test_base_smoke_stops_when_one_port_forward_fails(self):
        self.assertEqual(self.run_tool("rebuild.sh").returncode, 0)
        shutil.copyfile(ROOT / "cluster/smoke.sh", self.repo / "cluster/smoke.sh")
        result = self.run_tool("smoke.sh", CLUSTER="kagent-lab", STUB_FORWARD_FAILURE="1")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("FAIL gateway: metrics port-forward", result.stdout)
        self.assert_no_violations()

    def test_agent_timeout_stops_before_smoke_and_attack(self):
        result = self.run_tool("rebuild.sh", STUB_AGENT_TIMEOUT="1")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.steps_run(result), STEPS[:STEPS.index("agents") + 1])

    def test_proof_settings_context_mismatch_stops_before_creation(self):
        printed = self.run_tool("proof-settings.sh", "other-proof")
        self.fill_settings(printed.stdout)
        result = self.run_tool("rebuild.sh", "--prove-as", "named-proof", STUB_CLUSTER="named-proof")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("expected kind-named-proof", result.stderr)
        self.assertEqual(self.mutations(self.calls()), [])

    def test_proof_build_beside_the_live_cluster(self):
        self.set_state(["kagent-lab"])
        env = {"STUB_CLUSTER": "kagent-proof"}
        low = self.run_tool("rebuild.sh", "--prove-as", "kagent-proof", STUB_GIB="11", **env)
        self.assertNotEqual(low.returncode, 0)
        self.assertIn("12 GiB", low.stderr)
        self.assertEqual(self.mutations(self.calls()), [])
        result = self.run_tool("rebuild.sh", "--prove-as", "kagent-proof", STUB_GIB="13", **env)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(self.steps_run(result), STEPS)
        creates = [c for c in self.calls() if c[:3] == ["kind", "create", "cluster"]]
        self.assertEqual([c[4] for c in creates], ["kagent-proof"])
        self.assertFalse([c for c in self.calls() if c[:3] == ["kind", "delete", "cluster"]])
        self.assertFalse([c for c in self.calls() if c[0] == "docker" and "kagent-lab-control-plane" in c])
        self.assertNotIn("kind-kagent-lab ", self.read("scripts.log"))
        self.assert_no_violations()
        # A second proof run repairs the proof cluster and changes nothing.
        before = len(self.calls())
        again = self.run_tool("rebuild.sh", ALLOW_SECOND_CLUSTER="kagent-proof", STUB_GIB="13", **env)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.mutations(self.calls()[before:]), [])
        self.assert_no_violations()

    def test_real_tools_run_by_default_and_real_tools_0_skips_them(self):
        # RT-01 grants the example agents uk8s-k8s-reader-mcp: without the tools step the KRO proof saw 503 (VM 202).
        result = self.run_tool("rebuild.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("tools", self.steps_run(result))
        self.assertIn("scripts/real-tools/install.sh", self.read("scripts.log"))
        self.set_state([])
        (self.state / "scripts.log").write_text("")
        skipped = self.run_tool("rebuild.sh", REAL_TOOLS="0", FORCE="1")
        self.assertEqual(skipped.returncode, 0, skipped.stderr)
        self.assertNotIn("tools", self.steps_run(skipped))

    def test_proof_build_beside_a_running_cluster_needs_inotify_instances(self):
        # VM 202, 2026-11-28: at 128 instances the second kind control plane never answered.
        self.set_state(["kagent-lab"])
        env = {"STUB_CLUSTER": "kagent-proof", "STUB_GIB": "20"}
        low = self.run_tool("rebuild.sh", "--prove-as", "kagent-proof",
                            INOTIFY_INSTANCES_FILE=str(self.inotify_file("128")), **env)
        self.assertNotEqual(low.returncode, 0)
        self.assertIn("max_user_instances is 128", low.stderr)
        self.assertEqual(self.mutations(self.calls()), [])
        ok = self.run_tool("rebuild.sh", "--prove-as", "kagent-proof",
                           INOTIFY_INSTANCES_FILE=str(self.inotify_file("512")), **env)
        self.assertEqual(ok.returncode, 0, ok.stderr)

    def test_proof_rerun_uses_the_normal_memory_floor(self):
        # Creating the proof cluster needs 12 GiB; re-running on it (its memory already in use) needs MIN_AVAILABLE_GIB.
        env = {"STUB_CLUSTER": "kagent-proof"}
        first = self.run_tool("rebuild.sh", "--prove-as", "kagent-proof", STUB_GIB="13", **env)
        self.assertEqual(first.returncode, 0, first.stderr)
        again = self.run_tool("rebuild.sh", "--prove-as", "kagent-proof", STUB_GIB="10", **env)
        self.assertEqual(again.returncode, 0, again.stderr)
        low = self.run_tool("rebuild.sh", "--prove-as", "kagent-proof", STUB_GIB="7", **env)
        self.assertNotEqual(low.returncode, 0)
        self.assertIn("at least 8 GiB", low.stderr)
        fresh = self.run_tool("rebuild.sh", "--prove-as", "other-proof", STUB_GIB="10", STUB_CLUSTER="other-proof")
        self.assertNotEqual(fresh.returncode, 0)
        self.assertIn("12 GiB", fresh.stderr)

    def test_proof_build_refuses_a_cluster_it_did_not_create(self):
        self.set_state(["kagent-lab"])
        result = self.run_tool("rebuild.sh", "--prove-as", "kagent-lab", STUB_GIB="20")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not created as a proof build", result.stderr)
        self.assertEqual(self.mutations(self.calls()), [])

    def test_proof_build_refuses_a_third_cluster(self):
        self.set_state(["kagent-lab", "kagent-lab-prev"])
        result = self.run_tool("rebuild.sh", "--prove-as", "kagent-proof", STUB_GIB="20", STUB_CLUSTER="kagent-proof")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("one other running kind cluster", result.stderr)
        self.assertEqual(self.mutations(self.calls()), [])

    def test_proof_build_ignores_stopped_clusters(self):
        # A lab VM may keep exited kind clusters; they hold no memory, are not the live cluster and are never touched.
        self.set_state(["old-a", "old-b"], {"stopped": ["old-a", "old-b"]})
        result = self.run_tool("rebuild.sh", "--prove-as", "kagent-proof", "--only", "cluster", STUB_GIB="20",
                               STUB_CLUSTER="kagent-proof")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("stopped, untouched: old-a old-b", result.stdout)
        self.assertEqual([c[4] for c in self.calls() if c[:3] == ["kind", "create", "cluster"]], ["kagent-proof"])
        self.assertFalse([c for c in self.calls() if any("old-" in a and "label=" not in a for a in c)])
        self.assert_no_violations()
        # Two running others still refuse; one running plus one stopped is allowed.
        self.set_state(["old-a", "old-b"], {"stopped": []})
        before = len(self.calls())
        refused = self.run_tool("rebuild.sh", "--prove-as", "kagent-proof", STUB_GIB="20", STUB_CLUSTER="kagent-proof")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("one other running kind cluster", refused.stderr)
        self.assertEqual(self.mutations(self.calls()[before:]), [])

    def test_destroy_refuses_without_yes_or_a_name(self):
        self.set_state(["kagent-lab", "kagent-proof"])
        result = self.run_tool("destroy.sh", "--cluster", "kagent-proof")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--yes", result.stderr)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.run_tool("destroy.sh", "--yes").returncode, 2)
        self.assertEqual(self.calls(), [])

    def test_destroy_deletes_only_the_named_cluster(self):
        self.set_state(["kagent-lab", "kagent-proof"])
        result = self.run_tool("destroy.sh", "--cluster", "kagent-proof", "--yes", STUB_CLUSTER="kagent-proof")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.mutations(self.calls()), ["kind delete cluster --name kagent-proof"])
        self.assertEqual(json.loads((self.state / "state.json").read_text())["clusters"], ["kagent-lab"])
        self.assert_no_violations()

    def test_destroy_refuses_a_swapped_context(self):
        self.set_state(["kagent-lab"], {"context_points": {"kind-kagent-lab": "kind-stub-alias-target"}})
        result = self.run_tool("destroy.sh", "--cluster", "kagent-lab", "--yes")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.mutations(self.calls()), [])


# kubectl or helm as a command word: at the start of a command, after a pipe, &&, ||, ;, {, $( or an array "(".
COMMAND = re.compile(r"(?:^|[|;&({]|\bthen|\bdo|\belse)\s*(kubectl|helm)\b")


class ExplicitContextEverywhere(unittest.TestCase):
    """Static: every kubectl or helm command in cluster/, scripts/replica and scripts/kro names its context."""

    def test_every_kubectl_and_helm_call_names_a_context(self):
        problems = []
        files = sorted((ROOT / "cluster").glob("*.sh")) + sorted((ROOT / "scripts/replica").glob("*.sh")) \
            + sorted((ROOT / "scripts/kro").rglob("*.sh"))
        self.assertGreater(len(files), 5)
        for path in files:
            text = path.read_text().replace("\\\n", " ")
            for number, line in enumerate(text.splitlines(), 1):
                if line.lstrip().startswith("#") or re.match(r"\s*for\b", line) or "command -v" in line:
                    continue
                for match in COMMAND.finditer(line):
                    rest = line[match.end():]
                    if re.match(r"\s+config\s+(current-context|use-context)\b", rest):
                        continue
                    if "--context" not in rest and "--kube-context" not in rest:
                        problems.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
        self.assertEqual(problems, [])

    def test_kro_install_version_matches_the_lock(self):
        lock = json.loads((ROOT / "versions.lock.json").read_text())["components"]["kro"]["version"]
        self.assertIn(f"KRO_VERSION={lock.lstrip('v')}\n", (ROOT / "scripts/kro/install.sh").read_text())

    def test_cluster_files_hard_code_no_version(self):
        for path in sorted((ROOT / "cluster").rglob("*")):
            if path.is_file() and path.suffix in (".sh", ".yaml", ".env", ".tmpl"):
                text = path.read_text()
                self.assertIsNone(re.search(r"(?<![0-9.])v?[0-9]+\.[0-9]+\.[0-9]+(?![0-9.])", text), f"{path}: version literal")
                self.assertNotRegex(text, r"sha256:[0-9a-f]{64}", path)


if __name__ == "__main__":
    unittest.main()
