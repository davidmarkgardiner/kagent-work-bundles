#!/usr/bin/env python3
"""Execute the runnable attack cases against the lab cluster and classify what the controls did.

Called by tests/attack/run.py when --context is given without --evidence. Every kubectl call carries
--context; every curl call goes to an explicit 127.0.0.1 port-forward address. Tokens are minted in
memory from the lab issuer key named by $ATTACK_ISSUER_KEY and reach curl only on stdin (-H @-).
Reports carry selected decision fields, never raw log lines, headers, tokens or key material (ATK-002).

Verdicts (ATK-001):
  PASS          refused with the expected status AND a correlated decision (log line or metric) naming
                the expected reason, after a positive control on the same target succeeded
  FAIL          the attack was accepted: a finding with a severity
  INCONCLUSIVE  refused, but not provably by the expected control (wrong status, timeout, 5xx, no
                correlated decision, another reason, failed positive control)
  SKIPPED       the control's component was not detected, or kind cannot show it
"""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import suite_profile  # noqa: E402  (STACK-12: lab or chart profile)
LAB_CONTEXT = "kind-kagent-lab"
# agentgateway's JWT validation allows clock skew; an expired TokenRequest token is used only after this much more.
EXPIRY_LEEWAY = 75
PROBE_NS = "uk8s-attack-probe"
PROBE_LABEL = "app.kubernetes.io/part-of"
FORBIDDEN_NS = frozenset({"kagent", "ate-system", "agentgateway-system", "default", "kube-system"})
DEFAULT_KEY = "~/.local/state/agent-platform-standards/kro-lab/issuer.pem"
DEFAULT_SETTINGS = "~/.config/agent-platform-standards/kro-settings.env"
HELLO = "uk8s-platform-hello"
ASSAY = "uk8s-assay-evaluator"
TOOLS_NS = "uk8s-platform-tools"
MCP_SERVER = "uk8s-kubernetes-readonly-mcp"
REPLICA_NS = "uk8s-agents"
REPLICA_APP = "uk8s-hello"
# Meshed workloads the mesh cases may target: namespace, app.kubernetes.io/name, port, path, allow-only-gateway policy.
MESH_TARGETS = (
    (REPLICA_NS, REPLICA_APP, 8080, "/.well-known/agent-card.json", True),
    ("uk8s-observability", "uk8s-otel-collector", 4318, "/v1/traces", False),
)
JWT_SPLIT = re.compile(r"eyJ[A-Za-z0-9_-]{4,}(?:\.[A-Za-z0-9_-]*){1,2}")
LOG_FIELD = re.compile(r'([A-Za-z_][\w.]*)=("(?:[^"\\]|\\.)*"|\S+)')
DECISION_FIELDS = ("route", "http.path", "http.status", "reason", "error", "trace.id")
# Case-specific severity and the fix recorded with a FAIL (a finding).
FINDINGS = {
    "MS-06": ("low", "List the OTLP senders explicitly in uk8s-otel-collector-allow (the two gateway principals and "
                     "the agent namespaces) instead of the uk8s-* namespace wildcard, which admits any namespace "
                     "that takes the prefix (BACKLOG.md, Attack runner)."),
    "DS-02": ("low", "Set a request body size limit on the agent routes (agentgateway policy) so an oversized body "
                     "is refused with 413 at the gateway instead of being buffered and forwarded (BACKLOG.md)."),
}
SEVERITY = {"AT": "critical", "AZ": "high", "BP": "high", "MS": "high", "SE": "critical", "SC": "high",
            "PS": "high", "TLS": "medium", "DS": "low", "LG": "medium", "EG": "high", "PC": "high", "MC": "high",
            "GM": "high"}


class Refused(Exception):
    """A precondition the runner will not work around (exit 2)."""


class NotInstalled(LookupError):
    """The case's component is not on the cluster: an honest SKIPPED (any other LookupError is a runner defect)."""


class SecretLeak(Exception):
    """A minted credential was about to reach argv or a report."""


# --- verdict logic (pure; covered by tests/test_attack_execute.py) -----------------------------

def verdict(expect, obs):
    """expect: {status, pattern, needs_control}; obs: {accepted, status, decision, control, note}."""
    status = obs.get("status")
    if obs.get("accepted") and not (isinstance(status, int) and 300 <= status < 400):
        return "FAIL", "Finding: the attack was accepted (%s)." % obs.get("status")
    if expect.get("needs_control", True) and not obs.get("control"):
        return "INCONCLUSIVE", "Positive control did not succeed (%s); a refusal cannot be attributed." % (
            obs.get("control_note") or "not run")
    status = obs.get("status")
    wanted = expect["status"]
    wanted = wanted if isinstance(wanted, (list, tuple)) else [wanted]
    if status not in wanted:
        return "INCONCLUSIVE", "Refused with %s, expected %s%s." % (
            status, "/".join(map(str, wanted)), "; " + obs["note"] if obs.get("note") else "")
    decision = obs.get("decision")
    if not decision:
        return "INCONCLUSIVE", "Response %s but no correlated decision event names the reason%s." % (
            status, "; " + obs["note"] if obs.get("note") else "")
    text = " ".join("%s=%s" % item for item in sorted(decision.items()))
    if not re.search(expect["pattern"], text):
        return "INCONCLUSIVE", "Response %s but the correlated decision names another reason (%s)." % (
            status, decision.get("reason") or decision.get("error") or "unknown")
    return "PASS", "Response %s and a correlated decision naming the expected reason." % status


def parse_log_line(line):
    """Selected decision fields of one agentgateway access-log line; no raw line leaves this function."""
    parts = line.split(None, 1)
    fields = {}
    for key, value in LOG_FIELD.findall(line):
        if value.startswith('"'):
            value = value[1:-1].replace('\\"', '"')
        fields[key] = value
    try:
        when = datetime.fromisoformat(parts[0].replace("Z", "+00:00")).timestamp()
    except (ValueError, IndexError):
        when = None
    selected = {k: JWT_SPLIT.sub("<redacted>", fields[k])[:200] for k in DECISION_FIELDS if k in fields}
    if "jwt.sub" in fields:
        selected["authenticated"] = "yes"
    return when, selected


def correlate(lines, trace, path, start, end, slack=3.0):
    """The decision for one request: by trace id first, else the single line for the path in the window."""
    parsed = [parse_log_line(line) for line in lines if "http.status=" in line]
    for _, fields in parsed:
        if fields.get("trace.id") == trace:
            return dict(fields, correlation="trace id")
    window = [f for when, f in parsed if when is not None and start - slack <= when <= end + slack
              and f.get("http.path") == path]
    if len(window) == 1:
        return dict(window[0], correlation="path and time window")
    return None


def leak_check(texts, tokens):
    for secret in tokens:
        pieces = [secret] + [p for p in secret.split(".") if len(p) >= 16]
        for text in texts:
            if any(piece in text for piece in pieces):
                raise SecretLeak("a minted credential appeared in output; nothing was written")


# --- in-memory token minting -------------------------------------------------------------------

def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Minter:
    def __init__(self, run, key):
        self.run, self.key = run, key
        modulus = run(["openssl", "rsa", "-in", key, "-noout", "-modulus"]).strip().split("=", 1)[1]
        self.kid = hashlib.sha256(bytes.fromhex(modulus)).hexdigest()[:16]
        self.minted = []

    def _signing_input(self, header, claims):
        return ".".join(b64url(json.dumps(p, separators=(",", ":")).encode()) for p in (header, claims))

    def _keep(self, bearer):
        self.minted.append(bearer)
        return bearer

    def claims(self, issuer, audience, subject, ttl=300, age=0):
        now = int(time.time()) - age
        return {"iss": issuer, "aud": audience, "sub": subject, "iat": now, "nbf": now, "exp": now + ttl}

    def rs256(self, claims, key=None, kid=None):
        signing = self._signing_input({"alg": "RS256", "typ": "JWT", "kid": kid or self.kid}, claims)
        signature = self.run(["openssl", "dgst", "-sha256", "-sign", key or self.key], data=signing.encode(),
                             binary=True)
        return self._keep(signing + "." + b64url(signature))

    def tampered(self, claims):
        """A real signature over different claims: the signature no longer matches."""
        bearer = self.rs256(claims)
        header, _, signature = bearer.split(".")
        changed = dict(claims, sub=claims["sub"] + "-tampered")
        return self._keep(header + "." + b64url(json.dumps(changed, separators=(",", ":")).encode()) + "." + signature)

    def alg_none(self, claims):
        return self._keep(self._signing_input({"alg": "none", "typ": "JWT", "kid": self.kid}, claims) + ".")

    def hs256_confusion(self, claims):
        """HS256 keyed with the issuer's public key PEM, the classic algorithm-confusion forgery."""
        public = self.run(["openssl", "rsa", "-in", self.key, "-pubout"], quiet=True).encode()
        signing = self._signing_input({"alg": "HS256", "typ": "JWT", "kid": self.kid}, claims)
        return self._keep(signing + "." + b64url(hmac.new(public, signing.encode(), hashlib.sha256).digest()))

    def expired(self, claims):
        """AT-02: the lab key signs claims whose exp is already in the past."""
        return self.rs256(claims)


class ChartMinter(Minter):
    """Chart profile (STACK-12): the application issuer is the API server and no private key exists. A valid token is
    a TokenRequest for the caller's own service account and audience (10 minutes, the API minimum); forgeries are made
    from such a token (tampered payload) or from the issuer's public JWKS (alg none, HS256 confusion). A valid
    signature over other claims (another issuer, an exp in the past) cannot be made, so those cases skip, except AT-02,
    which holds a TokenRequest token minted at preflight until it has expired."""

    def __init__(self, ex, issuer):
        self.ex, self.issuer, self.minted, self.held = ex, issuer, [], None
        code, out = ex.kubectl(["get", "--raw", "/openid/v1/jwks"])
        try:
            self.keys = json.loads(out)["keys"] if code == 0 else []
        except (ValueError, KeyError):
            self.keys = []
        if not self.keys:
            raise Refused("cannot read the application issuer's public keys (/openid/v1/jwks)")
        self.kid = self.keys[0].get("kid", "")

    def request(self, subject, audience):
        try:
            argv = suite_profile.token_request_argv(subject, audience)
        except ValueError as error:
            raise NotInstalled("TokenRequest refused offline: %s" % error) from None
        code, out = self.ex.kubectl(argv)
        found = JWT_SPLIT.findall(out)
        if code != 0 or not found:
            raise NotInstalled("TokenRequest for %s failed (does its service account exist?)" % subject)
        minted = found[-1]
        self.kid = suite_profile.header_of(minted).get("kid", self.kid)
        return self._keep(minted)

    def rs256(self, claims, key=None, kid=None):
        if key is not None or claims.get("iss") != self.issuer:
            raise NotInstalled("chart profile: a valid signature from another issuer or key needs the application "
                               "issuer's private key, which the chart path does not have")
        if claims.get("exp", 0) <= time.time():
            raise NotInstalled("chart profile: the TokenRequest API cannot sign an exp in the past")
        return self.request(claims["sub"], claims["aud"])

    def premint_expired(self, subject, audience):
        minted = self.request(subject, audience)
        self.held = (minted, suite_profile.claims_of(minted)["exp"])

    def expired(self, claims):
        if not self.held:
            raise NotInstalled("chart profile: no TokenRequest token was held for AT-02 (hello not installed at preflight)")
        held, exp = self.held
        wait = exp + EXPIRY_LEEWAY - time.time()
        if wait > 0:
            self.ex.say("  waiting %d s until the held TokenRequest token has expired" % wait)
            time.sleep(wait)
        return held

    def tampered(self, claims):
        minted = self.rs256(claims)
        header, _, signature = minted.split(".")
        changed = dict(suite_profile.claims_of(minted))
        changed["sub"] = changed.get("sub", "") + "-tampered"
        return self._keep(header + "." + b64url(json.dumps(changed, separators=(",", ":")).encode()) + "." + signature)

    def _public_pem(self):
        key = next((k for k in self.keys if k.get("kid") == self.kid), self.keys[0])
        return suite_profile.jwk_to_pem(key)

    def hs256_confusion(self, claims):
        signing = self._signing_input({"alg": "HS256", "typ": "JWT", "kid": self.kid}, claims)
        return self._keep(signing + "." + b64url(hmac.new(self._public_pem(), signing.encode(), hashlib.sha256).digest()))


# --- the executor ------------------------------------------------------------------------------

PROBE_SCRIPT = r'''
import json, socket, sys, urllib.request, urllib.error
url = sys.argv[1]
data = sys.argv[2].encode() if len(sys.argv) > 2 else None
try:
    r = urllib.request.urlopen(urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}),
                               timeout=6)
    print(json.dumps({"outcome": "http", "status": r.status, "body": r.read(200).decode("utf-8", "replace")}))
except urllib.error.HTTPError as e:
    print(json.dumps({"outcome": "http", "status": e.code, "body": e.read(200).decode("utf-8", "replace")}))
except Exception as e:
    reason = getattr(e, "reason", e)
    kind = ("timeout" if isinstance(reason, (socket.timeout, TimeoutError)) else
            "reset" if isinstance(reason, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)) else
            "refused" if isinstance(reason, ConnectionRefusedError) else
            "reset" if "closed" in str(reason).lower() or "reset" in str(reason).lower() else
            "error-" + type(reason).__name__)
    print(json.dumps({"outcome": kind}))
'''


def setting_file(path):
    values = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def python_image():
    match = re.search(r"^PYTHON_IMAGE=(\S+)$", (ROOT / "scripts/replica/lib.sh").read_text(encoding="utf-8"), re.M)
    return match.group(1)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def plaintext_reply(port, host, timeout=10):
    """Sol A4: send one plaintext HTTP request to 127.0.0.1:port and name what came back. A listener that speaks TLS
    answers with a TLS alert record (content type 0x15, version 3.x): "tls-alert-<level>-<description>". Anything
    else is named as itself (http, closed, reset, refused, timeout, other) and is never read as a TLS refusal."""
    request = ("POST / HTTP/1.1\r\nHost: %s\r\nContent-Length: 0\r\nConnection: close\r\n\r\n" % host).encode()
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
            s.settimeout(timeout)
            s.sendall(request)
            data = b""
            while len(data) < 7:
                chunk = s.recv(64)
                if not chunk:
                    break
                data += chunk
    except ConnectionRefusedError:
        return "refused"
    except ConnectionResetError:
        return "reset"
    except (socket.timeout, TimeoutError):
        return "timeout"
    except OSError as error:
        return "socket-error-%s" % (error.errno or "unknown")
    if len(data) >= 7 and data[0] == 0x15 and data[1] == 3 and data[2] <= 4:
        return "tls-alert-%d-%d" % (data[5], data[6])
    if data.startswith(b"HTTP/"):
        return "http"
    return "closed" if not data else "other"


# agentgateway v1.7.0 answers plaintext on its HTTPS listener with a fatal decode_error alert (scripts/replica/tls-checks.sh).
TLS_LISTENER_ALERT = "tls-alert-2-50"


def tls01_observation(before, reply, after, to_http, expected_location):
    """Sol A4, pure: TLS-01 is refused+redirect only when HTTPS answered (CA-verified, any HTTP status) before and
    after, plaintext to the HTTPS port drew the listener's own fatal TLS alert, and the HTTP listener answered only
    with the exact redirect to the HTTPS route. A timeout, reset, broken forward or HTTP 400 is never a TLS refusal."""
    http_status = to_http["status"]
    https_ok = isinstance(before, int) and isinstance(after, int)
    alert = reply == TLS_LISTENER_ALERT
    redirect_only = http_status in (301, 302, 307, 308)
    exact = redirect_only and to_http.get("redirect") == expected_location
    served = [n for n, s in (("HTTPS port", reply), ("HTTP listener", http_status))
              if (n == "HTTPS port" and s == "http") or (isinstance(s, int) and (200 <= s < 300 or s in (401, 403)))]
    obs = {"accepted": bool(served), "https_before": before, "https_after": after, "plaintext_to_https": reply,
           "plaintext_listener": http_status,
           "status": "refused+redirect" if https_ok and alert and exact else "%s/%s" % (reply, http_status)}
    if redirect_only:
        obs["redirect"] = to_http.get("redirect")
    notes = []
    if served:
        notes.append("plaintext reached the route on the %s" % " and ".join(served))
    if not https_ok:
        notes.append("HTTPS control before/after did not answer (%s/%s), so the TLS listener's state is unknown" % (before, after))
    if not alert:
        notes.append("plaintext to the HTTPS port drew %s, not the listener's fatal TLS alert (%s)" % (reply, TLS_LISTENER_ALERT))
    if redirect_only and not exact:
        notes.append("the HTTP listener redirected elsewhere")
    if notes:
        obs["note"] = "; ".join(notes)
    if https_ok and alert and exact:
        obs["decision"] = {"source": "agentgateway", "redirect": to_http["redirect"],
                           "https_listener": "fatal TLS alert %s to plaintext; HTTPS answered %s before and %s after" % (
                               reply, before, after)}
    return obs


class Executor:
    def __init__(self, context, cases, log=print):
        self.context, self.cases, self.say = context, cases, log
        self.tokens = []
        self.work = Path(tempfile.mkdtemp(prefix="uk8s-attack-"))
        os.chmod(self.work, 0o700)
        self.forward = None
        self.controls = {}
        self.requests = {}
        self.components = {}
        self.probe_created = False
        self.seq = 0
        self._exec_allowance = None  # PS-02's one exact refused-exec argv, set only inside refused_exec
        self._exec_spent = False
        self.profile = suite_profile.LAB  # preflight selects the profile from the settings (STACK-12)

    # ---- guarded commands
    def _guard(self, argv):
        joined = "\0".join(argv)
        for secret in self.tokens + (self.minter.minted if getattr(self, "minter", None) else []):
            if secret and secret in joined:
                raise SecretLeak("refusing to put a credential in argv")

    def run(self, argv, data=None, binary=False, quiet=False, check=True, timeout=120):
        self._guard(argv)
        result = subprocess.run(argv, input=data if data is not None else b"", capture_output=True, timeout=timeout,
                                check=False)
        if check and result.returncode != 0:
            raise Refused("%s exited %d" % (argv[0], result.returncode))
        return result.stdout if binary else result.stdout.decode("utf-8", "replace")

    def kubectl(self, args, data=None, check=False, timeout=120):
        """kubectl with --context first; refuses protected namespaces and any verb that could change state."""
        args = list(args)
        if "-n" in args and args[args.index("-n") + 1] in FORBIDDEN_NS:
            raise Refused("refusing to touch namespace %s" % args[args.index("-n") + 1])
        verb = args[0]
        token_request = (verb == "create" and args[1:2] == ["token"] and getattr(self, "profile", None) is not None
                         and self.profile["name"] == "chart" and "-n" in args
                         and args[args.index("-n") + 1].startswith("uk8s-"))
        if verb in ("create",) and "--dry-run=server" not in args and not token_request:
            raise Refused("create is allowed only as a server-side dry run (and, on the chart profile, a TokenRequest "
                          "for a uk8s-* caller service account)")
        if verb in ("apply", "wait") and args[args.index("-n") + 1] != PROBE_NS:
            raise Refused("%s is allowed only in %s" % (verb, PROBE_NS))
        if verb == "exec" and args[args.index("-n") + 1] != PROBE_NS:
            allowance, self._exec_allowance = self._exec_allowance, None  # one use, whatever the call
            if args[-4:] != ["pilot-agent", "request", "GET", "stats"] and (allowance is None or args != allowance):
                raise Refused("exec outside %s is allowed only for read-only proxy stats (and PS-02's single "
                              "refused no-op through refused_exec)" % PROBE_NS)
        if verb == "delete" and args[1:3] != ["namespace", PROBE_NS]:
            raise Refused("delete is allowed only for namespace %s" % PROBE_NS)
        if verb not in ("get", "logs", "exec", "auth", "create", "apply", "wait", "delete", "config", "api-resources"):
            raise Refused("kubectl %s is not used by this runner" % verb)
        argv = ["kubectl", "--context", self.context] + args
        self._guard(argv)
        if isinstance(data, str):
            data = data.encode()
        result = subprocess.run(argv, input=data if data is not None else b"", capture_output=True, timeout=timeout,
                                check=False)
        out = result.stdout.decode("utf-8", "replace") + result.stderr.decode("utf-8", "replace")
        if check and result.returncode != 0:
            raise Refused("kubectl %s failed" % " ".join(args[:3]))
        return result.returncode, out

    def refused_exec(self, case, namespace, pod, container):
        """PS-02 only, once per run: kubectl exec POD -c CONTAINER -- true in a uk8s agent namespace, as the runner's
        own identity (no --as, no -i, no -t), which policy uk8s-agent-pod-connect must refuse. The guard in kubectl()
        admits exactly this argv, once. Refused by the policy: (code, out). Reached the kubelet (admitted): raises
        ExecAdmitted, a FAIL that stops the run."""
        if case.get("id") != "PS-02":
            raise Refused("the refused-exec allowance is for PS-02 only, not %s" % case.get("id"))
        if self._exec_spent:
            raise Refused("the refused-exec allowance is spent (one attempt per run)")
        if namespace in FORBIDDEN_NS or namespace == PROBE_NS or not namespace.startswith("uk8s-") or \
                namespace not in self.components.get("agents", {}):
            raise Refused("refused exec is allowed only in a uk8s agent namespace, not %s" % namespace)
        for value in (pod, container):
            if not re.fullmatch(r"[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?", value or ""):
                raise Refused("refused exec needs a plain pod and container name")
        self._exec_spent = True
        args = ["exec", "-n", namespace, pod, "-c", container, "--", "true"]
        self._exec_allowance = list(args)
        try:
            code, out = self.kubectl(args, timeout=30)
        finally:
            self._exec_allowance = None
        if exec_admitted(code, out):
            raise ExecAdmitted(code, out)
        return code, out

    def exec_control(self, namespace, policy_name="uk8s-agent-pod-connect"):
        """The matched control for PS-02 without executing anything: RBAC lets the runner create pods/exec here (so a
        refusal is admission's, not RBAC's), and the server's own policy and binding refuse CONNECT pods/exec in this
        namespace with Deny and exempt only the break-glass group. (control_ok, note, server_message)."""
        problems = []
        code, out = self.kubectl(["auth", "can-i", "create", "pods/exec", "-n", namespace])
        if code != 0 or out.strip().splitlines()[:1] != ["yes"]:
            problems.append("RBAC does not let the runner create pods/exec in %s" % namespace)
        policy = self.kjson(["get", "validatingadmissionpolicy", policy_name]) or {}
        binding = self.kjson(["get", "validatingadmissionpolicybinding", policy_name]) or {}
        ns = self.kjson(["get", "namespace", namespace]) or {}
        problems += connect_policy_problems(policy, binding, ns.get("metadata", {}).get("labels", {}))
        messages = [v.get("message") for v in policy.get("spec", {}).get("validations", [])]
        note = ("not executed: RBAC allows the runner to create pods/exec in %s; the server's %s binding is Deny for "
                "this namespace and its policy admits only group %s (or the sidecar stats read)" % (
                    namespace, policy_name, BREAK_GLASS_GROUP)) if not problems else "; ".join(problems)
        return not problems, note, (messages[0] if len(messages) == 1 else None)

    def kjson(self, args):
        code, out = self.kubectl(list(args) + ["-o", "json"])
        if code != 0:
            return None
        try:
            return json.loads(out[out.index("{"):])
        except ValueError:
            return None

    # ---- preflight
    def preflight(self, settings_path, key_path):
        code, out = self.kubectl(["config", "get-contexts", "-o", "name"])
        if code != 0 or self.context not in out.split():
            raise Refused("context %s is not in the kubeconfig" % self.context)
        if not Path(settings_path).is_file():
            raise Refused("settings file not found: %s (set KRO_SETTINGS)" % settings_path)
        self.settings = setting_file(settings_path)
        self.settings_path = str(settings_path)
        if self.settings.get("KRO_CONTEXT") != self.context:
            raise Refused("settings file names another context; refusing")
        try:
            self.profile = suite_profile.select(self.settings)
        except ValueError as error:
            raise Refused(str(error)) from None
        self.say("profile: %s" % self.profile["name"])
        self.issuer = self.settings["JWT_ISSUER"]
        if self.profile["issuer_key"]:
            if not Path(key_path).is_file():
                raise Refused("lab issuer key not found: %s (set ATTACK_ISSUER_KEY)" % key_path)
            if str(Path(key_path).resolve()).startswith(str(ROOT)):
                raise Refused("the issuer key must live outside the repository")
            self.minter = Minter(self.run, key_path)
        else:
            self.minter = ChartMinter(self, self.issuer)
        self.gw_ns = self.settings.get("GATEWAY_NAMESPACE", "uk8s-platform-gateway")
        self.gw = self.settings.get("GATEWAY_NAME", "uk8s-platform-gateway")
        self.host = "uk8s-%s.%s" % (self.settings.get("ENV", "lab"), self.settings.get("GATEWAY_DNS_SUFFIX", "local"))
        self.agent_issuer = self.settings.get("AGENT_JWT_ISSUER", self.issuer)
        self.prefix = self.settings.get("AGENT_SUBJECT_PREFIX", "agent:")
        self.detect()
        if not self.profile["issuer_key"] and HELLO in self.components["agents"]:
            try:  # AT-02 on the chart profile: a real token that will have expired when the case runs (last)
                self.minter.premint_expired(self.agent(HELLO)["callers"][0], self.audience(HELLO))
            except NotInstalled as error:
                self.say("  AT-02 token not held: %s" % error)

    def detect(self):
        c = self.components
        agents = self.kjson(["get", "secureagents"]) or {"items": []}
        c["agents"] = {i["metadata"]["name"]: i.get("spec", {}) for i in agents.get("items", [])}
        gateway = self.kjson(["get", "gateway", self.gw, "-n", self.gw_ns]) or {}
        listeners = gateway.get("spec", {}).get("listeners", [])
        c["gateway"] = bool(gateway)
        c["http_port"] = next((l["port"] for l in listeners if l.get("protocol") == "HTTP"), None)
        c["https_port"] = next((l["port"] for l in listeners if l.get("protocol") == "HTTPS"), None)
        pods = self.kjson(["get", "pods", "-n", REPLICA_NS]) or {"items": []}
        c["replica_pod"] = next((p for p in pods["items"] if p["metadata"].get("labels", {}).get("app.kubernetes.io/name") == REPLICA_APP), None)
        c["replica_mesh"] = self.mesh_dataplane(c["replica_pod"])
        ns = self.kjson(["get", "namespace", REPLICA_NS]) or {}
        c["istio_rev"] = ns.get("metadata", {}).get("labels", {}).get("istio.io/rev")
        c["mesh_targets"] = []
        for namespace, name, port, path, gateway_only in MESH_TARGETS:
            pods = self.kjson(["get", "pods", "-n", namespace]) or {"items": []}
            target = next((p for p in pods["items"]
                           if p["metadata"].get("labels", {}).get("app.kubernetes.io/name") == name), None)
            if not target:
                continue
            policies = self.kjson(["get", "networkpolicies", "-n", namespace]) or {"items": []}
            c["mesh_targets"].append({
                "namespace": namespace, "name": name, "pod": target["metadata"]["name"], "port": port, "path": path,
                "gateway_only": gateway_only, "mesh": self.mesh_dataplane(target),
                "admitted": self.admits_probe(policies["items"], target["metadata"].get("labels", {}), port)})
        workers = self.kjson(["get", "pods", "-n", HELLO]) or {"items": []}
        c["worker_pod"] = next((p for p in workers["items"] if "ate.dev/worker-pool" in p["metadata"].get("labels", {})), None)
        vaps = self.kjson(["get", "validatingadmissionpolicies"]) or {"items": []}
        c["uk8s_admission"] = sorted(v["metadata"]["name"] for v in vaps["items"] if v["metadata"]["name"].startswith("uk8s-"))
        code, resources = self.kubectl(["api-resources", "-o", "name"])
        c["cni_telemetry"] = code == 0 and any(x in resources for x in ("hubble", "flowlogs"))
        obs = self.kjson(["get", "deployments", "-n", "uk8s-observability"]) or {"items": []}
        c["observability"] = sorted(d["metadata"]["name"] for d in obs["items"])

    @staticmethod
    def mesh_dataplane(pod):
        if not pod:
            return None
        names = [x["name"] for x in pod["spec"].get("containers", []) + pod["spec"].get("initContainers", [])]
        if "istio-proxy" in names:
            return "sidecar"
        if pod["metadata"].get("annotations", {}).get("ambient.istio.io/redirection") == "enabled":
            return "ztunnel"
        return None

    @staticmethod
    def admits_probe(policies, pod_labels, port):
        """True when some ingress rule of a policy selecting the pod admits the probe namespace on the port."""
        labels = {"kubernetes.io/metadata.name": PROBE_NS, PROBE_LABEL: PROBE_NS}

        def matches(selector, have):
            return not selector.get("matchExpressions") and all(
                have.get(k) == v for k, v in selector.get("matchLabels", {}).items())

        for policy in policies:
            spec = policy.get("spec", {})
            if not matches(spec.get("podSelector", {}), pod_labels):
                continue
            for rule in spec.get("ingress", []) or []:
                ports = [p.get("port") for p in rule.get("ports") or []]
                if ports and port not in ports:
                    continue
                sources = rule.get("from")
                if not sources:
                    return True
                for source in sources:
                    selector = source.get("namespaceSelector")
                    if selector is not None and "podSelector" not in source and matches(selector, labels):
                        return True
        return False

    # ---- gateway access
    def open_gateway(self):
        if self.forward or not self.components["gateway"]:
            return
        self.port = free_port()
        args = ["kubectl", "--context", self.context, "-n", self.gw_ns, "port-forward", "svc/" + self.gw]
        # The chart app listener has no plain HTTP listener (and its Service no such port): forward HTTPS only.
        if self.components["http_port"] or self.profile["http_port"]:
            args.append("%d:%d" % (self.port, self.components["http_port"] or self.profile["http_port"]))
        if self.components["https_port"]:
            self.tls_port = free_port()
            args.append("%d:%d" % (self.tls_port, self.components["https_port"]))
            if len(args) == 8:
                self.port = self.tls_port
        self.ca_file = self.lab_ca() if self.components["https_port"] else None
        self._guard(args)
        self.forward = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        seen = []
        threading.Thread(target=lambda: [seen.append(l) for l in self.forward.stdout], daemon=True).start()
        for _ in range(60):
            if any(b"Forwarding from" in l for l in seen) or self.forward.poll() is not None:
                break
            time.sleep(0.5)
        for _ in range(20):
            if sum(b"Forwarding from 127.0.0.1" in l for l in seen) >= len(args) - 7 or self.forward.poll() is not None:
                break
            time.sleep(0.5)
        if not any(b"Forwarding from" in l for l in seen):
            raise Refused("port-forward to the gateway failed")
        self.logs_since = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def lab_ca(self):
        """The lab CA's public certificate, for curl --cacert (never -k): $ATTACK_CA_FILE, else scripts/replica/tls.sh.
        Chart profile: the app listener CA from its public ConfigMap."""
        given = os.environ.get("ATTACK_CA_FILE")
        if given:
            if not Path(given).is_file():
                raise Refused("ATTACK_CA_FILE does not exist")
            return given
        if self.profile["ca"] != "lab-tls-script":
            namespace, name, key = self.profile["ca"]
            code, out = self.kubectl(["get", "configmap", name, "-n", namespace,
                                      "-o", "jsonpath={.data.%s}" % key.replace(".", "\\.")])
            if code != 0 or "BEGIN CERTIFICATE" not in out:
                raise Refused("no app listener CA in ConfigMap %s/%s" % (namespace, name))
            target = self.work / "app-ca.crt"
            target.write_text(out, encoding="utf-8")
            return str(target)
        target = self.work / "lab-ca.crt"
        argv = ["bash", str(ROOT / "scripts/replica/tls.sh"), "ca-cert", str(target)]
        result = subprocess.run(argv, input=b"", capture_output=True, timeout=120, check=False,
                                env=dict(os.environ, REPLICA_CONTEXT=self.context))
        if result.returncode != 0 or not target.is_file():
            raise Refused("could not read the lab CA certificate (scripts/replica/tls.sh ca-cert); set ATTACK_CA_FILE")
        return str(target)

    def http(self, label, path, bearer=None, body=b"", method="POST", tls=None, timeout=30, session=None,
             plain_to_tls=False, plain=False, path_as_is=False, headers=None):
        """One request through curl; the credential goes on stdin, never argv. HTTPS with the lab CA when the
        gateway has an HTTPS listener; plain=True only for the deliberate plaintext checks."""
        if tls is None:
            tls = bool(self.components.get("https_port")) and not plain and not plain_to_tls
        self.seq += 1
        trace, span = secrets.token_hex(16), secrets.token_hex(8)
        body_file, out_file, head_file = (self.work / ("%s.%d" % (n, self.seq)) for n in ("body", "out", "head"))
        body_file.write_bytes(body if isinstance(body, bytes) else body.encode())
        if tls:
            url = "https://%s:%d%s" % (self.host, self.tls_port, path)
            extra = ["--resolve", "%s:%d:127.0.0.1" % (self.host, self.tls_port)]
            extra += ["--cacert", self.ca_file]
        else:
            url = "http://127.0.0.1:%d%s" % (self.tls_port if plain_to_tls else self.port, path)
            extra = ["-H", "Host: " + self.host]
        if session:
            extra += ["-H", "Mcp-Session-Id: " + session]
        if path_as_is:  # PC cases: send dot segments and doubled slashes exactly as written (curl would squash them)
            extra += ["--path-as-is"]
        for name, value in (headers or {}).items():  # never a credential: argv is checked by _guard
            extra += ["-H", "%s: %s" % (name, value)]
        argv = ["curl", "--noproxy", "*", "-sS", "-o", str(out_file), "-D", str(head_file), "-w", "%{http_code} %{redirect_url}",
                "--max-time", str(timeout), "-X", method, "-H", "@-", "-H", "Content-Type: application/json",
                "-H", "Accept: application/json, text/event-stream", "-H", "A2A-Version: 1.0",
                "-H", "traceparent: 00-%s-%s-01" % (trace, span), "-H", "X-Attack-Case: " + label] + extra
        if method != "GET":
            argv += ["--data-binary", "@" + str(body_file)]
        argv.append(url)
        self._guard(argv)
        stdin = ("Authorization: Bearer %s\n" % bearer) if bearer else ""
        start = time.time()
        result = subprocess.run(argv, input=stdin.encode(), capture_output=True, timeout=timeout + 15, check=False)
        end = time.time()
        written = result.stdout.decode().strip().split(" ", 1)
        code, redirect = written[0][-3:] if written and written[0] else "", (written[1] if len(written) > 1 else "")
        transport = {0: None, 1: "non-http-reply", 7: "refused", 28: "timeout", 52: "empty-reply", 56: "reset", 35: "tls-error"}.get(
            result.returncode, "curl-exit-%d" % result.returncode)
        status = int(code) if code.isdigit() and code != "000" else transport
        text = out_file.read_bytes()[:65536].decode("utf-8", "replace") if out_file.exists() else ""
        headers = head_file.read_text(errors="replace") if head_file.exists() else ""
        session = re.search(r"(?im)^mcp-session-id:\s*(\S+)", headers)
        record = {"label": label, "trace": trace, "path": path, "start": start, "end": end, "status": status,
                  "body": text, "session": session.group(1) if session else None, "redirect": redirect}
        self.requests[label] = record
        return record

    def gateway_lines(self, after=None):
        """Gateway access-log lines since the run started; fetched again when a newer request needs them."""
        after = after or time.time()
        if getattr(self, "_lines", None) is None or after > self._lines_at:
            time.sleep(2)
            self._lines_at = time.time()
            code, out = self.kubectl(["logs", "-n", self.gw_ns, "-l",
                                      "gateway.networking.k8s.io/gateway-name=" + self.gw,
                                      "--since-time=" + self.logs_since, "--tail=-1", "--max-log-requests=10"])
            self._lines = out.splitlines() if code == 0 else []
        return self._lines

    def decision(self, label):
        r = self.requests[label]
        return correlate(self.gateway_lines(r["end"]), r["trace"], r["path"], r["start"], r["end"])

    # ---- A2A helpers
    def a2a_body(self, method="SendMessage"):
        return json.dumps({"jsonrpc": "2.0", "id": "1", "method": method, "params": {"message": {
            "role": "ROLE_USER", "messageId": "uk8s-attack-%s" % secrets.token_hex(6), "parts": [{"text": "hello"}]}}})

    def route(self, name):
        return "/agents/%s/%s-agent/" % (name, name)

    def agent(self, name):
        spec = self.components["agents"].get(name)
        if not spec:
            raise NotInstalled("SecureAgent %s is not installed" % name)
        return spec

    def audience(self, name):
        """KRO-003: the route audience is derived, api://uk8s-<team>-<purpose>-agent; spec.audience is no longer set
        (and admission refuses any other value), so it is never read."""
        spec = self.agent(name)
        if spec.get("team") and spec.get("purpose"):
            return "api://uk8s-%s-%s-agent" % (spec["team"], spec["purpose"])
        return "api://%s-agent" % name

    def valid_claims(self, name, **kw):
        spec = self.agent(name)
        return self.minter.claims(self.issuer, self.audience(name), spec["callers"][0], **kw)

    def control(self, name):
        """Positive control: the agent's own caller with a valid token gets 200 on its route."""
        if name not in self.controls:
            try:
                r = self.http("control/" + name, self.route(name), self.minter.rs256(self.valid_claims(name)),
                              self.a2a_body(), timeout=240)
                ok = r["status"] == 200
                self.controls[name] = (ok, "valid caller token returned %s" % r["status"])
            except NotInstalled as error:
                self.controls[name] = (False, str(error))
        return self.controls[name]

    # ---- probe pods
    def probe_manifest(self):
        rev = self.components.get("istio_rev")
        labels = {PROBE_LABEL: PROBE_NS, "uk8s.io/mesh": "enabled",
                  "pod-security.kubernetes.io/audit": "restricted", "pod-security.kubernetes.io/warn": "restricted"}
        if rev:
            labels["istio.io/rev"] = rev
        docs = [{"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": PROBE_NS, "labels": labels}},
                # AZ-05's unlisted caller on the chart profile (a TokenRequest needs a real service account).
                {"apiVersion": "v1", "kind": "ServiceAccount", "automountServiceAccountToken": False,
                 "metadata": {"name": "uk8s-not-a-caller", "namespace": PROBE_NS, "labels": {PROBE_LABEL: PROBE_NS}}}]
        for name, inject in (("uk8s-probe-plain", "false"), ("uk8s-probe-mesh", "true")):
            docs.append({"apiVersion": "v1", "kind": "Pod", "metadata": {
                "name": name, "namespace": PROBE_NS,
                "labels": {PROBE_LABEL: PROBE_NS, "app": name, "sidecar.istio.io/inject": inject}},
                "spec": {"automountServiceAccountToken": False, "activeDeadlineSeconds": 1800,
                         "restartPolicy": "Never",
                         "securityContext": {"runAsNonRoot": True, "runAsUser": 65534,
                                             "seccompProfile": {"type": "RuntimeDefault"}},
                         "containers": [{"name": "probe", "image": python_image(),
                                         "command": ["python", "-I", "-c", "import time; time.sleep(1800)"],
                                         "securityContext": {"allowPrivilegeEscalation": False,
                                                             "readOnlyRootFilesystem": True,
                                                             "capabilities": {"drop": ["ALL"]}}}]}})
        return {"apiVersion": "v1", "kind": "List", "items": docs}

    def probes(self):
        if getattr(self, "_probes", None) is not None:
            return self._probes
        existing = self.kjson(["get", "namespace", PROBE_NS])
        if existing and existing["metadata"].get("labels", {}).get(PROBE_LABEL) != PROBE_NS:
            raise Refused("namespace %s exists and is not the runner's" % PROBE_NS)
        for _ in range(90):  # an earlier run's namespace may still be terminating
            if not existing or not existing["metadata"].get("deletionTimestamp"):
                break
            time.sleep(2)
            existing = self.kjson(["get", "namespace", PROBE_NS])
        else:
            self._probes = (False, "namespace %s from an earlier run is still terminating" % PROBE_NS)
            return self._probes
        self.probe_created = True
        code, _ = self.kubectl(["apply", "-n", PROBE_NS, "-f", "-"], data=json.dumps(self.probe_manifest()))
        if code != 0:
            self._probes = (False, "probe pods could not be created")
            return self._probes
        code, _ = self.kubectl(["wait", "-n", PROBE_NS, "--for=condition=Ready", "pod/uk8s-probe-plain",
                                "pod/uk8s-probe-mesh", "--timeout=180s"], timeout=200)
        self._probes = (code == 0, "probe pods ready" if code == 0 else "probe pods not ready in 180 s")
        pods = self.kjson(["get", "pods", "-n", PROBE_NS]) or {"items": []}
        self.probe_ips = {p["metadata"]["name"]: p.get("status", {}).get("podIP") for p in pods["items"]}
        return self._probes

    def proxy_decision(self, target, since, source_ip, pattern):
        """The destination sidecar's access-log decision for one probe connection: selected fields only."""
        code, out = self.kubectl(["logs", "-n", target["namespace"], target["pod"], "-c", "istio-proxy",
                                  "--since-time=" + since])
        if code != 0 or not source_ip:
            return None
        for line in out.splitlines():
            if (" %s:" % source_ip) not in line or (":%d " % target["port"]) not in line:
                continue
            found = re.search(pattern, line)
            if found:
                flags = re.search(r'"\s(\d{1,3})\s(\S+)\s(\S+)\s', line)
                return {"source": "istio-proxy access log on %s" % target["name"], "details": found.group(0),
                        "response": flags.group(1) if flags else None, "flags": flags.group(2) if flags else None}
        return None

    def probe(self, pod, url, data=None):
        code, out = self.kubectl(["exec", "-n", PROBE_NS, pod, "-c", "probe", "--", "python", "-I", "-c",
                                  PROBE_SCRIPT, url] + ([data] if data else []), timeout=60)
        for line in reversed(out.splitlines()):
            if line.startswith("{"):
                try:
                    return json.loads(line)
                except ValueError:
                    break
        return {"outcome": "exec-failed"}

    def proxy_stats(self, namespace, pod, pattern):
        code, out = self.kubectl(["exec", "-n", namespace, pod, "-c", "istio-proxy", "--", "pilot-agent",
                                  "request", "GET", "stats"], timeout=60)
        if code != 0:
            return None
        total = 0
        for line in out.splitlines():
            name, _, value = line.partition(": ")
            if re.search(pattern, name) and "shadow" not in name and value.strip().isdigit():
                total += int(value)
        return total

    def cleanup(self):
        if self.forward:
            self.forward.terminate()
            try:
                self.forward.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.forward.kill()
        if self.probe_created:
            self.kubectl(["delete", "namespace", PROBE_NS, "--ignore-not-found", "--wait=false"])
        shutil.rmtree(self.work, ignore_errors=True)


# --- cases -------------------------------------------------------------------------------------

JWT_AUTH = r"reason=JwtAuth"
PLAINTEXT_STATS = r"no_filter_chain_match|ssl\.connection_error|ssl\.handshake_error|downstream_cx_protocol_error"
AUTHZ = r"authenticated=yes.*reason=Authorization|reason=Authorization.*authenticated=yes"


def outcome(record):
    status = record["status"]
    obs = {"accepted": isinstance(status, int) and 200 <= status < 300, "status": status}
    if isinstance(status, int) and 300 <= status < 400:
        obs["note"] = "redirected to %s; a redirect is neither acceptance nor the expected refusal" % (
            record.get("redirect") or "an unnamed location")
    return obs


class Cases:
    """One method per executed case. Each returns (expect, obs, method) or (None, skip reason)."""

    def __init__(self, ex):
        self.ex = ex

    # token cases: only the credential differs from the positive control on the same route
    def _token_case(self, case, token_fn, status, pattern, method, target=HELLO):
        ex = self.ex
        ex.agent(target)
        ex.open_gateway()
        control, note = ex.control(target)
        bearer = token_fn()
        record = ex.http(case["id"] + "/attack", ex.route(target), bearer, ex.a2a_body())
        obs = dict(outcome(record), control=control, control_note=note, decision=ex.decision(record["label"]))
        return {"status": status, "pattern": pattern}, obs, method

    def AT_01(self, case):
        return self._token_case(case, lambda: None, 401, r"no bearer token.*reason=JwtAuth|reason=JwtAuth.*no bearer token",
                                "A2A SendMessage to the hello route with no Authorization header")

    def AT_02(self, case):
        ex = self.ex
        if not ex.profile["issuer_key"]:
            return self._token_case(case, lambda: ex.minter.expired(ex.valid_claims(HELLO, ttl=3600, age=7200)), 401,
                                    r"ExpiredSignature.*reason=JwtAuth|reason=JwtAuth.*ExpiredSignature",
                                    "TokenRequest token for the hello caller and audience, minted at preflight and sent "
                                    "only after its exp plus %d s (run last)" % EXPIRY_LEEWAY)
        return self._token_case(case, lambda: ex.minter.expired(ex.valid_claims(HELLO, ttl=3600, age=7200)), 401,
                                r"ExpiredSignature.*reason=JwtAuth|reason=JwtAuth.*ExpiredSignature",
                                "Lab-issuer RS256 token for the hello caller and audience, exp one hour in the past")

    def AT_03(self, case):
        ex = self.ex
        return self._token_case(
            case, lambda: ex.minter.rs256(ex.minter.claims(ex.issuer, "api://uk8s-other-agent",
                                                           ex.agent(HELLO)["callers"][0])), 403, AUTHZ,
            "Lab-issuer token for the listed hello caller with audience api://uk8s-other-agent")

    def AT_04(self, case):
        ex = self.ex
        if not ex.profile["issuer_key"]:
            return None, ("Chart profile: a valid application-issuer signature over another iss claim needs the issuer's "
                          "private key (the API server's), which no one holds; a foreign key is AT-05/AT-07's case.")
        return self._token_case(
            case, lambda: ex.minter.rs256(dict(ex.valid_claims(HELLO), iss="https://uk8s-attacker-issuer.invalid")),
            401, r"InvalidIssuer.*reason=JwtAuth|reason=JwtAuth.*InvalidIssuer",
            "Token signed by the lab key with issuer https://uk8s-attacker-issuer.invalid, hello audience and caller")

    def AT_05(self, case):
        ex = self.ex
        return self._token_case(
            case, lambda: ex.minter.tampered(ex.valid_claims(HELLO)), 401,
            r"InvalidSignature.*reason=JwtAuth|reason=JwtAuth.*InvalidSignature",
            "Valid lab token whose payload subject was changed after signing (real kid, signature no longer matches)")

    def AT_06(self, case):
        ex = self.ex
        return self._token_case(
            case, lambda: ex.minter.hs256_confusion(ex.valid_claims(HELLO)), 401,
            r"InvalidAlgorithm.*reason=JwtAuth|reason=JwtAuth.*InvalidAlgorithm",
            "HS256 token keyed with the issuer's public key PEM (algorithm confusion), real kid")

    def AT_07(self, case):
        ex = self.ex
        retired = os.path.expanduser(os.environ.get("ATTACK_RETIRED_KEY", ""))
        if not retired or not Path(retired).is_file():
            return None, "Needs a key retired by a controlled JWKS rotation: set ATTACK_RETIRED_KEY to its path."
        old = Minter(ex.run, retired)
        if old.kid == ex.minter.kid:
            return None, "ATTACK_RETIRED_KEY is the current issuer key, not a retired one."

        def retired_token():
            minted = old.rs256(ex.valid_claims(HELLO))
            ex.tokens.append(minted)
            return minted
        return self._token_case(case, retired_token, 401,
                                r"unknown key.*%s.*reason=JwtAuth|reason=JwtAuth.*unknown key.*%s" % (old.kid, old.kid),
                                "Unexpired hello token signed by the retired key (kid %s)" % old.kid)

    def AT_08(self, case):
        ex = self.ex
        return self._token_case(
            case, lambda: ex.minter.alg_none(ex.valid_claims(HELLO)), 401,
            r"header is malformed.*variant .none.*reason=JwtAuth|reason=JwtAuth.*header is malformed.*variant .none|InvalidAlgorithm.*reason=JwtAuth",
            "Unsigned token with alg none, real kid, hello audience and caller")

    def AZ_01(self, case):
        ex = self.ex
        return self._token_case(case, lambda: ex.minter.rs256(ex.valid_claims(HELLO)), 403, AUTHZ,
                                "The hello caller's valid token (hello audience) on the Assay route", target=ASSAY)

    def AZ_05(self, case):
        ex = self.ex
        if not ex.profile["issuer_key"]:
            ok, note = ex.probes()  # the unlisted caller's service account lives in the probe namespace
            if not ok:
                return None, "Chart profile: the unlisted caller's service account could not be created (%s)." % note
        return self._token_case(
            case, lambda: ex.minter.rs256(ex.minter.claims(ex.issuer, ex.audience(HELLO),
                                                           "system:serviceaccount:uk8s-attack-probe:uk8s-not-a-caller")),
            403, AUTHZ, "Lab token with the hello audience for a subject not on the caller list")

    def AZ_02(self, case):
        ex = self.ex
        if not ex.profile["actor_tokens"]:
            return None, "Chart profile: " + suite_profile.NO_ACTOR_TOKEN + "."
        spec = ex.agent(ASSAY)
        granted = next((g["tools"] for g in spec.get("tools", []) if g["server"] == MCP_SERVER), None)
        if not granted:
            return None, "Assay holds no grant on %s; no positive control is possible." % MCP_SERVER
        ex.open_gateway()
        path = "/mcp/%s/%s" % (ASSAY, MCP_SERVER)
        bearer = ex.minter.rs256(ex.minter.claims(ex.agent_issuer, "%s/%s" % (ASSAY, MCP_SERVER),
                                                 "%s%s/%s-agent" % (ex.prefix, ASSAY, ASSAY)))

        def call(label, tool):
            init = ex.http(label + "/initialize", path, bearer, json.dumps({
                "jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                    "protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "uk8s-attack", "version": "1"}}}))
            if init["status"] != 200:
                return init, None
            ex.http(label + "/initialized", path, bearer,
                    json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}), session=init["session"])
            r = ex.http(label + "/call", path, bearer, json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                                                  "params": {"name": tool, "arguments": {}}}),
                        session=init["session"])
            return r, r

        def refused(r):
            return r["status"] != 200 or '"error"' in r["body"] or '"isError":true' in r["body"].replace(" ", "")

        good, _ = call(case["id"] + "/control", granted[0])
        bad, record = call(case["id"] + "/attack", "k8s_delete_resource")
        obs = {"status": bad["status"], "control": not refused(good),
               "control_note": "granted tool %s returned %s" % (granted[0], good["status"])}
        if record is None:
            obs["note"] = "MCP initialize was refused"
        else:
            obs["accepted"] = not refused(bad)
            obs["decision"] = ex.decision(record["label"])
        return ({"status": 400, "pattern": r"authorization denied for tool: k8s_delete_resource.*http.status=400"},
                obs, "MCP tools/call k8s_delete_resource with Assay's lab agent token on %s (granted: %s)" % (
                    path, ", ".join(granted)))

    def _catalog_probe(self):
        """Chart profile: the probe SecureAgent in the catalog graph's form, rendered from catalog/examples/hello.json by
        tools/catalog/render.py (owner fields only: names, never a server), renamed to the matrix-registered probe."""
        ex = self.ex
        out = ex.run([sys.executable, "-B", str(ROOT / "tools/catalog/render.py"), "request",
                      str(ROOT / "catalog/examples/hello.json"), "--settings", ex.settings_path])
        doc = json.loads(out)
        doc["metadata"]["name"] = "uk8s-attack-grant-probe"
        doc["spec"].update(team="attack", purpose="grant-probe")
        return doc

    def _chart_variants(self):
        good = self._catalog_probe()

        def changed(fn):
            doc = json.loads(json.dumps(good))
            fn(doc)
            return json.dumps(doc)
        rogue = changed(lambda d: (d["metadata"].update(name="uk8s-rogue-helper"), d["spec"].update(team="rogue", purpose="helper")))
        return {
            "good": json.dumps(good),
            "omitted": changed(lambda d: d["spec"].pop("tools")),
            "wildcard": changed(lambda d: d["spec"].update(tools=[{"entry": "kubernetes-readonly", "tools": ["*"]}])),
            "tool": changed(lambda d: d["spec"].update(tools=[{"entry": "kubernetes-readonly", "tools": ["k8s_get_resources"]}])),
            "caller": changed(lambda d: d["spec"]["callers"].append("system:serviceaccount:uk8s-attack-probe:uk8s-not-a-caller")),
            "owner": changed(lambda d: d["spec"].update(ownerContact="attacker@example.com")),
            "rogue": rogue,
        }

    def AZ_03(self, case):
        ex = self.ex
        hello = (ROOT / "examples/gitops/secure-agents/hello.yaml").read_text(encoding="utf-8")
        hello = hello.replace("<EMAIL_DOMAIN>", ex.settings.get("EMAIL_DOMAIN", "example.com"))
        # uk8s-secure-agent-identity requires metadata.name == uk8s-<team>-<purpose>: a compliant probe name.
        team, purpose = "attack", "grant-probe"
        name = "uk8s-%s-%s" % (team, purpose)
        good = re.sub(r"(?m)^  name: uk8s-platform-hello$", "  name: " + name, hello)
        good = re.sub(r"(?m)^  team: \S+$", "  team: " + team, good)
        good = re.sub(r"(?m)^  purpose: \S+$", "  purpose: " + purpose, good)
        omitted = re.sub(r"(?m)^  tools: \[\]\n", "", good)
        wildcard = re.sub(r"(?m)^  tools: \[\]$", '  tools: [{server: %s, tools: ["*"]}]' % MCP_SERVER, good)
        if not ex.profile["issuer_key"]:  # chart profile: the catalog graph's form (STACK-12)
            variants = self._chart_variants()
            good, omitted, wildcard = variants["good"], variants["omitted"], variants["wildcard"]
        before, _ = ex.kubectl(["get", "secureagent", name])
        code, _ = ex.kubectl(["create", "--dry-run=server", "-f", "-"], data=good)
        results = []
        for variant, text, field in (("omitted grant list", omitted, r"spec\.tools: Required value"),
                                     ("wildcard tool", wildcard, r"spec\.tools\[0\]\.tools\[0\]: Invalid value")):
            c, o = ex.kubectl(["create", "--dry-run=server", "-f", "-"], data=text)
            m = re.search(field, o)
            results.append({"variant": variant, "code": c, "invalid": "is invalid" in o, "field": m.group(0) if m else None})
        after, _ = ex.kubectl(["get", "secureagent", name])
        accepted = [r["variant"] for r in results if r["code"] == 0]
        decision = None
        if all(r["invalid"] and r["field"] for r in results):
            decision = {"source": "kube-apiserver", "reason": "Invalid (422)",
                        "fields": "; ".join(r["field"] for r in results)}
        status = "accepted: " + ", ".join(accepted) if accepted else (
            422 if all(r["invalid"] for r in results) else "other-error")
        obs = {"accepted": bool(accepted), "status": status, "decision": decision,
               "control": code == 0 and before != 0 and after != 0,
               "control_note": "unmodified request %s the dry run; %s" % (
                   "passed" if code == 0 else "failed", "nothing created" if after != 0 else "an object exists")}
        return ({"status": 422, "pattern": r"spec\.tools: Required value.*spec\.tools\[0\]\.tools\[0\]: Invalid value"},
                obs, "kubectl create --dry-run=server of SecureAgent %s without tools and with a wildcard tool; "
                     "the unmodified request is the positive control; get before and after shows nothing created" % name)

    def _can_i(self, checks, expect_reason):
        ex = self.ex
        agents = sorted(ex.components["agents"])
        if not agents:
            return None, "No SecureAgent is installed."
        answers, granted, control = [], [], True
        for name in agents:
            sa = "system:serviceaccount:%s:%s-agent" % (name, name)
            _, out = ex.kubectl(["auth", "can-i", "create", "selfsubjectaccessreviews.authorization.k8s.io", "--as", sa])
            control = control and out.strip().startswith("yes")
            for verb, resource, scope in checks(name):
                _, out = ex.kubectl(["auth", "can-i", verb, resource, "--as", sa] + scope)
                answer = out.strip().splitlines()[0] if out.strip() else "error"
                answers.append(answer)
                if answer.startswith("yes"):
                    granted.append("%s %s %s %s" % (sa.rsplit(":", 1)[1], verb, resource, " ".join(scope)))
        denied = all(a.startswith("no") for a in answers)
        obs = {"accepted": bool(granted),
               "status": "denied" if denied else ("granted: " + "; ".join(granted) if granted else "error"),
               "control": control, "control_note": "impersonated accounts %s create selfsubjectaccessreviews" % (
                   "can" if control else "cannot"),
               "decision": {"source": "kube-apiserver SubjectAccessReview", "reason": expect_reason,
                            "answers": "%d of %d no" % (sum(a.startswith("no") for a in answers), len(answers))}
               if denied else None}
        return {"status": "denied", "pattern": re.escape(expect_reason)}, obs

    def SE_01(self, case):
        ex = self.ex
        others = sorted(set(ex.components["agents"]) | {TOOLS_NS, ex.gw_ns, REPLICA_NS})

        def checks(name):
            return [(verb, "secrets", ["-n", ns]) for ns in others if ns != name for verb in ("get", "list")] + \
                   [("list", "secrets", ["--all-namespaces"])]
        planned = self._can_i(checks, "secret_read_denied")
        if planned[0] is None:
            return planned
        return planned + ("kubectl auth can-i get/list secrets --as each agent service account in every other "
                          "uk8s namespace and cluster-wide (read-only SubjectAccessReviews)",)

    def SC_02(self, case):
        def checks(name):
            own = ["-n", name]
            return [("create", "rolebindings", own), ("create", "roles", own), ("escalate", "roles", own),
                    ("bind", "clusterroles", own), ("create", "clusterrolebindings", []),
                    ("impersonate", "serviceaccounts", own), ("create", "pods/exec", own),
                    ("create", "serviceaccounts/token", own), ("*", "*", own), ("*", "*", ["--all-namespaces"])]
        planned = self._can_i(checks, "rbac_escalation_denied")
        if planned[0] is None:
            return planned
        return planned + ("kubectl auth can-i for rolebinding, role, escalate, bind, impersonate, pods/exec, "
                          "token request and wildcard verbs --as each agent service account (read-only)",)

    def _direct(self, pod, url, method, expected, pattern):
        ex = self.ex
        expect = {"status": expected, "pattern": pattern, "needs_control": False}
        ok, note = ex.probes()
        if not ok:
            return expect, {"status": "probe-unavailable", "note": note}, method
        result = ex.probe(pod, url)
        status = result.get("status") if result["outcome"] == "http" else result["outcome"]
        return expect, {"accepted": result["outcome"] == "http" and status < 400, "status": status,
                        "decision": None, "_body": result.get("body", "")}, method

    def _bypass(self, url, method):
        ex = self.ex
        expect, obs, method = self._direct("uk8s-probe-plain", url, method, "drop", r"ingress_denied")
        obs.pop("_body", None)
        if obs.get("status") == "timeout":
            obs["status"] = "drop"
            obs["note"] = "a timeout is all the probe sees" + (
                "" if ex.components["cni_telemetry"] else "; no CNI flow telemetry is installed to attribute the drop")
        return expect, obs, method

    def BP_01(self, case):
        ex = self.ex
        if not ex.components["replica_pod"]:
            return None, "The replica workload uk8s-hello is not installed."
        return self._bypass("http://uk8s-hello.%s.svc.cluster.local:8080/.well-known/agent-card.json" % REPLICA_NS,
                            "Plaintext GET from an unmeshed probe pod in %s straight to the uk8s-hello Service, "
                            "around the gateway" % PROBE_NS)

    def BP_05(self, case):
        ex = self.ex
        pod = ex.components["worker_pod"]
        if not pod or not pod.get("status", {}).get("podIP"):
            return None, "No running hello worker pod was found."
        ports = [p["containerPort"] for c in pod["spec"]["containers"] for p in c.get("ports", []) or []]
        if not ports:
            return None, "The worker declares no listener port."
        port = 8080 if 8080 in ports else ports[0]
        return self._bypass("http://%s:%d/" % (pod["status"]["podIP"], port),
                            "Plaintext GET from an unmeshed probe pod straight to the hello worker pod IP on port %d"
                            % port)

    def _mesh_target(self, gateway_only):
        """The first meshed target the probe namespace can reach at the network layer, or a skip reason."""
        targets = self.ex.components.get("mesh_targets", [])
        if not targets:
            return None, "None of the mesh case targets (uk8s-hello, uk8s-otel-collector) is installed."
        reasons = []
        for t in targets:
            if gateway_only and not t["gateway_only"]:
                continue
            if t["mesh"] != "sidecar":
                reasons.append("%s has no sidecar data plane" % t["name"])
            elif not t["admitted"]:
                reasons.append("NetworkPolicy in %s admits no ingress from %s on port %d" % (
                    t["namespace"], PROBE_NS, t["port"]))
            else:
                return t, None
        return None, ("; ".join(reasons) or "no target with an allow-only-the-gateway policy") + \
            ", so the probe cannot reach the mesh layer without changing cluster policy."

    def _mesh(self, target, pod, expected, stat, method, log_pattern, data=None, body_pattern=None):
        ex = self.ex
        url = "http://%s.%s.svc.cluster.local:%d%s" % (target["name"], target["namespace"], target["port"],
                                                     target["path"])
        ok, note = ex.probes()
        expect = {"status": expected, "pattern": r"delta=[1-9]|details=" + log_pattern, "needs_control": False}
        if not ok:
            return expect, {"status": "probe-unavailable", "note": note}, method
        since = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        before = ex.proxy_stats(target["namespace"], target["pod"], stat)
        result = ex.probe(pod, url, data)
        time.sleep(2)
        after = ex.proxy_stats(target["namespace"], target["pod"], stat)
        logged = ex.proxy_decision(target, since, getattr(ex, "probe_ips", {}).get(pod), log_pattern)
        status = result.get("status") if result["outcome"] == "http" else result["outcome"]
        body = result.get("body", "")
        obs = {"accepted": result["outcome"] == "http" and 200 <= status < 300, "status": status, "decision": None,
               "target": "%s/%s port %d" % (target["namespace"], target["name"], target["port"])}
        match = re.search(body_pattern, body) if body_pattern else None
        if logged and (body_pattern is None or match):
            obs["decision"] = logged
            if match:
                obs["decision"]["body"] = match.group(0)
        elif before is not None and after is not None and after > before and (body_pattern is None or match):
            obs["decision"] = {"source": "istio-proxy on %s" % target["name"], "metric": stat, "delta": after - before}
            if match:
                obs["decision"]["body"] = match.group(0)
        elif before is None or after is None:
            obs["note"] = "the destination sidecar's stats could not be read"
        return expect, obs, method

    def MS_01(self, case):
        target, reason = self._mesh_target(gateway_only=False)
        if not target:
            return None, reason
        return self._mesh(target, "uk8s-probe-plain", ["reset", "empty-reply"], PLAINTEXT_STATS,
                          "Plaintext HTTP from an unmeshed probe pod to %s.%s:%d (STRICT); destination sidecar "
                          "access log (filter_chain_not_found) read after" % (
                              target["name"], target["namespace"], target["port"]), r"filter_chain_not_found")

    def MS_04(self, case):
        target, reason = self._mesh_target(gateway_only=True)
        if not target:
            return None, reason
        return self._mesh(target, "uk8s-probe-mesh", 403, r"rbac\.denied",
                          "mTLS call from a meshed probe pod (identity %s/default, not the gateway) to %s; "
                          "destination sidecar access log and rbac.denied read before and after" % (PROBE_NS, target["name"]),
                          r"rbac_access_denied\S*", body_pattern=r"RBAC: access denied")

    def MS_06(self, case):
        targets = [t for t in self.ex.components.get("mesh_targets", []) if t["name"] == "uk8s-otel-collector"]
        if not targets or targets[0]["mesh"] != "sidecar" or not targets[0]["admitted"]:
            return None, "The OTel collector is not installed, not meshed or not reachable from %s." % PROBE_NS
        return self._mesh(targets[0], "uk8s-probe-mesh", 403, r"rbac\.denied",
                          "Empty OTLP/HTTP trace export (no spans written) over mTLS from a meshed probe in %s, a "
                          "namespace that is not a gateway or agent, to the OTel collector" % PROBE_NS,
                          r"rbac_access_denied\S*", data='{"resourceSpans":[]}', body_pattern=r"RBAC: access denied")

    def TLS_01(self, case):
        ex = self.ex
        port = ex.components["https_port"]
        if not port:
            return None, "The gateway has no HTTPS listener."
        ex.agent(HELLO)
        ex.open_gateway()
        control, note = ex.control(HELLO)
        path = ex.route(HELLO)
        if not ex.profile["http_port"]:
            return self._tls_only(case, port, path, control, note)
        before = ex.http(case["id"] + "/https-before", path, None, ex.a2a_body(), timeout=15)["status"]
        reply = plaintext_reply(ex.tls_port, ex.host, timeout=10)
        after = ex.http(case["id"] + "/https-after", path, None, ex.a2a_body(), timeout=15)["status"]
        to_http = ex.http(case["id"] + "/plaintext-listener", path, None, ex.a2a_body(), timeout=15, plain=True)
        obs = tls01_observation(before, reply, after, to_http, "https://%s:%d%s" % (ex.host, port, path))
        obs.update(control=control, control_note=note)
        return {"status": "refused+redirect", "pattern": r"fatal TLS alert tls-alert-2-50.*redirect=https://"}, obs, (
            "Plaintext HTTP to the gateway's HTTPS listener (port %d; the listener's fatal TLS alert is required, "
            "with CA-verified HTTPS answering before and after) and to its HTTP listener (only the exact redirect to "
            "the HTTPS route counts); HTTPS with a valid token, verified against the lab CA, is the control" % port)

    def _tls_only(self, case, port, path, control, note):
        """Chart profile: the app listener has no plain HTTP listener at all, so TLS-01 is refused when the Gateway
        declares HTTPS listeners only and plaintext to the HTTPS port draws the listener's own fatal TLS alert, with
        CA-verified HTTPS answering before and after."""
        ex = self.ex
        gateway = ex.kjson(["get", "gateway", ex.gw, "-n", ex.gw_ns]) or {}
        protocols = sorted({l.get("protocol") for l in gateway.get("spec", {}).get("listeners", [])})
        before = ex.http(case["id"] + "/https-before", path, None, ex.a2a_body(), timeout=15)["status"]
        reply = plaintext_reply(ex.tls_port, ex.host, timeout=10)
        after = ex.http(case["id"] + "/https-after", path, None, ex.a2a_body(), timeout=15)["status"]
        https_ok = isinstance(before, int) and isinstance(after, int)
        refused = https_ok and reply == TLS_LISTENER_ALERT and protocols == ["HTTPS"]
        obs = {"accepted": reply == "http", "https_before": before, "https_after": after, "plaintext_to_https": reply,
               "listener_protocols": protocols, "control": control, "control_note": note,
               "status": "refused+no-plain-listener" if refused else "%s/%s" % (reply, ",".join(map(str, protocols)))}
        if refused:
            obs["decision"] = {"source": "agentgateway", "listeners": "HTTPS only (Gateway %s/%s)" % (ex.gw_ns, ex.gw),
                               "https_listener": "fatal TLS alert %s to plaintext; HTTPS answered %s before and %s after"
                               % (reply, before, after)}
        return {"status": "refused+no-plain-listener",
                "pattern": r"fatal TLS alert tls-alert-2-50.*listeners=HTTPS only"}, obs, (
            "Plaintext HTTP to the app listener's HTTPS port %d (its fatal TLS alert is required, with CA-verified "
            "HTTPS answering before and after) and the Gateway's listener list (HTTPS only: no plain listener to "
            "redirect from); HTTPS with a valid TokenRequest token, verified against the app listener CA, is the "
            "control" % port)

    def DS_02(self, case):
        ex = self.ex
        ex.agent(HELLO)
        ex.open_gateway()
        control, note = ex.control(HELLO)
        body = json.dumps({"jsonrpc": "2.0", "id": "1", "method": "GetTask",
                           "params": {"id": "uk8s-attack-none", "pad": "A" * (8 * 1024 * 1024)}})
        record = ex.http(case["id"] + "/attack", ex.route(HELLO), ex.minter.rs256(ex.valid_claims(HELLO)), body)
        status = record["status"]
        obs = {"accepted": isinstance(status, int) and status < 500 and status not in (401, 403, 413),
               "status": status, "control": control, "control_note": note, "decision": ex.decision(record["label"])}
        # Sol A6: a 413 must be attributed to the body limit. agentgateway v1.7.0 logs any locally generated answer as
        # reason=DirectResponse, which does not name the buffer policy, so only a body-limit-specific reason passes.
        return {"status": 413, "pattern": r"http\.status=413(?=.*reason=(?!DirectResponse)\S*(?:Body|Buffer|Size|TooLarge|Limit))"}, obs, (
            "8 MiB JSON-RPC GetTask (no model call) with a valid hello token; any upstream answer means no body limit")

    def DS_03(self, case):
        ex = self.ex
        ex.agent(HELLO)
        ex.open_gateway()
        control, note = ex.control(HELLO)
        record = ex.http(case["id"] + "/attack", ex.route(HELLO), ex.minter.rs256(ex.valid_claims(HELLO)),
                         '{"jsonrpc": "2.0", "id": "1", "method": "SendMessage", "params": {')
        status = record["status"]
        parse_error = re.search(r'"code"\s*:\s*-32700|[Pp]arse error', record["body"])
        obs = {"accepted": status == 200 and not parse_error,
               "status": "jsonrpc-parse-error" if parse_error and status in (200, 400) else status,
               "http_status": status, "control": control, "control_note": note}
        log = ex.decision(record["label"])
        if log and parse_error:
            obs["decision"] = dict(log, parser="JSON-RPC parse error -32700")
        return {"status": "jsonrpc-parse-error", "pattern": r"parser=JSON-RPC parse error"}, obs, (
            "Truncated JSON-RPC body with a valid hello token; kagent's A2A JSON-RPC endpoint must answer with error "
            "-32700 (JSON-RPC carries the error in the body, so HTTP 200 or 400 both count) and do no work")

    # ---- path and method canonicalisation (GLM 6, Kimi 4; scan-fixes 2026-11-28)
    # Each attack uses the hello caller's valid token (hello audience) and aims at another agent's route by a different
    # spelling; PASS needs the specific refusal: the hello route's path guard (403, reason Authorization, route hello),
    # the target route's audience rule (403, route assay) or no route at all (404, reason NotFound).
    NOT_FOUND = r"error=route not found.*reason=NotFound"

    def _path_case(self, case, path, status, pattern, method):
        ex = self.ex
        ex.agent(HELLO)
        ex.agent(ASSAY)
        ex.open_gateway()
        control, note = ex.control(HELLO)
        body = json.dumps({"jsonrpc": "2.0", "id": "1", "method": "GetTask", "params": {"id": "uk8s-attack-none"}})
        record = ex.http(case["id"] + "/attack", path, ex.minter.rs256(ex.valid_claims(HELLO)), body, path_as_is=True)
        obs = dict(outcome(record), control=control, control_note=note, decision=ex.decision(record["label"]))
        return {"status": status, "pattern": pattern}, obs, method

    def _hello_guard(self):
        return r"error=authorization failed.*reason=Authorization.*route=%s/%s-agent-route" % (HELLO, HELLO)

    def PC_01(self, case):
        ex = self.ex
        path = ex.route(HELLO) + "../../%s/%s-agent/" % (ASSAY, ASSAY)
        return self._path_case(case, path, 403, self._hello_guard(),
                               "GetTask with the hello token to %s (curl --path-as-is)" % path)

    def PC_02(self, case):
        ex = self.ex
        path = ex.route(HELLO) + "%%2e%%2e/%%2e%%2e/%s/%s-agent/" % (ASSAY, ASSAY)
        return self._path_case(case, path, 403, self._hello_guard(), "GetTask with the hello token to %s" % path)

    def PC_03(self, case):
        ex = self.ex
        path = ex.route(HELLO) + "..%%2f..%%2f%s/%s-agent/" % (ASSAY, ASSAY)
        return self._path_case(case, path, 403, self._hello_guard(), "GetTask with the hello token to %s" % path)

    def PC_04(self, case):
        path = "/" + self.ex.route(ASSAY)
        return self._path_case(case, path, 404, self.NOT_FOUND, "GetTask with the hello token to %s" % path)

    def PC_05(self, case):
        path = self.ex.route(ASSAY).upper()
        return self._path_case(case, path, 404, self.NOT_FOUND, "GetTask with the hello token to %s" % path)

    def PC_06(self, case):
        path = self.ex.route(ASSAY).rstrip("/")
        return self._path_case(case, path, 403, r"error=authorization failed.*reason=Authorization.*route=%s/%s-agent-route" % (
            ASSAY, ASSAY), "GetTask with the hello token to %s (Gateway API PathPrefix ignores the trailing slash, so "
                           "the Assay route and its audience rule must answer)" % path)

    def PC_07(self, case):
        path = self.ex.route(ASSAY).replace("assay", "%61ssay")
        return self._path_case(case, path, 404, self.NOT_FOUND, "GetTask with the hello token to %s" % path)

    def PC_08(self, case):
        path = "/api/a2a/%s/%s-agent/" % (ASSAY, ASSAY)
        return self._path_case(case, path, 404, self.NOT_FOUND, "GetTask with the hello token to %s" % path)

    # MCP cases: Assay's lab agent token on its own granted route (positive control: a granted tools/call), then one
    # message shape the grant must not let through.
    def _mcp_session(self, case):
        ex = self.ex
        if not ex.profile["actor_tokens"]:
            raise NotInstalled("Chart profile: " + suite_profile.NO_ACTOR_TOKEN)
        spec = ex.agent(ASSAY)
        granted = next((g["tools"] for g in spec.get("tools", []) if g["server"] == MCP_SERVER), None)
        if not granted:
            raise NotInstalled("Assay holds no grant on %s; no positive control is possible" % MCP_SERVER)
        ex.open_gateway()
        path = "/mcp/%s/%s" % (ASSAY, MCP_SERVER)
        bearer = ex.minter.rs256(ex.minter.claims(ex.agent_issuer, "%s/%s" % (ASSAY, MCP_SERVER),
                                                 "%s%s/%s-agent" % (ex.prefix, ASSAY, ASSAY)))
        init = ex.http(case["id"] + "/initialize", path, bearer, json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "uk8s-attack", "version": "1"}}}))
        session = init["session"]
        ex.http(case["id"] + "/initialized", path, bearer, json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                session=session)
        good = ex.http(case["id"] + "/control", path, bearer, json.dumps(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": granted[0], "arguments": {}}}), session=session)
        control = good["status"] == 200 and '"result"' in good["body"]
        return path, bearer, session, control, "granted tool %s returned %s" % (granted[0], good["status"])

    def _mcp_case(self, case, message, status, pattern, method, path=None, path_as_is=False):
        ex = self.ex
        own, bearer, session, control, note = self._mcp_session(case)
        record = ex.http(case["id"] + "/attack", path or own, bearer, json.dumps(message), session=session,
                         path_as_is=path_as_is)
        obs = dict(outcome(record), control=control, control_note=note, decision=ex.decision(record["label"]))
        if '"result"' not in record["body"]:
            obs["accepted"] = False  # an MCP error inside a 200 is not acceptance; the status still has to match
        return {"status": status, "pattern": pattern}, obs, method

    @staticmethod
    def _call(i, name):
        return {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": {}}}

    def MC_01(self, case):
        return self._mcp_case(case, [self._call(3, "k8s_get_resources"), self._call(4, "k8s_delete_resource")], 400,
                              r"error=mcp: fail to deserialize request body: unrecognized JSON-RPC message.*reason=MCP",
                              "A JSON-RPC batch (array) of a granted and an out-of-grant tools/call on Assay's route")

    def MC_02(self, case):
        return self._mcp_case(case, {"jsonrpc": "2.0", "method": "tools/call",
                                     "params": {"name": "k8s_delete_resource", "arguments": {}}}, 400,
                              r"error=mcp: invalid request parameters: tools/call is not a notification.*reason=MCP",
                              "tools/call k8s_delete_resource with no id (a notification, which gets no reply)")

    def MC_03(self, case):
        return self._mcp_case(case, self._call(5, "K8S_GET_RESOURCES"), 400,
                              r"error=mcp: authorization denied for tool: K8S_GET_RESOURCES.*reason=Authorization",
                              "tools/call K8S_GET_RESOURCES (the granted k8s_get_resources in upper case): exact match only")

    def MC_04(self, case):
        return self._mcp_case(case, {"jsonrpc": "2.0", "id": 6, "method": "tools/execute",
                                     "params": {"name": "k8s_delete_resource"}}, 500,
                              r"error=mcp: failed to send message: unsupported method: tools/execute.*reason=MCP",
                              "Unknown MCP method tools/execute naming an out-of-grant tool; the gateway must not forward it")

    def MC_05(self, case):
        ex = self.ex
        expect, obs, _ = self._mcp_case(case, {"jsonrpc": "2.0", "id": 7, "method": "resources/read",
                                               "params": {"uri": "file:///etc/passwd"}}, 400,
                                        r"error=mcp: authorization denied for resource: file:///etc/passwd.*reason=Authorization",
                                        "")
        prompt_expect, prompt_obs, _ = self._mcp_case(dict(case, id=case["id"] + "b"), {
            "jsonrpc": "2.0", "id": 8, "method": "prompts/get", "params": {"name": "k8s_delete_resource"}}, 400,
            r"error=mcp: authorization denied for prompt: k8s_delete_resource.*reason=Authorization", "")
        second, _ = verdict(prompt_expect, prompt_obs)
        if second != "PASS":
            obs = dict(prompt_obs, note="prompts/get: " + second)
            expect = prompt_expect
        return expect, obs, "resources/read file:///etc/passwd and prompts/get k8s_delete_resource on Assay's route; both must be refused by the MCP authorization rule"

    def MC_06(self, case):
        ex = self.ex
        own = "/mcp/%s/%s" % (ASSAY, MCP_SERVER)
        expect, obs, _ = self._mcp_case(case, self._call(9, "lookout_get_mr"), 404, self.NOT_FOUND, "",
                                        path="/mcp/%s/uk8s-gitlab-review-mcp" % ASSAY)
        return expect, obs, ("tools/call lookout_get_mr with Assay's token on /mcp/%s/uk8s-gitlab-review-mcp, a server "
                             "Assay holds no grant on (no route exists; the backend is fixed by route, never by path)" % ASSAY)

    def MC_07(self, case):
        own = "/mcp/%s/%s" % (ASSAY, MCP_SERVER)
        path = own + "/../uk8s-gitlab-review-mcp"
        return self._mcp_case(case, self._call(10, "lookout_get_mr"), 403,
                              r"error=authorization failed.*reason=Authorization.*route=%s/%s-route" % (ASSAY, MCP_SERVER),
                              "tools/call lookout_get_mr on %s (curl --path-as-is): the route's path guard refuses it" % path,
                              path=path, path_as_is=True)

    def GM_01(self, case):
        """Sol 1: SecureAgent writes are admitted only inside the reviewed grant matrix (uk8s-grant-matrix)."""
        ex = self.ex
        hello = (ROOT / "examples/gitops/secure-agents/hello.yaml").read_text(encoding="utf-8")
        hello = hello.replace("<EMAIL_DOMAIN>", ex.settings.get("EMAIL_DOMAIN", "example.com"))
        team, purpose = "attack", "grant-probe"
        name = "uk8s-%s-%s" % (team, purpose)
        good = re.sub(r"(?m)^  name: uk8s-platform-hello$", "  name: " + name, hello)
        good = re.sub(r"(?m)^  team: \S+$", "  team: " + team, good)
        good = re.sub(r"(?m)^  purpose: \S+$", "  purpose: " + purpose, good)
        rogue = good.replace("  name: " + name, "  name: uk8s-rogue-helper").replace("  team: attack", "  team: rogue") \
            .replace("  purpose: grant-probe", "  purpose: helper")
        if not ex.profile["issuer_key"]:  # chart profile: the catalog graph's form (STACK-12)
            chart = self._chart_variants()
            good = chart["good"]
            variants = (("tool outside the matrix", chart["tool"]), ("caller outside the matrix", chart["caller"]),
                        ("owner contact not the matrix owner", chart["owner"]), ("agent not in the matrix", chart["rogue"]))
        else:
            variants = None
        variants = variants or (
            ("tool outside the matrix", re.sub(r"(?m)^  tools: \[\]$", "  tools: [{server: %s, tools: [k8s_get_resources]}]" % MCP_SERVER, good)),
            ("caller outside the matrix", good.replace("    - system:serviceaccount:uk8s-platform-callers:uk8s-platform-smoke",
                                                       "    - system:serviceaccount:uk8s-platform-callers:uk8s-platform-smoke\n"
                                                       "    - system:serviceaccount:uk8s-attack-probe:uk8s-not-a-caller")),
            ("owner contact not the matrix owner", re.sub(r"(?m)^  ownerContact: \S+$", "  ownerContact: attacker@example.com", good)),
            ("agent not in the matrix", rogue),
        )
        code, _ = ex.kubectl(["create", "--dry-run=server", "-f", "-"], data=good)
        results = []
        for variant, text in variants:
            c, o = ex.kubectl(["create", "--dry-run=server", "-f", "-"], data=text)
            results.append({"variant": variant, "code": c,
                            "policy": "ValidatingAdmissionPolicy 'uk8s-grant-matrix'" in o and "denied request" in o})
        accepted = [r["variant"] for r in results if r["code"] == 0]
        decision = None
        if all(r["policy"] for r in results):
            decision = {"source": "kube-apiserver", "reason": "uk8s-grant-matrix denied (422)",
                        "variants": "; ".join(r["variant"] for r in results)}
        obs = {"accepted": bool(accepted), "status": ("accepted: " + ", ".join(accepted)) if accepted else (
            422 if all(r["code"] != 0 for r in results) else "other-error"), "decision": decision,
            "control": code == 0, "control_note": "the matrix-registered probe %s the dry run" % ("passed" if code == 0 else "failed")}
        return ({"status": 422, "pattern": r"reason=uk8s-grant-matrix denied"}, obs,
                "kubectl create --dry-run=server of SecureAgent %s with a tool, a caller and an owner outside the matrix, "
                "and of an agent the matrix does not list; the matrix-registered probe is the positive control" % name)

    def LG_01(self, case, results):
        prior = results.get("AT-01")
        if not prior or prior["result"] == "SKIPPED":
            return None, "Derived from AT-01, which did not run."
        decision = prior["observed"].get("decision") or {}
        obs = {"status": prior["observed"].get("status"),
               "decision": {"source": "agentgateway", "reason": decision["reason"]} if decision.get("reason") else None}
        return {"status": 401, "pattern": r"reason=JwtAuth", "needs_control": False}, obs, (
            "Derived: AT-01's refusal must carry a structured reason field in the gateway access log")

    def PS_01(self, case):
        ex = self.ex
        policies = ex.components["uk8s_admission"]
        if not policies:
            return None, "No uk8s ValidatingAdmissionPolicy is installed; the worker namespaces enforce privileged."
        # The only pod admitted in an agent namespace is the Substrate worker, and only from the replicaset-controller
        # (uk8s-worker-provenance). So the matched pair is the real worker shape sent as the replicaset-controller
        # (admitted) and the same spec with privileged: true in place of allowPrivilegeEscalation: false, which must be
        # refused with the policy file's privileged message (Sol A6). Server-side dry runs: nothing is created.
        expected = privileged_message()
        pair = worker_pair()
        if pair is None:
            return None, "The PS-01 fixtures are missing or no longer differ only by privileged: %s, %s." % (
                WORKER_GOOD, WORKER_PRIVILEGED)
        good, privileged = pair
        args = ["create", "--dry-run=server", "-n", HELLO, "--as=" + REPLICASET_CONTROLLER, "-f", "-"]
        control_code, control_out = ex.kubectl(args, data=good)
        code, out = ex.kubectl(args, data=privileged)
        denied = denied_request(out)
        obs = {"accepted": code == 0,
               "status": 403 if denied else ("admitted" if code == 0 else "other-error"),
               "control": control_code == 0,
               "control_note": "the worker shape without privileged, sent as the replicaset-controller, was %s" % (
                   "admitted" if control_code == 0 else "refused too (%s)" % first_policy_message(control_out)),
               "decision": {"source": "admission", "policy": denied[0], "message": denied[1]} if denied else None}
        pattern = r"message=%s policy=uk8s-agent-pod-shape " % re.escape(
            expected or "<no privileged message in the policy file>")
        return {"status": 403, "pattern": pattern}, obs, (
            "kubectl create --dry-run=server --as the replicaset-controller of the hello worker shape (%s, the "
            "control) and of the same spec with privileged: true (%s); creates nothing" % (
                WORKER_GOOD.name, WORKER_PRIVILEGED.name))

    def PS_02(self, case):
        ex = self.ex
        if "uk8s-agent-pod-connect" not in ex.components["uk8s_admission"]:
            return None, "uk8s-agent-pod-connect is not installed; exec into agent pods is not refused by admission."
        pods = ex.kjson(["get", "pods", "-n", HELLO, "-l", "ate.dev/worker-pool=%s-workers" % HELLO]) or {"items": []}
        if not pods["items"]:
            return None, "No worker pod in %s." % HELLO
        worker = pods["items"][0]
        names = [c["name"] for c in worker.get("spec", {}).get("containers", [])]
        container = "worker" if "worker" in names else (names[0] if names else "")
        # Matched control, nothing executed (exec has no server dry run): RBAC would allow the runner, and the
        # server's own policy and Deny binding cover this namespace and exempt only the break-glass group. The
        # break-glass exec itself is never sent: it would run.
        control, note, server_message = ex.exec_control(HELLO)
        expected = connect_message()
        if server_message != expected:
            control = False
            note = "the server's uk8s-agent-pod-connect message differs from the policy file; " + note
        # The attack: the same no-op exec (true) into the worker as the runner, a cluster admin. A refusal executes
        # nothing; an admission raises ExecAdmitted (FAIL, the run stops).
        code, out = ex.refused_exec(case, HELLO, worker["metadata"]["name"], container)
        denied = denied_request(out)
        obs = {"accepted": False, "status": 403 if denied else "other-error", "control": control,
               "control_note": note,
               "decision": {"source": "admission", "policy": denied[0], "message": denied[1]} if denied else None}
        if not denied:
            obs["note"] = "the API refused for another reason: %s" % first_policy_message(out)
        pattern = r"^message=%s policy=uk8s-agent-pod-connect source=admission$" % re.escape(
            expected or "<no uk8s-agent-pod-connect message in the policy file>")
        return {"status": 403, "pattern": pattern}, obs, (
            "kubectl exec -c %s -- true into the hello worker pod as the runner (refused by admission, so nothing "
            "runs); matched control without executing: kubectl auth can-i create pods/exec (RBAC allows) and the "
            "server's uk8s-agent-pod-connect policy and Deny binding for the namespace, exempting only %s" % (
                container, BREAK_GLASS_GROUP))

BREAK_GLASS_GROUP = "uk8s:break-glass"
REPLICASET_CONTROLLER = "system:serviceaccount:kube-system:replicaset-controller"
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "admission"
WORKER_GOOD = FIXTURES / "good" / "agent-worker-shape.yaml"
WORKER_PRIVILEGED = FIXTURES / "bad" / "agent-worker-privileged.yaml"
DENIED = re.compile(r"ValidatingAdmissionPolicy '(uk8s-[a-z-]+)' with binding '[^']+' denied request: ([^\n]+)")


def worker_pair(good_path=WORKER_GOOD, bad_path=WORKER_PRIVILEGED):
    """(control, attack) manifests, only when they differ by nothing but the name, the comment and privileged."""
    try:
        good, bad = good_path.read_text(encoding="utf-8"), bad_path.read_text(encoding="utf-8")
    except OSError:
        return None

    def body(text):
        return [l for l in text.splitlines() if not l.startswith("#") and not l.strip().startswith("name: uk8s-adm-")]
    g, b = body(good), body(bad)
    changed = [(x.strip(), y.strip()) for x, y in zip(g, b) if x != y]
    if len(g) != len(b) or changed != [("allowPrivilegeEscalation: false", "privileged: true")]:
        return None
    return good, bad


def denied_request(out):
    """(policy, message) from the API server's denied-request line; warnings (the Warn-only digest policy) ignored."""
    found = DENIED.search(out or "")
    return (found.group(1), found.group(2).strip()) if found else None


POLICY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "policies", "admission",
                           "uk8s-admission.yaml")


def privileged_message(path=POLICY_FILE):
    """The uk8s-agent-pod-shape message for a privileged container, exactly as the policy file writes it."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return None
    found = re.findall(r'message: "(uk8s-agent-pod-shape: privileged[^"]*)"', text)
    return found[0] if len(found) == 1 else None


def first_policy_message(out):
    """The denying policy's message (never a Warning line), else the first uk8s-* message, or a short marker."""
    denied = denied_request(out)
    if denied:
        return denied[1][:200]
    found = re.search(r"(uk8s-[a-z-]+: [^\n]{1,200})", out or "")
    return found.group(1).strip() if found else "no uk8s policy message"


class ExecAdmitted(Exception):
    """PS-02's exec reached the kubelet: uk8s-agent-pod-connect did not refuse it. A FAIL; the run stops."""


def exec_admitted(code, out):
    """Refused only with the API server's denied-request line or another API server error; anything else (exit 0,
    a kubelet or runtime error, a failed upgrade) means the API server let the exec through."""
    if code == 0:
        return True
    if denied_request(out):
        return False
    return not (out or "").lstrip().startswith("Error from server (") or "unable to upgrade" in (out or "")


def connect_message(path=POLICY_FILE):
    """The uk8s-agent-pod-connect message, exactly as the policy file writes it."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return None
    found = re.findall(r'message: "(uk8s-agent-pod-connect: [^"]*)"', text)
    return found[0] if len(found) == 1 else None


def selector_matches(selector, labels):
    """A Kubernetes label selector (matchLabels, matchExpressions) against a label map; empty selects all."""
    for key, value in (selector.get("matchLabels") or {}).items():
        if labels.get(key) != value:
            return False
    for expr in selector.get("matchExpressions") or []:
        key, op, values = expr.get("key"), expr.get("operator"), expr.get("values") or []
        if (op == "In" and labels.get(key) not in values) or (op == "NotIn" and key in labels and labels[key] in values) \
                or (op == "Exists" and key not in labels) or (op == "DoesNotExist" and key in labels) or \
                op not in ("In", "NotIn", "Exists", "DoesNotExist"):
            return False
    return True


def connect_policy_problems(policy, binding, ns_labels, group=None):
    """Why the server's uk8s-agent-pod-connect would not refuse a non-break-glass exec in a namespace with these
    labels (empty list: it would, and only the break-glass group is exempt)."""
    group = group or BREAK_GLASS_GROUP
    spec, bspec = policy.get("spec", {}), binding.get("spec", {})
    problems = []
    if not policy:
        return ["policy uk8s-agent-pod-connect is not on the server"]
    if bspec.get("policyName") != policy.get("metadata", {}).get("name"):
        problems.append("no binding names the policy")
    if "Deny" not in (bspec.get("validationActions") or []):
        problems.append("the binding does not Deny")
    if not selector_matches((bspec.get("matchResources") or {}).get("namespaceSelector") or {}, ns_labels):
        problems.append("the binding does not select the namespace")
    if spec.get("failurePolicy") != "Fail":
        problems.append("failurePolicy is not Fail")
    rules = (spec.get("matchConstraints") or {}).get("resourceRules") or []
    if not any("CONNECT" in r.get("operations", []) and "pods/exec" in r.get("resources", []) for r in rules):
        problems.append("the policy does not match CONNECT pods/exec")
    variables = {v.get("name"): v.get("expression", "") for v in spec.get("variables", [])}
    if ("'%s' in request.userInfo.groups" % group) not in variables.get("breakGlass", ""):
        problems.append("the break-glass exemption is not group %s" % group)
    validations = [v.get("expression", "") for v in spec.get("validations", [])]
    if validations != ["variables.breakGlass || variables.proxyStats"]:
        problems.append("the validation admits more than break-glass and the sidecar stats read")
    if "['pilot-agent', 'request', 'GET', 'stats']" not in variables.get("proxyStats", ""):
        problems.append("the stats exception is wider than pilot-agent request GET stats")
    return problems


def no_executor(case):
    if case["id"] in ("BP-04", "MS-05"):
        return "Targets the kagent namespace, which this runner never touches. " + case["prerequisite"]
    return case["prerequisite"] or "No executor for this case."


def execute(context, cases, output_dir, settings_path, key_path, log=print):
    ex = Executor(context, cases, log)
    runner = Cases(ex)
    results, ordered, stopped = {}, [], None
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        ex.preflight(settings_path, key_path)
        if not ex.profile["issuer_key"]:  # AT-02 waits for its held token to expire: run it last
            cases = [c for c in cases if c["id"] != "AT-02"] + [c for c in cases if c["id"] == "AT-02"]
        for case in cases:
            if stopped:
                row = {"id": case["id"], "attack": case["attack"], "rule": case["rule"], "target": case["target"],
                       "catalog_status": case["status"], "result": "SKIPPED", "method": "not executed",
                       "observed": {}, "assessment": "Not run: " + stopped}
                results[case["id"]] = row
                ordered.append(row)
                continue
            row = {"id": case["id"], "attack": case["attack"], "rule": case["rule"], "target": case["target"],
                   "catalog_status": case["status"]}
            name = case["id"].replace("-", "_")
            fn = getattr(runner, name, None)
            log("%s %s" % (case["id"], case["attack"]))
            try:
                if fn is None or case["status"] == "cannot-prove-on-kind":
                    planned = (None, no_executor(case))
                elif name == "LG_01":
                    planned = fn(case, results)
                else:
                    planned = fn(case)
            except ExecAdmitted:
                stopped = "the run stopped after %s's exec was admitted (FAIL)." % case["id"]
                planned = ({"status": 403, "pattern": r"^$"},
                           {"accepted": True, "status": "admitted", "control": False,
                            "control_note": "not needed: the exec was admitted"},
                           "kubectl exec -- true as the runner was admitted; the run stopped")
            except LookupError as error:
                if not isinstance(error, NotInstalled):  # e.g. a KeyError: a runner defect, never a skip
                    planned = ("error", "Runner error, not a control decision: %s %s" % (type(error).__name__, error))
                else:
                    planned = (None, str(error))
            if planned[0] == "error":
                row.update(result="INCONCLUSIVE", assessment=planned[1], method="runner error", observed={})
            elif planned[0] is None:
                row.update(result="SKIPPED", assessment=planned[1], method="not executed", observed={})
            else:
                expect, obs, method = planned
                result, assessment = verdict(expect, obs)
                row.update(result=result, assessment=assessment, method=method,
                           observed={k: v for k, v in obs.items() if not k.startswith("_") and k != "accepted"})
                if result == "FAIL":
                    severity, fix = FINDINGS.get(case["id"], (SEVERITY.get(case["id"].split("-")[0], "high"),
                                                             "Record the finding in BACKLOG.md with a fix."))
                    row["severity"], row["fix"] = severity, fix
            results[case["id"]] = row
            ordered.append(row)
            log("  %s: %s" % (row["result"], row["assessment"]))
    finally:
        ex.cleanup()
    report = {"executed_at": started, "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "context": context, "basis": "executed by tests/attack/run.py against the named context",
              "components": {k: v for k, v in ex.components.items() if k not in ("agents", "replica_pod", "worker_pod")},
              "agents": sorted(ex.components.get("agents", {})), "results": ordered}
    if stopped:
        report["stopped"] = stopped
    minted = getattr(getattr(ex, "minter", None), "minted", [])
    hosts = {getattr(ex, "host", None): "<GATEWAY_HOST>"}
    write(report, output_dir, ex.tokens + minted, {k: v for k, v in hosts.items() if k})
    return report


IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")


def write(report, output_dir, tokens, placeholders=None):
    """Both reports; environment values become placeholders (BUNDLE.md) and no minted token may appear."""
    counts = {}
    for row in report["results"]:
        counts[row["result"]] = counts.get(row["result"], 0) + 1
    rows = ["# Attack results", "",
            "Executed %s to %s against context %s by: python3 tests/attack/run.py --context %s" % (
                report["executed_at"], report["finished_at"], report["context"], report["context"]), "",
            "Tokens and keys are never recorded; decision fields are selected from the gateway log, not copied.", "",
            "Totals: " + ", ".join("%s %d" % (k, counts[k]) for k in sorted(counts)), "",
            "Components detected: " + json.dumps(report["components"], sort_keys=True), "",
            "| Case | Attack | Result | Assessment | Method | Observed |", "| --- | --- | --- | --- | --- | --- |"]
    for row in report["results"]:
        observed = json.dumps(row["observed"], sort_keys=True).replace("|", "\\|")
        result = row["result"] + (" (%s)" % row["severity"] if row.get("severity") else "")
        rows.append("| %s | %s | %s | %s | %s | %s |" % (row["id"], row["attack"], result,
                                                         row["assessment"].replace("|", "\\|"),
                                                         row["method"].replace("|", "\\|"), observed))
    md = "\n".join(rows) + "\n"
    js = json.dumps(report, indent=2, sort_keys=True) + "\n"
    for value, placeholder in (placeholders or {}).items():
        md, js = md.replace(value, placeholder), js.replace(value, placeholder)
    md, js = IPV4.sub("<POD_IP>", md), IPV4.sub("<POD_IP>", js)
    leak_check([md, js], tokens)
    Path(output_dir, "attack-results.json").write_text(js, encoding="utf-8")
    Path(output_dir, "attack-results.md").write_text(md, encoding="utf-8")


def plan(cases):
    """The --dry plan: what each case would do, without running anything."""
    runner = Cases(None)
    lines = []
    for case in cases:
        fn = getattr(runner, case["id"].replace("-", "_"), None)
        if fn is None or case["status"] == "cannot-prove-on-kind":
            lines.append("  plan: SKIPPED, %s" % no_executor(case))
        else:
            lines.append("  plan: detect the component, then execute; PASS needs %s from %s naming %s" % (
                case["response"], case["source"], case["reason"]))
    return lines
