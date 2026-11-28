#!/usr/bin/env python3
"""Offline check of agent manifest sets against the MAN, SEC, MSH and ENC-009 rules listed in docs/FACTORY.md.

Usage: check_manifests.py DIR...
Each DIR is one agent set: the *.yaml and *.yml entries directly in it. It is not a schema check (see check_schema.py).
Python 3.11 or later, standard library only. Only reads files; never uses git or the network.
Exit codes: 0 clean, 1 findings, 2 usage error, unreadable file or unsupported YAML.
See docs/FACTORY.md. The rule texts live in rules/.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import re
import sys
from typing import NamedTuple

sys.dont_write_bytecode = True  # leave no tools/__pycache__ behind
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import check_bundle  # noqa: E402
import check_schema  # noqa: E402
import naming_yaml  # noqa: E402
from check_naming import Unreadable, UnsupportedYaml, get, safe, safe_name  # noqa: E402
from naming_yaml import Mapping, Scalar, Sequence  # noqa: E402

KAGENT, SUBSTRATE = "api.kagent.dev", "ate.dev"
NETWORK, ISTIO, RBAC = "networking.k8s.io", "security.istio.io", "rbac.authorization.k8s.io"
ISTIO_NETWORKING, AGENTGATEWAY = "networking.istio.io", "agentgateway.dev"
PLACEHOLDER = re.compile(r"<[A-Z][A-Z0-9_]*>")
PRINCIPAL = re.compile(r"(<[A-Z][A-Z0-9_]*>|[a-z0-9.-]+)/ns/(<[A-Z][A-Z0-9_]*>|[a-z0-9-]+)"
                       r"/sa/(<[A-Z][A-Z0-9_]*>|[a-z0-9-]+)")
CREDENTIAL_ENV = re.compile("KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH", re.IGNORECASE)
CREDENTIAL_HEADERS = ("authorization", "proxy-authorization", "x-api-key", "api-key", "cookie")
APP_LABELS = ("app.kubernetes.io/name", "app.kubernetes.io/part-of")
ENFORCE = "pod-security.kubernetes.io/enforce"
# MSH-011: istiod discovers only namespaces with this label (scripts/replica/istiod-values.yaml).
MESH_LABEL = "uk8s.io/mesh"
POD_SECURITY_EXCEPTION = "uk8s.io/pod-security-exception"


def substrate_worker_exception(doc, labels):
    """The one recorded SEC-010 exception (docs/KRO.md): a SecureAgent namespace hosts its Substrate v1.0.1 gVisor
    worker, which needs root, SYS_ADMIN and a hostPath, so enforcement is privileged; it must say so in the annotation
    and keep audit and warn at restricted, so every other pod is still reported (lab finding 2026-11-27)."""
    annotations = entries(get(doc.root, "metadata", "annotations"))
    return (value(labels[ENFORCE][1]) == "privileged"
            and POD_SECURITY_EXCEPTION in annotations
            and value(annotations[POD_SECURITY_EXCEPTION][1]) == "substrate-worker"
            and all(mode in labels and value(labels[mode][1]) == "restricted"
                    for mode in ("pod-security.kubernetes.io/audit", "pod-security.kubernetes.io/warn")))
NEGATIVE = ("notPrincipals", "notNamespaces", "notIpBlocks", "notRemoteIpBlocks", "notRequestPrincipals")
NOT_ALLOW = ("DENY", "AUDIT", "CUSTOM")
OPEN_MODES = ("PERMISSIVE", "DISABLE")
DIGEST = re.compile(r"[^\s@]+@sha256:[a-f0-9]{64}")
WRITE_VERBS = frozenset(("create", "update", "patch", "delete", "deletecollection"))
# resource -> (verbs that escalate, reason), from the Kubernetes RBAC good practices (SEC-011).
SENSITIVE = {resource: (verbs, reason) for resource, verbs, reason in (
    ("secrets", frozenset(("get", "list", "watch")), "reads Secrets"),
    ("serviceaccounts/token", frozenset(("create",)), "mints service account tokens"),
    ("pods/exec", frozenset(("create", "get")), "executes in pods"),
    ("pods/attach", frozenset(("create", "get")), "attaches to pods"),
    ("nodes/proxy", frozenset(("get", "list", "watch")) | WRITE_VERBS, "reaches the kubelet API"),
    ("certificatesigningrequests/approval", frozenset(("update", "patch")), "approves certificate requests"),
    ("validatingwebhookconfigurations", WRITE_VERBS, "controls admission webhooks"),
    ("mutatingwebhookconfigurations", WRITE_VERBS, "controls admission webhooks"),
)}
TLS_ORIGINATING = ("SIMPLE", "MUTUAL")
# Resources that define an agent's grants, credentials, egress or gateway policy (SEC-018).
AGENT_CONFIG = frozenset(("agents", "agenttemplates", "harnesses", "sandboxtemplates", "modelconfigs",
                          "modelproviderconfigs", "remotemcpservers", "egresspolicies", "workerpools",
                          "agentgatewaypolicies", "agentgatewaybackends"))
OPEN_JWT_MODES = ("Optional", "Permissive")


class Doc(NamedTuple):
    path: str
    line: int
    group: str
    kind: str
    name: str  # "" when missing or not a string
    namespace: str
    root: Mapping


class Finding(NamedTuple):
    path: str  # not scrubbed, so a caller can relativize it; every printer scrubs it
    line: int
    rule_id: str
    kind: str  # kind, name and reason are already safe to print
    name: str
    reason: str

    @property
    def message(self):
        return f"{self.rule_id}: {self.kind} {self.name}: {self.reason}"


# ------------------------------------------------------------------------- values


def value(node):
    """The text of a scalar YAML reads as a string, else "". A block's trailing newlines are dropped."""
    text = check_schema.string_of(node)
    return text.rstrip("\n") if text and node.block else text


def nonempty(node):
    text = value(node)
    return text if text.strip() else ""


def is_true(node):
    return isinstance(node, Scalar) and check_schema.kind_of(node) == "boolean" and node.text == "true"


def is_null(node):
    return node is None or (isinstance(node, Scalar) and check_schema.kind_of(node) == "null")


def listed(node):
    return node.items if isinstance(node, Sequence) else []


def entries(node):
    return node.entries if isinstance(node, Mapping) else {}


def line_of(node, *keys):
    """The line of the node at the key path, or of the deepest enclosing node that exists."""
    for key in keys:
        child = get(node, key)
        if child is None:
            break
        node = child
    return node.line


@functools.lru_cache(maxsize=None)
def cluster_scoped():
    """(group, kind) of every cluster-scoped kind: core, RBAC and those the vendored schemas mark Cluster."""
    found = {("", "Namespace"), (RBAC, "ClusterRole"), (RBAC, "ClusterRoleBinding")}
    for name in check_schema.SCHEMA_FILES:
        try:
            with open(os.path.join(check_schema.SCHEMA_DIR, name), "rb") as handle:
                crds = json.loads(handle.read().decode("utf-8"))["crds"]
            found.update((crd["group"], crd["kind"]) for crd in crds if crd["scope"] == "Cluster")
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            raise check_schema.SchemaUnavailable(name) from None
    return frozenset(found)


# ------------------------------------------------------------------------ loading


def yaml_entries(directory, boundary):
    """(name, full path, why it cannot be read or "") for each YAML-named entry directly in the directory."""
    inside = os.path.realpath(boundary)
    for name in sorted(os.listdir(directory)):
        if not name.endswith((".yaml", ".yml")):
            continue
        full = os.path.join(directory, name)
        problem = ""
        if os.path.islink(full):
            if not (check_bundle._inside(os.path.realpath(full), inside) and os.path.isfile(full)):
                problem = "the link is broken, leaves the root or is not to a regular file"
        elif not os.path.isfile(full):
            problem = "not a regular file"
        yield name, full, problem


def load_file(full, display):
    """The documents of one file that are checked. Raises Unreadable or UnsupportedYaml."""
    try:
        with open(full, "rb") as handle:
            text = handle.read().decode("utf-8-sig")
    except (OSError, UnicodeError) as error:
        raise Unreadable(display, error) from None
    try:
        roots = naming_yaml.parse(text)
    except naming_yaml.YamlError as error:
        raise UnsupportedYaml(display, error.line, error.construct) from None
    docs = []
    for root in roots:
        api_version, kind = nonempty(get(root, "apiVersion")), nonempty(get(root, "kind"))
        if not api_version or not kind:
            continue
        # kubectl unwraps a list, which would hide its items from every rule.
        if kind.endswith("List") or isinstance(get(root, "items"), Sequence):
            raise UnsupportedYaml(display, root.entries["kind"][0], "list document")
        group = api_version.split("/")[0] if "/" in api_version else ""
        docs.append(Doc(display, root.line, group, kind, nonempty(get(root, "metadata", "name")),
                        nonempty(get(root, "metadata", "namespace")), root))
    return docs


# ------------------------------------------------------------------------- checks


class SetCheck:
    """The findings of one agent set."""

    def __init__(self, directory, docs, terms):
        self.directory, self.docs, self.terms = directory, docs, terms
        self.findings = []
        namespaces = self.of("", "Namespace")
        self.namespace_count = len(namespaces)
        self.namespace = namespaces[0].name if len(namespaces) == 1 else ""
        self.index = {(doc.group, doc.kind, doc.name) for doc in docs if doc.name}

    def of(self, group, *kinds):
        return [doc for doc in self.docs if doc.group == group and doc.kind in kinds]

    def echo(self, text):
        return safe_name(text, self.terms) if text else "-"

    def report(self, rule_id, doc, line, reason):
        self.findings.append(Finding(doc.path, line, rule_id, self.echo(doc.kind), self.echo(doc.name), reason))

    def missing(self, rule_id, kind, reason):
        self.findings.append(Finding(self.directory, 1, rule_id, kind, "-", reason))

    def run(self):
        if self.namespace_count != 1:
            self.missing("MAN-003", "Namespace", f"expected exactly one Namespace, found {self.namespace_count}")
        seen = set()
        for doc in self.docs:
            self.metadata(doc)
            self.ambient(doc)
            if self.namespace:
                self.membership(doc, seen)
                self.references(doc)
            key = (doc.group, doc.kind)
            if key == ("", "Secret"):
                self.report("SEC-001", doc, doc.line, "Secret object in an agent set: reference a secret store instead")
            elif key == ("", "Namespace"):
                self.namespace_labels(doc)
            elif key in ((KAGENT, "Agent"), (KAGENT, "AgentTemplate")):
                self.tool_grants(doc)
            elif key in ((KAGENT, "Harness"), (KAGENT, "SandboxTemplate"), (KAGENT, "RemoteMCPServer"),
                         (KAGENT, "ModelConfig")):
                self.credentials(doc)
                self.passthrough(doc)
            elif key == (SUBSTRATE, "WorkerPool"):
                self.worker_image(doc)
            elif key == (KAGENT, "EgressPolicy"):
                self.egress_origins(doc)
            elif key == (NETWORK, "NetworkPolicy"):
                self.network_policy(doc)
            elif doc.group == RBAC and doc.kind in ("Role", "ClusterRole"):
                self.role(doc)
            elif doc.group == RBAC and doc.kind in ("RoleBinding", "ClusterRoleBinding"):
                self.binding(doc)
            elif key == (ISTIO, "PeerAuthentication"):
                self.peer_authentication(doc)
            elif key == (ISTIO, "AuthorizationPolicy"):
                self.authorization_policy(doc)
            elif key == (ISTIO_NETWORKING, "DestinationRule"):
                self.destination_rule(doc)
            elif key == (AGENTGATEWAY, "AgentgatewayPolicy"):
                self.gateway_policy(doc)
        self.required_policies()
        self.request_authentication()
        return sorted(self.findings, key=lambda finding: (finding.path, finding.line))

    # MAN-002 and MAN-003

    def metadata(self, doc):
        required = [("name",)]
        if (doc.group, doc.kind) not in cluster_scoped():
            required.append(("namespace",))
        required.extend(("labels", label) for label in APP_LABELS)
        for keys in required:
            if not nonempty(get(doc.root, "metadata", *keys)):
                what = f"label {keys[1]}" if keys[0] == "labels" else f"metadata.{keys[0]}"
                self.report("MAN-002", doc, line_of(doc.root, "metadata", *keys), f"missing {what}")

    def membership(self, doc, seen):
        scoped = (doc.group, doc.kind) not in cluster_scoped()
        if scoped and doc.namespace and doc.namespace != self.namespace:
            self.report("MAN-003", doc, line_of(doc.root, "metadata", "namespace"),
                        f"namespace {self.echo(doc.namespace)} is not the set's namespace")
        key = (doc.group, doc.kind, doc.namespace if scoped else "", doc.name)
        if doc.name and (doc.group, doc.kind) != ("", "Namespace"):  # Namespaces are covered by the count
            if key in seen:
                self.report("MAN-003", doc, line_of(doc.root, "metadata", "name"), "duplicate document")
            seen.add(key)

    def references(self, doc):
        if doc.group != KAGENT:
            return
        spec = get(doc.root, "spec")
        if doc.kind == "Agent":
            self.reference(doc, get(spec, "harnessRef"), "Harness")
            self.reference(doc, get(spec, "template", "ref"), "AgentTemplate")
            self.template_references(doc, get(spec, "template", "inline"))
            for node in listed(get(spec, "egressPolicyRefs")):
                self.reference(doc, node, "EgressPolicy")
        elif doc.kind == "AgentTemplate":
            self.template_references(doc, spec)
        elif doc.kind == "Harness":
            self.reference(doc, get(spec, "substrate", "workerPoolRef"), "WorkerPool", SUBSTRATE)

    def template_references(self, doc, template):
        self.reference(doc, get(template, "modelConfig"), "ModelConfig")
        for tool in listed(get(template, "tools")):
            self.reference(doc, get(tool, "mcp", "server"), "RemoteMCPServer")

    def reference(self, doc, node, kind, group=KAGENT):
        """At most one finding for one reference object. Targets resolve by name only."""
        if node is None:
            return
        namespace, name = nonempty(get(node, "namespace")), nonempty(get(node, "name"))
        server_kind, api_group = get(node, "kind"), nonempty(get(node, "apiGroup"))
        if namespace and namespace != self.namespace:
            reason = f"reference outside the set: namespace {self.echo(namespace)}"
        elif kind == "RemoteMCPServer" and (server_kind is not None and value(server_kind) != kind
                                            or api_group and api_group != KAGENT):
            reason = "reference is not a RemoteMCPServer"
        elif not name:
            reason = f"reference without a name to a {kind}"
        elif (group, kind, name) not in self.index:
            reason = f"no {kind} named {self.echo(name)} in the set"
        else:
            return
        self.report("MAN-003", doc, line_of(node, "name"), reason)

    # SEC

    def tool_grants(self, doc):
        spec = get(doc.root, "spec")
        template = spec if doc.kind == "AgentTemplate" else get(spec, "template", "inline")
        for tool in listed(get(template, "tools")):
            if "mcp" not in entries(tool):
                continue
            mcp = get(tool, "mcp")
            tools = get(mcp, "tools")
            if tools is None:
                self.report("SEC-002", doc, mcp.line, "tools omitted: every server tool is exposed")
            elif not listed(tools):
                self.report("SEC-002", doc, tools.line, "tools empty: every server tool is exposed")
            for item in listed(tools):
                if isinstance(item, Scalar) and "*" in item.text:
                    self.report("SEC-002", doc, item.line, "wildcard tool name")
                elif not nonempty(item):
                    self.report("SEC-002", doc, item.line, "tool entry is not a name")

    def credentials(self, doc):
        spec = get(doc.root, "spec")
        if doc.kind in ("Harness", "SandboxTemplate"):
            for item in listed(get(spec, "env")):
                name = value(get(item, "name"))
                if CREDENTIAL_ENV.search(name):
                    self.report("SEC-004", doc, line_of(item, "name"), f"credential-like env name {self.echo(name)}")
        elif doc.kind == "RemoteMCPServer":
            for item in listed(get(spec, "headersFrom")):
                name = value(get(item, "name"))
                if "value" in entries(item) and name.lower() in CREDENTIAL_HEADERS:
                    self.report("SEC-004", doc, line_of(item, "value"), f"literal credential header {self.echo(name)}")
        else:
            azure = entries(get(spec, "azureOpenAI"))
            if "azureAdToken" in azure:
                self.report("SEC-004", doc, azure["azureAdToken"][0], "literal credential in azureOpenAI.azureAdToken")
            for key, (line, _) in entries(get(spec, "defaultHeaders")).items():
                if key.lower() in CREDENTIAL_HEADERS:
                    self.report("SEC-004", doc, line, f"literal credential in default header {self.echo(key)}")

    def passthrough(self, doc):
        node = get(doc.root, "spec", "tokenPassthrough")
        if doc.kind in ("RemoteMCPServer", "ModelConfig") and is_true(node):
            self.report("SEC-012", doc, node.line, "tokenPassthrough forwards the caller's token")
        verify = get(doc.root, "spec", "tls", "disableVerify")
        if doc.kind in ("RemoteMCPServer", "ModelConfig") and is_true(verify):
            self.report("ENC-009", doc, verify.line, "tls.disableVerify turns off certificate verification")

    def gateway_policy(self, doc):
        spec = get(doc.root, "spec")
        key = get(spec, "backend", "auth", "key")
        if key is not None:
            self.report("SEC-005", doc, key.line, "inline backend auth key: use secretRef")
        action = get(spec, "backend", "mcp", "authorization", "action")
        if value(action) == "Deny":
            self.report("SEC-003", doc, action.line, "MCP authorization uses Deny: use Allow or Require")
        mode = get(spec, "traffic", "jwtAuthentication", "mode")
        if value(mode) in OPEN_JWT_MODES:
            self.report("SEC-008", doc, mode.line, f"jwtAuthentication mode {value(mode)}: use Strict")

    def worker_image(self, doc):
        node = get(doc.root, "spec", "workerImage")
        text = value(node)
        if node is not None and not PLACEHOLDER.fullmatch(text) and not DIGEST.fullmatch(text):
            self.report("SEC-013", doc, node.line, "workerImage is not pinned by sha256 digest")

    def egress_origins(self, doc):
        for item in listed(get(doc.root, "spec", "destinations")):
            origin = get(item, "origin")
            line = line_of(item, "origin")
            if isinstance(origin, Scalar) and "*" in origin.text:
                self.report("SEC-006", doc, line, "wildcard origin")
            elif not PLACEHOLDER.fullmatch(value(origin)):
                self.report("SEC-006", doc, line, "origin must be a gateway placeholder such as <GATEWAY_ORIGIN>")

    def network_policy(self, doc):
        spec = get(doc.root, "spec")
        if not is_null(spec) and not isinstance(spec, Mapping):
            self.report("SEC-006", doc, spec.line, "spec is not a mapping")
        for field, peers_key, anywhere in (("egress", "to", "egress rule allows any destination"),
                                           ("ingress", "from", "ingress rule allows any source")):
            rules = get(spec, field)
            if not is_null(rules) and not isinstance(rules, Sequence):
                self.report("SEC-006", doc, rules.line, f"{field} is not a list")
            for rule in listed(rules):
                peers = listed(get(rule, peers_key))
                if not peers:
                    self.report("SEC-006", doc, line_of(rule, peers_key), anywhere)
                for peer in peers:
                    labels = get(peer, "namespaceSelector", "matchLabels")
                    if "ipBlock" in entries(peer):
                        self.report("SEC-006", doc, peer.line, "ipBlock peer")
                    elif not entries(labels):
                        self.report("SEC-006", doc, peer.line, "peer without a namespace selector")

    def namespace_labels(self, doc):
        labels = entries(get(doc.root, "metadata", "labels"))
        line = line_of(doc.root, "metadata", "labels")
        if ENFORCE not in labels:
            self.report("SEC-010", doc, line, f"missing {ENFORCE}")
        elif value(labels[ENFORCE][1]) != "restricted" and not substrate_worker_exception(doc, labels):
            self.report("SEC-010", doc, labels[ENFORCE][0], f"{ENFORCE} not restricted")
        if "istio.io/rev" not in labels or not nonempty(labels["istio.io/rev"][1]):
            self.report("MSH-005", doc, line, "missing istio.io/rev")
        if "istio-injection" in labels:
            self.report("MSH-005", doc, labels["istio-injection"][0], "istio-injection label")
        if MESH_LABEL not in labels or value(labels[MESH_LABEL][1]) != "enabled":
            self.report("MSH-011", doc, labels[MESH_LABEL][0] if MESH_LABEL in labels else line,
                        f"missing {MESH_LABEL}: enabled (istiod would not discover the namespace)")

    def role(self, doc):
        def wrong(node, what):
            self.report("SEC-011", doc, node.line, f"{what} has the wrong type")

        rules = get(doc.root, "rules")
        if not is_null(rules) and not isinstance(rules, Sequence):
            wrong(rules, "rules")
        for rule in listed(rules):
            if not is_null(rule) and not isinstance(rule, Mapping):
                wrong(rule, "a rules entry")
            for field in ("verbs", "resources", "apiGroups"):
                node = get(rule, field)
                if not is_null(node) and not isinstance(node, Sequence):
                    wrong(node, field)
                for item in listed(node):
                    if not isinstance(item, Scalar) or check_schema.kind_of(item) != "string":
                        wrong(item, f"an entry of {field}")
                    elif "*" in item.text:
                        self.report("SEC-011", doc, item.line, f"wildcard * in {field}")
                    elif field == "verbs" and value(item) in ("escalate", "bind", "impersonate"):
                        self.report("SEC-011", doc, item.line, f"verb {value(item)}")
            verbs = {value(item) for item in listed(get(rule, "verbs"))}
            for item in listed(get(rule, "resources")):
                escalating, reason = SENSITIVE.get(value(item), (frozenset(), ""))
                if verbs & escalating:
                    self.report("SEC-011", doc, item.line, f"{reason} ({value(item)})")
                if value(item) in AGENT_CONFIG and verbs & WRITE_VERBS:
                    self.report("SEC-018", doc, item.line, f"writes agent configuration ({value(item)})")

    def binding(self, doc):
        name = nonempty(get(doc.root, "roleRef", "name"))
        line = line_of(doc.root, "roleRef", "name")
        if name == "cluster-admin":
            self.report("SEC-011", doc, line, "binds cluster-admin")
        elif not name:
            self.report("SEC-011", doc, line, "roleRef has no name")

    # MSH

    def ambient(self, doc):
        labels = [get(doc.root, "metadata", "labels")]
        if (doc.group, doc.kind) == (SUBSTRATE, "WorkerPool"):
            labels.append(get(doc.root, "spec", "template", "labels"))
        for found in map(entries, labels):
            if "istio.io/dataplane-mode" in found and value(found["istio.io/dataplane-mode"][1]) == "ambient":
                self.report("MSH-004", doc, found["istio.io/dataplane-mode"][0], "ambient data plane label")
            if "istio.io/use-waypoint" in found:
                self.report("MSH-004", doc, found["istio.io/use-waypoint"][0],
                            "ambient waypoint label istio.io/use-waypoint")

    def namespace_wide(self, doc):
        return doc.namespace == self.namespace and "selector" not in entries(get(doc.root, "spec"))

    def peer_authentication(self, doc):
        before = len(self.findings)

        def mapping(node, what):
            if not is_null(node) and not isinstance(node, Mapping):
                self.report("MSH-001", doc, node.line, f"{what} is not a mapping")

        def mode(node):
            mapping(node, "mtls")
            found = get(node, "mode")
            if value(found) in OPEN_MODES:
                self.report("MSH-001", doc, found.line, f"mtls mode {value(found)}")
            elif not is_null(found) and not value(found):
                self.report("MSH-001", doc, found.line, "mtls mode is not a string")

        spec = get(doc.root, "spec")
        mapping(spec, "spec")
        mode(get(spec, "mtls"))
        ports = get(spec, "portLevelMtls")
        mapping(ports, "portLevelMtls")
        for _, port in entries(ports).values():
            mode(port)
        if (self.namespace and self.namespace_wide(doc) and len(self.findings) == before
                and value(get(spec, "mtls", "mode")) != "STRICT"):
            self.report("MSH-001", doc, line_of(doc.root, "spec", "mtls", "mode"),
                        "namespace-wide PeerAuthentication is not STRICT")

    def authorization_policy(self, doc):
        spec = get(doc.root, "spec")
        if not is_null(spec) and not isinstance(spec, Mapping):
            self.report("MSH-003", doc, spec.line, "spec is not a mapping")
        if value(get(spec, "action")) in NOT_ALLOW or "rules" not in entries(spec):
            return
        rules = get(spec, "rules")
        if not is_null(rules) and not isinstance(rules, Sequence):
            self.report("MSH-003", doc, rules.line, "rules is not a list")
        for rule in listed(rules):
            sources = listed(get(rule, "from"))
            if not sources:
                self.report("MSH-003", doc, line_of(rule, "from"), "ALLOW rule without from")
            for item in sources:
                source = get(item, "source")
                if any(key in entries(source) for key in NEGATIVE):
                    self.report("MSH-002", doc, source.line, "negative match in an ALLOW policy")
                principals = listed(get(source, "principals"))
                if not principals:
                    self.report("MSH-003", doc, line_of(item, "source", "principals"), "source without principals")
                for principal in principals:
                    if not PRINCIPAL.fullmatch(value(principal)):
                        self.report("MSH-003", doc, principal.line, "principal is not an exact workload identity")

    def destination_rule(self, doc):
        """MSH-010: every TLS-originating setting verifies the server's CA and names."""
        spec = get(doc.root, "spec")
        policies = [get(spec, "trafficPolicy")]
        policies += [get(subset, "trafficPolicy") for subset in listed(get(spec, "subsets"))]
        settings = []
        for policy in policies:
            settings.append(get(policy, "tls"))
            settings.extend(get(port, "tls") for port in listed(get(policy, "portLevelSettings")))
        for tls in settings:
            if value(get(tls, "mode")) not in TLS_ORIGINATING:
                continue
            if is_true(get(tls, "insecureSkipVerify")):
                self.report("MSH-010", doc, line_of(tls, "insecureSkipVerify"), "insecureSkipVerify is set")
            elif not (nonempty(get(tls, "caCertificates")) or nonempty(get(tls, "credentialName"))):
                self.report("MSH-010", doc, tls.line, "TLS origination without caCertificates or credentialName")
            elif not listed(get(tls, "subjectAltNames")):
                self.report("MSH-010", doc, tls.line, "TLS origination without subjectAltNames")

    def request_authentication(self):
        """MSH-009: a RequestAuthentication alone admits requests that carry no token."""
        def requires_token(doc):
            spec = get(doc.root, "spec")
            return value(get(spec, "action")) not in NOT_ALLOW and any(
                listed(get(item, "source", "requestPrincipals"))
                for rule in listed(get(spec, "rules")) for item in listed(get(rule, "from")))

        if any(map(requires_token, self.of(ISTIO, "AuthorizationPolicy"))):
            return
        for doc in self.of(ISTIO, "RequestAuthentication"):
            self.report("MSH-009", doc, doc.line, "no ALLOW AuthorizationPolicy requires requestPrincipals")

    def required_policies(self):
        def default_deny(doc):
            spec = get(doc.root, "spec")
            selector, types = get(spec, "podSelector"), {value(item) for item in listed(get(spec, "policyTypes"))}
            return (isinstance(selector, Mapping) and not selector.entries and {"Ingress", "Egress"} <= types
                    and not {"ingress", "egress"} & entries(spec).keys())

        def allow_nothing(doc):
            spec = get(doc.root, "spec")
            return isinstance(spec, Mapping) and not spec.entries

        if not any(map(default_deny, self.of(NETWORK, "NetworkPolicy"))):
            self.missing("SEC-006", "NetworkPolicy", "no default-deny NetworkPolicy")
        if not any(map(allow_nothing, self.of(ISTIO, "AuthorizationPolicy"))):
            self.missing("MSH-002", "AuthorizationPolicy", "no allow-nothing AuthorizationPolicy")
        if self.namespace and not any(
                self.namespace_wide(doc) and value(get(doc.root, "spec", "mtls", "mode")) == "STRICT"
                for doc in self.of(ISTIO, "PeerAuthentication")):
            self.missing("MSH-001", "PeerAuthentication", "no namespace-wide STRICT PeerAuthentication")


def check_set(directory, docs, terms):
    """Findings for the documents of one set, sorted by path then line."""
    return SetCheck(directory, docs, terms).run()


def check_directory(directory, terms):
    """Findings for one DIR. Raises Unreadable or UnsupportedYaml at the first entry that cannot be checked."""
    try:
        if not os.path.isdir(directory):
            raise NotADirectoryError
        found = list(yaml_entries(directory, directory))
    except (OSError, ValueError) as error:
        raise Unreadable(directory, error) from None
    docs = []
    for name, full, problem in found:
        display = os.path.join(directory, name)
        if problem:
            raise Unreadable(display, OSError())
        docs.extend(load_file(full, display))
    return check_set(directory, docs, terms)


# ---------------------------------------------------------------------------- CLI

USAGE = "usage: check_manifests.py DIR..."


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse's text echoes raw arguments
        raise check_bundle.UsageError(f"bad arguments; {USAGE}")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    terms = []
    try:
        parser = _Parser(prog="check_manifests.py", usage=USAGE.removeprefix("usage: "), allow_abbrev=False,
                         description=__doc__.splitlines()[0],
                         epilog="Exit codes: 0 clean, 1 findings, 2 error.")
        parser.add_argument("paths", metavar="DIR", nargs="+", help="directory holding one agent set")
        args = parser.parse_args(argv)
        terms = check_bundle.load_denylist(None) or []
        cluster_scoped()
        findings = [finding for path in args.paths for finding in check_directory(path, terms)]
        for finding in sorted(findings, key=lambda found: (found.path, found.line)):
            print(f"manifests: {safe(finding.path, terms, sys.maxsize)}:{finding.line}: {finding.message}")
        return 1 if findings else 0
    except check_bundle.UsageError as error:
        message = f"error: {error}"
    except check_schema.SchemaUnavailable as error:
        message = f"error: cannot load the vendored schema {error}"
    except UnsupportedYaml as error:
        message = f"{safe(error.path, terms, sys.maxsize)}:{error.line}: unsupported YAML: {error.construct}"
    except Unreadable as error:
        message = f"{safe(error.path, terms, sys.maxsize)}: unreadable file ({error.error_type})"
    except Exception as error:  # never echo content from an unexpected failure
        message = f"internal error: {type(error).__name__}"
    print(f"manifests: {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
