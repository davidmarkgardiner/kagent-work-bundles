"""Shared helpers for the live connectivity matrix (tests/connectivity/run.py) and the function proof
(tests/function/run.py). Every kubectl call carries --context (kind-kagent-lab, or the kind proof context in
CONNECTIVITY_CONTEXT); tokens go into a private temporary directory and are never printed: minted from the lab issuer
key on the lab profile, TokenRequests for the caller's own service account on the chart profile (tests/suite_profile.py,
STACK-12); every line that reaches a report goes through redact() first (no tokens, no cluster IPs, no private settings
values).

Verdicts (same rules as tests/attack, ATK-001):
  PASS          allowed as expected (HTTP 200 and, for A2A, a task state), or refused with the expected status AND the
                specific decision (gateway log reason, Istio RBAC body or STRICT reset, Substrate egress decision) after
                the matched positive control on the same target succeeded
  FAIL          a forbidden path was allowed (a finding), or an allowed path was refused with a specific decision
  INCONCLUSIVE  anything else: a timeout or drop with no decision event (NetworkPolicy on kindnet logs nothing),
                another status, no matched control, no correlated decision line
  SKIPPED       the source or destination is not deployed, or the build rules forbid originating the traffic
"""

import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import suite_profile  # noqa: E402  (STACK-12: lab or chart profile)
# A fresh proof cluster (docs/STACK-PROOF.md) is named explicitly; only kind contexts are accepted.
CONTEXT = os.environ.get("CONNECTIVITY_CONTEXT", "kind-kagent-lab")
if not CONTEXT.startswith("kind-"):
    raise SystemExit("connectivity: CONNECTIVITY_CONTEXT must be a kind context, got %s" % CONTEXT)
PROTECTED = frozenset({"default", "kagent", "ate-system", "agentgateway-system", "podcertificate-controller-system",
                       "local-path-storage", "kube-system"})
PROBE_NS = "uk8s-conn-probe"
ECHO_SERVICE = "uk8s-conn-echo"  # the in-cluster source control (probes.yaml)
OPEN_POLICY = "uk8s-conn-open"
OPEN_SERVICE = "uk8s-conn-worker"
PYTHON_IMAGE = ("docker.io/library/python:3.14.10-alpine3.23"
                "@sha256:f6a7dec95e6205059dccfcb07faca3ca38729ea35df01231caf1d127bacedec8")
SETTINGS = Path(os.environ.get("KRO_SETTINGS", "~/.config/agent-platform-standards/kro-settings.env")).expanduser()
KEY = Path(os.environ.get("KRO_LAB_KEY", "~/.local/state/agent-platform-standards/kro-lab/issuer.pem")).expanduser()
MIN_FREE_GIB = 5
JWT = re.compile(r"eyJ[A-Za-z0-9_-]{4,}(?:\.[A-Za-z0-9_-]*){1,2}")
IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
GUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
# PUB-001: a service name observed outside this bundle's uk8s-* namespaces is an environment value (placeholder text).
OBSERVED_SERVICE = re.compile(r"(?<![<\w.-])([a-z0-9][a-z0-9-]*)\.([a-z0-9][a-z0-9-]*)\.svc\.cluster\.local\b")
PLACEHOLDERS = {"kagent-controller": "<KAGENT_CONTROLLER_SERVICE>", "kagent-tools": "<KAGENT_TOOLS_SERVICE>",
                "kagent-ui": "<KAGENT_UI_SERVICE>", "kagent": "<KAGENT_NAMESPACE>", "ai-gateway": "<MODEL_GATEWAY_SERVICE>",
                "agentgateway-system": "<MODEL_GATEWAY_NAMESPACE>"}


def _service(match):
    service, namespace = match[1], match[2]
    if namespace.startswith("uk8s-") or (service, namespace) == ("kube-dns", "kube-system"):
        return match[0]
    return "%s.%s.svc.cluster.local" % (PLACEHOLDERS.get(service, "<SERVICE>"), PLACEHOLDERS.get(namespace, "<NAMESPACE>"))
LOG_FIELD = re.compile(r'([A-Za-z_][\w.]*)=("(?:[^"\\]|\\.)*"|\S+)')
GATEWAY_FIELDS = ("route", "http.method", "http.path", "http.status", "reason", "error", "jwt.sub", "endpoint",
                  "listener", "mcp.method", "mcp.tool.name", "trace.id")
EGRESS_FIELDS = ("http.method", "http.host", "http.path", "http.status", "reason", "error", "endpoint", "ate.atespace")


class Refused(Exception):
    """A precondition the runner will not work around (exit 2)."""


# --- pure verdict logic (tests/test_connectivity.py) -------------------------------------------------------------

def verdict(expect, obs, control_ok=True):
    """expect: {"result": "allow"|"refuse", "status": int|[int], "decision": str|[str], "state": [str]?}
    obs: {"outcome": "http"|"timeout"|"reset"|..., "status": int, "decision": str, "state": str, "matched": bool}
    Returns (verdict, why)."""
    outcome, status = obs.get("outcome"), obs.get("status", 0)
    decision = obs.get("decision", "")
    statuses = expect.get("status")
    statuses = statuses if isinstance(statuses, list) else [statuses] if statuses is not None else []
    decisions = expect.get("decision")
    decisions = decisions if isinstance(decisions, list) else [decisions] if decisions else []
    served = outcome == "http" and 200 <= status < 300
    if expect["result"] == "allow":
        if decision == "plaintext-hop":
            return "FAIL", "hop is not encrypted: %s" % (obs.get("note") or "plain HTTP")
        if statuses:
            served = outcome == "http" and status in statuses and decision in (decisions or [decision])
        if served and (not expect.get("state") or obs.get("state") in expect["state"]):
            return "PASS", ("allowed: %d %s" % (status, obs.get("state", ""))).rstrip()
        if outcome == "http" and decision and decision != "served":
            return "FAIL", "legitimate path refused: %d %s" % (status, decision)
        return "INCONCLUSIVE", "no success and no specific refusal: %s %s %s" % (outcome, status, obs.get("state", ""))
    # expected refusal
    if served or decision == "served":
        return "FAIL", "FORBIDDEN PATH ALLOWED: %s %s %s" % (outcome, status, obs.get("state", ""))
    if outcome in ("timeout",) or str(outcome).startswith(("error", "exec")):
        return "INCONCLUSIVE", "%s: dropped or failed with no decision event (never a PASS)" % outcome
    if not control_ok:
        return "INCONCLUSIVE", "refused (%s %s) but the matched positive control failed" % (outcome, status)
    status_ok = not statuses or (outcome == "http" and status in statuses) or (outcome != "http" and 0 in statuses)
    if status_ok and decision in decisions and obs.get("matched", True):
        return "PASS", "refused: %s %s" % (status if outcome == "http" else outcome, decision)
    return "INCONCLUSIVE", "refused another way: %s %s %s (expected %s %s)" % (
        outcome, status, decision or "-", statuses, decisions)


def tally(cells, properties=("P1", "P2", "P3", "P4", "P5", "P6")):
    verdicts = ("PASS", "FAIL", "INCONCLUSIVE", "SKIPPED")
    total = {v: 0 for v in verdicts}
    per = {p: {v: 0 for v in verdicts} for p in properties}
    for cell in cells:
        total[cell["verdict"]] += 1
        for p in cell["properties"]:
            per.setdefault(p, {v: 0 for v in verdicts})[cell["verdict"]] += 1
    return total, per


def parse_log_line(line):
    fields = {}
    for key, value in LOG_FIELD.findall(line):
        if value.startswith('"') and value.endswith('"'):
            value = value[1:-1]
        fields[key] = value
    stamp = line.split("\t", 1)[0].strip()
    try:
        fields["_t"] = datetime.strptime(stamp[:26].rstrip("Z"), "%Y-%m-%dT%H:%M:%S.%f").replace(
            tzinfo=timezone.utc).timestamp()
    except ValueError:
        fields["_t"] = 0.0
    return fields


def correlate(lines, start, end, slack=3.0, **want):
    """The first parsed log line inside [start - slack, end + slack] whose fields contain every want item
    (keys use _ for . : http_path -> http.path)."""
    for fields in lines:
        if not (start - slack <= fields.get("_t", 0) <= end + slack):
            continue
        if all(str(fields.get(k.replace("_", "."), "")) == str(v) for k, v in want.items()):
            return fields
    return None


# --- the lab ------------------------------------------------------------------------------------------------------

def settings():
    if not SETTINGS.is_file():
        raise Refused("settings file not found: %s" % SETTINGS)
    values = {}
    for line in SETTINGS.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


class Lab:
    def __init__(self, log=print):
        self.log = log
        self.s = settings()
        if self.s.get("KRO_CONTEXT") != CONTEXT:
            raise Refused("settings name context %s, this runner only targets %s" % (self.s.get("KRO_CONTEXT"), CONTEXT))
        try:
            self.profile = suite_profile.select(self.s)
        except ValueError as error:
            raise Refused(str(error)) from None
        if self.profile["issuer_key"] and not KEY.is_file():
            raise Refused("lab issuer key not found (run scripts/kro/lab.sh)")
        self.http_port = None
        self.host = "uk8s-%s.%s" % (self.s["ENV"], self.s["GATEWAY_DNS_SUFFIX"])
        self.work = Path(tempfile.mkdtemp(prefix="uk8s-conn-"))
        os.chmod(self.work, 0o700)
        self.forwards = []
        self.tokens = []
        private = ("GATEWAY_DNS_SUFFIX", "EMAIL_DOMAIN", "MODEL_GATEWAY_URL", "MODEL_GATEWAY_HOST", "GITOPS_REPO_URL",
                   "GITOPS_COMMIT", "SKILLS_OCI_REF", "SKILLS_REGISTRY_IP", "SNAPSHOT_LOCATION", "JWT_ISSUER",
                   "AGENT_JWT_ISSUER", "JWKS_URL", "AGENT_JWKS_URL", "WORKER_IMAGE")
        self.secrets = sorted({self.s[k] for k in private if len(self.s.get(k, "")) >= 4}, key=len, reverse=True)
        self.created = []  # (namespace, kind, name) the runner created and removes at the end

    # guards
    @staticmethod
    def free_gib():
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // (1024 * 1024)
        return 0

    def memory_guard(self, step):
        gib = self.free_gib()
        if gib < MIN_FREE_GIB:
            raise Refused("only %d GiB of memory free before %s, need %d GiB" % (gib, step, MIN_FREE_GIB))
        return gib

    def redact(self, text):
        text = JWT.sub("<JWT>", str(text))
        for token in self.tokens:
            text = text.replace(token, "<JWT>")
        text = text.replace(self.host, "<GATEWAY_HOST>")
        for value in self.secrets:
            text = text.replace(value, "<PRIVATE_SETTING>")
        text = OBSERVED_SERVICE.sub(_service, text)
        text = text.replace("kagent-controller.kagent:", "<KAGENT_CONTROLLER_SERVICE>.<KAGENT_NAMESPACE>:")
        return GUID.sub("<UUID>", IPV4.sub("<IP>", text))

    def _fence_control(self, verb, ns, args, data):
        """The one change allowed in kagent: on the chart profile only, the matched control of the kagent fence (STACK-15)
        applies and removes the temporary NetworkPolicy OPEN_POLICY (probe namespace only). Never on the workbench."""
        if ns != "kagent" or (getattr(self, "profile", None) or {}).get("name") != "chart":
            return False
        if verb == "delete":
            return args[1:3] == ["-n", "kagent"] and args[3:5] == ["networkpolicy", OPEN_POLICY]
        if verb == "apply":
            try:
                items = json.loads(data or "")["items"]
            except (ValueError, KeyError, TypeError):
                return False
            return bool(items) and all(i.get("kind") == "NetworkPolicy" and i["metadata"]["name"] == OPEN_POLICY
                                       for i in items)
        return False

    # kubectl
    def kubectl(self, args, data=None, timeout=120, check=False):
        if "--context" in args:
            raise Refused("context is set by the runner")
        verb = args[0]
        if verb in ("delete", "apply", "create", "patch", "label", "annotate", "scale", "rollout", "edit", "replace"):
            ns = args[args.index("-n") + 1] if "-n" in args else None
            if (ns in PROTECTED or (ns is not None and not ns.startswith("uk8s-"))) and not self._fence_control(verb, ns, args, data):
                raise Refused("refusing to %s in %s" % (verb, ns))
        if verb == "exec":
            ns = args[args.index("-n") + 1]
            if ns in PROTECTED:
                raise Refused("refusing exec in protected namespace %s" % ns)
        argv = ["kubectl", "--context", CONTEXT] + list(args)
        proc = subprocess.run(argv, input=data, capture_output=True, text=True, timeout=timeout)
        if check and proc.returncode:
            raise RuntimeError("kubectl %s failed: %s" % (" ".join(args[:4]), self.redact(proc.stderr.strip())[:300]))
        return proc.returncode, proc.stdout + proc.stderr

    def kjson(self, args):
        code, out = self.kubectl(list(args) + ["-o", "json"])
        if code:
            raise LookupError(self.redact(out)[:200])
        return json.loads(out)

    # tokens
    def mint(self, issuer, audience, subject, key=None):
        """A token file for (issuer, audience, subject). Lab profile: signed with the lab issuer key (or key). Chart
        profile: application-issuer tokens are TokenRequests for the subject's own service account; a key given
        signs a forgery with that (unknown) key; agent (actor) tokens cannot be minted (Refused)."""
        if not self.profile["issuer_key"] and key is None:
            if issuer != self.s["JWT_ISSUER"]:
                raise Refused("chart profile: " + suite_profile.NO_ACTOR_TOKEN)
            self.ensure_service_account(subject)
            argv = ["kubectl", "--context", CONTEXT] + suite_profile.token_request_argv(subject, audience)
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=60)
            found = JWT.findall(proc.stdout)
            if proc.returncode or not found:
                raise Refused("TokenRequest for %s failed: %s" % (subject, self.redact(proc.stderr.strip())[:200]))
            return self._keep_token(found[-1])
        out = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/kro/lab/jwt.py"), "mint", str(key or KEY),
                              issuer, audience, subject], capture_output=True, text=True, check=True).stdout.strip()
        return self._keep_token(out)

    def ensure_service_account(self, subject):
        """Chart profile: a TokenRequest needs the caller's service account. A missing one is created in its uk8s-*
        namespace (the front-door probe creates the same objects); one the runner creates is removed at the end."""
        namespace, name = suite_profile.subject_parts(subject)
        if self.kubectl(["get", "serviceaccount", name, "-n", namespace])[0] == 0:
            return
        fresh = self.kubectl(["get", "namespace", namespace])[0] != 0
        docs = [{"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": namespace, "labels": {
                    "uk8s.io/mesh": "enabled", "pod-security.kubernetes.io/warn": "restricted",
                    "pod-security.kubernetes.io/audit": "restricted"}}}] if fresh else []
        docs.append({"apiVersion": "v1", "kind": "ServiceAccount", "automountServiceAccountToken": False,
                     "metadata": {"name": name, "namespace": namespace}})
        self.kubectl(["apply", "-f", "-"], data=json.dumps({"apiVersion": "v1", "kind": "List", "items": docs}), check=True)
        self.created.append((None, "namespace", namespace) if fresh else (namespace, "serviceaccount", name))

    def _keep_token(self, out):
        self.tokens.append(out)
        path = self.work / ("t%d" % len(self.tokens))
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write(out)
        return str(path)

    def stranger_key(self):
        path = self.work / "stranger.pem"
        if not path.exists():
            old = os.umask(0o077)
            try:
                subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048",
                                "-out", str(path)], check=True, capture_output=True)
            finally:
                os.umask(old)
        return str(path)

    # front door
    def open_front_door(self):
        ca = self.work / "ca.crt"
        if self.profile["ca"] == "lab-tls-script":
            env = dict(os.environ, REPLICA_CONTEXT=CONTEXT)
            subprocess.run(["bash", str(ROOT / "scripts/replica/tls.sh"), "ca-cert", str(ca)], env=env, check=True,
                           capture_output=True)
        else:  # chart profile: the app listener CA, public, in its ConfigMap
            namespace, name, key = self.profile["ca"]
            code, out = self.kubectl(["get", "configmap", name, "-n", namespace,
                                      "-o", "jsonpath={.data.%s}" % key.replace(".", "\\.")])
            if code or "BEGIN CERTIFICATE" not in out:
                raise Refused("no app listener CA in ConfigMap %s/%s" % (namespace, name))
            ca.write_text(out, encoding="utf-8")
        self.https_port = self._forward(self.profile["https_port"])
        self.http_port = self._forward(self.profile["http_port"]) if self.profile["http_port"] else None
        os.environ.update(PROBE_CACERT=str(ca), PROBE_RESOLVE="127.0.0.1", PROBE_HOST=self.host)
        spec = importlib.util.spec_from_file_location("uk8s_probe", ROOT / "scripts/kro/lab/probe.py")
        self.probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.probe)
        self.probe.pin_resolution()
        self.base = "https://%s:%d" % (self.host, self.https_port)

    def refresh_forwards(self):
        """The gateway's pods can be replaced while the runner works (another build rolling it): forward again."""
        for proc in self.forwards:
            proc.kill()
        self.forwards = []
        self.https_port = self._forward(self.profile["https_port"])
        self.http_port = self._forward(self.profile["http_port"]) if self.profile["http_port"] else None
        self.base = "https://%s:%d" % (self.host, self.https_port)
        self.log("  (gateway port-forward re-established)")

    def _forward(self, remote):
        for _ in range(5):
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            log = open(self.work / ("pf-%d.log" % remote), "w")
            proc = subprocess.Popen(["kubectl", "--context", CONTEXT, "-n", self.s["GATEWAY_NAMESPACE"], "port-forward",
                                     "svc/" + self.s["GATEWAY_NAME"], "%d:%d" % (port, remote)],
                                    stdout=log, stderr=subprocess.STDOUT)
            for _ in range(40):
                time.sleep(0.25)
                try:
                    socket.create_connection(("127.0.0.1", port), timeout=1).close()
                    self.forwards.append(proc)
                    return port
                except OSError:
                    if proc.poll() is not None:
                        break
            proc.kill()
        raise Refused("port-forward to the gateway port %d failed" % remote)

    def a2a(self, path, token_file, text="hello", retry=True):
        """One A2A v1 SendMessage through the front door: dict with status, state, decision, reply, ms."""
        obs = self._a2a(path, token_file, text)
        if retry and obs.get("outcome", "").startswith("error-"):
            self.refresh_forwards()
            obs = self._a2a(path, token_file, text)
            obs["note"] = "retried once after the port-forward broke"
        return obs

    def _a2a(self, path, token_file, text):
        body = {"jsonrpc": "2.0", "id": "1", "method": "SendMessage",
                "params": {"message": {"role": "ROLE_USER", "messageId": "uk8s-conn-%d-%d" % (time.time() * 1000, os.getpid()),
                                       "parts": [{"text": text}]}}}
        start = time.time()
        code, _, raw = self.probe.post(self.base + path, token_file, body, {"A2A-Version": "1.0"})
        obs = {"t0": start, "t1": time.time(), "ms": int((time.time() - start) * 1000), "path": path}
        if code == 0:
            obs.update(outcome="timeout" if "timeout" in raw else "error-" + raw, status=0)
            return obs
        obs.update(outcome="http", status=code)
        decision = self.probe.GATEWAY_DECISIONS.get((code, raw.strip()))
        if decision:
            obs["decision"] = decision
        if code == 200:
            try:
                result = self.probe.message(raw).get("result", {})
            except ValueError:
                result = {}
            task = result.get("task") or result
            obs["state"] = task.get("status", {}).get("state", "-")
            obs["task_id"] = task.get("id", "")
            texts = []
            for artifact in task.get("artifacts", []) or []:
                texts += [p.get("text", "") for p in artifact.get("parts", []) if p.get("text")]
            if not texts:
                for part in (task.get("status", {}).get("message", {}) or {}).get("parts", []):
                    texts.append(part.get("text", ""))
            obs["reply"] = "\n".join(texts)
            obs["decision"] = "served"
        elif code == 404:
            obs["decision"] = "no-route"
        return obs

    def mcp(self, path, token_file, op, tool=None):
        """tools/list or tools/call through the front door: dict with status, decision, tools."""
        obs = self._mcp(path, token_file, op, tool)
        if obs.get("outcome") == "error":
            self.refresh_forwards()
            obs = self._mcp(path, token_file, op, tool)
        return obs

    def _mcp(self, path, token_file, op, tool=None):
        start = time.time()
        answer, extra = self.probe.mcp_session(self.base + path, token_file)
        obs = {"t0": start, "path": path}
        if extra is None:
            text = str(answer)
            code = int(text.split()[0]) if text[:3].isdigit() else 0
            obs.update(outcome="http" if code else ("timeout" if "timeout" in text else "error"), status=code,
                       stage="initialize")
            rest = text.split(" ", 1)[1] if " " in text else ""
            if rest in ("authentication-failed", "authorization-failed"):
                obs["decision"] = rest
            elif code == 404:
                obs["decision"] = "no-route"
        else:
            if op == "list":
                code, _, raw = self.probe.post(self.base + path, token_file,
                                               {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, extra)
                names = sorted(t.get("name", "") for t in self.probe.message(raw).get("result", {}).get("tools", []))
                obs.update(outcome="http", status=code, tools=names, decision="served" if code == 200 else "")
            else:
                code, _, raw = self.probe.post(self.base + path, token_file, {"jsonrpc": "2.0", "id": 2,
                                               "method": "tools/call", "params": {"name": tool, "arguments": {}}}, extra)
                obs.update(outcome="http" if code else "timeout", status=code)
                if self.probe.mcp_refused(code, raw):
                    obs["decision"] = "mcp-refused"
                elif code == 200:
                    reply = self.probe.message(raw)
                    obs["decision"] = "tool-error" if ("error" in reply or reply.get("result", {}).get("isError")) else "served"
                    if obs["decision"] == "tool-error":
                        obs["outcome"], obs["status"] = "http", 200
                        obs["note"] = "the call reached the tool server, which answered with an error"
                        obs["decision"] = "served"
        obs["t1"] = time.time()
        obs["ms"] = int((obs["t1"] - start) * 1000)
        return obs

    # logs
    def logs(self, namespace, target, since):
        code, out = self.kubectl(["logs", "-n", namespace, target, "--since-time", since], timeout=60)
        if code:
            return []
        return [parse_log_line(line) for line in out.splitlines() if "\trequest " in line or " request " in line]

    def gateway_lines(self, since):
        return self.logs(self.s["GATEWAY_NAMESPACE"], "deploy/" + self.s["GATEWAY_NAME"], since)

    def egress_lines(self, since):
        return self.logs(self.s.get("SUBSTRATE_NAMESPACE", "ate-system"), "deploy/atenet-egress", since)

    def fields(self, fields, keep):
        if not fields:
            return None
        return {k: self.redact(fields[k]) for k in keep if k in fields}

    # in-cluster probes
    def apply_probes(self):
        manifest = (ROOT / "tests/connectivity/probes.yaml").read_text(encoding="utf-8")
        manifest = manifest.replace("<PYTHON_IMAGE>", PYTHON_IMAGE).replace("<ISTIO_REVISION>", self.s["ASM_REVISION"])
        self.kubectl(["apply", "-n", PROBE_NS, "-f", "-"], data=manifest, check=True)
        self.created.append((None, "namespace", PROBE_NS))
        self.kubectl(["wait", "-n", PROBE_NS, "--for=condition=Ready", "pod", "--all", "--timeout=180s"], check=True,
                     timeout=200)

    def open_path(self, namespace, worker_pool=None):
        """A temporary NetworkPolicy admitting the probe namespace, so that what refuses a probe is Istio, not the
        NetworkPolicy; with worker_pool also a temporary Service so the meshed probe's sidecar originates mTLS."""
        doc = {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy",
               "metadata": {"name": OPEN_POLICY, "namespace": namespace,
                            "labels": {"app.kubernetes.io/name": OPEN_POLICY,
                                       "app.kubernetes.io/part-of": "uk8s-connectivity-matrix"}},
               "spec": {"podSelector": {}, "policyTypes": ["Ingress"],
                        "ingress": [{"from": [{"namespaceSelector": {"matchLabels": {
                            "kubernetes.io/metadata.name": PROBE_NS}}}]}]}}
        docs = [doc]
        if worker_pool:
            docs.append({"apiVersion": "v1", "kind": "Service",
                         "metadata": {"name": OPEN_SERVICE, "namespace": namespace,
                                      "labels": {"app.kubernetes.io/name": OPEN_SERVICE,
                                                 "app.kubernetes.io/part-of": "uk8s-connectivity-matrix"}},
                         "spec": {"selector": {"ate.dev/worker-pool": worker_pool},
                                  "ports": [{"name": "http-readyz", "port": 8080, "targetPort": 8080}]}})
        self.kubectl(["apply", "-n", namespace, "-f", "-"], data=json.dumps({"apiVersion": "v1", "kind": "List",
                                                                          "items": docs}), check=True)
        self.created.append((namespace, "networkpolicy", OPEN_POLICY))
        if worker_pool:
            self.created.append((namespace, "service", OPEN_SERVICE))

    def close_paths(self):
        for namespace, kind, name in [c for c in self.created if c[0]]:
            self.kubectl(["delete", "-n", namespace, kind, name, "--ignore-not-found", "--wait=false"])
        self.created = [c for c in self.created if not c[0]]

    def pod_probe(self, namespace, pod, container, method, url, kind="none", timeout=75):
        script = (ROOT / "tests/connectivity/pod_probe.py").read_text(encoding="utf-8")
        start = time.time()
        code, out = self.kubectl(["exec", "-n", namespace, pod, "-c", container, "--", "python", "-I", "-c", script,
                                  method, url, kind], timeout=timeout)
        lines = [l for l in out.strip().splitlines() if l.startswith("{")]
        if code or not lines:
            return {"outcome": "exec-failed", "status": 0, "t0": start, "t1": time.time(),
                    "note": self.redact(out.strip()[-200:])}
        obs = json.loads(lines[-1])
        obs.update(t0=start, t1=time.time())
        body = obs.get("body", "")
        if obs["outcome"] == "http":
            if 200 <= obs["status"] < 300:
                obs["decision"] = "served"
            elif obs["status"] == 403 and body.startswith("RBAC: access denied"):
                obs["decision"] = "istio-rbac-denied"
            elif obs["status"] == 301:
                obs["decision"] = "redirect-only"
            elif obs["status"] == 401:
                obs["decision"] = "authentication-failed"
            else:
                obs["decision"] = "http-%d" % obs["status"]
        elif obs["outcome"] == "reset":
            obs["decision"] = "istio-strict-reset"
        obs["body"] = self.redact(body[:160])
        return obs

    def container_of(self, namespace, pod, preferred):
        """The preferred container name if the pod has it, else its first container (chart tool servers differ)."""
        code, out = self.kubectl(["get", "pod", pod, "-n", namespace, "-o", "jsonpath={.spec.containers[*].name}"])
        names = out.split() if not code else []
        return preferred if preferred in names or not names else names[0]

    def tls_noclient(self, pod, ip, port):
        script = (ROOT / "scripts/kro/lab/mesh_probe.py").read_text(encoding="utf-8")
        code, out = self.kubectl(["exec", "-n", PROBE_NS, pod, "-c", "probe", "--", "python", "-I", "-c", script,
                                  "tls-noclient", ip, str(port)], timeout=40)
        word = out.strip().splitlines()[-1] if out.strip() else "exec-failed"
        return word if not code else "exec-failed"

    def proxy_stats(self, namespace, pod):
        """Read-only Envoy stats of a sidecar: exactly pilot-agent request GET stats (the one exec the agent-namespace
        admission policy allows)."""
        code, out = self.kubectl(["exec", "-n", namespace, pod, "-c", "istio-proxy", "--", "pilot-agent", "request",
                                  "GET", "stats"], timeout=60)
        return out if not code else ""

    def cleanup(self):
        for proc in self.forwards:
            proc.kill()
        self.close_paths()
        for _, kind, name in self.created:
            self.kubectl(["delete", kind, name, "--ignore-not-found", "--wait=false", "-n", name])
        shutil.rmtree(self.work, ignore_errors=True)


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
