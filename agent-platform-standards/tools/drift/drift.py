#!/usr/bin/env python3
"""Read-only comparison of rendered agent GitOps and TEST API declarations."""
import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_bundle
import check_naming
from check_schema import kind_of
from naming_yaml import Mapping, Scalar, Sequence, YamlError, parse

KAGENT = 'api.kagent.dev'
AGW = 'agentgateway.dev'
GATEWAY = 'gateway.networking.k8s.io'
ISTIO = 'security.istio.io'
NETWORK = 'networking.k8s.io'
ROUTE = (GATEWAY, 'HTTPRoute')
POLICY = (AGW, 'AgentgatewayPolicy')
AGENT = (KAGENT, 'Agent')
TEMPLATE = (KAGENT, 'AgentTemplate')
BACKEND = (AGW, 'AgentgatewayBackend')
PEER = (ISTIO, 'PeerAuthentication')
AUTH = (ISTIO, 'AuthorizationPolicy')
NET = (NETWORK, 'NetworkPolicy')
SERVICE = ('', 'Service')
POD = ('', 'Pod')
NAMESPACE = ('', 'Namespace')
REMOTE = (KAGENT, 'RemoteMCPServer')
AGENT_CONFIG = {
    (KAGENT, 'Harness'): 'harnesses',
    (KAGENT, 'ModelConfig'): 'modelconfigs',
    (KAGENT, 'EgressPolicy'): 'egresspolicies',
    (KAGENT, 'SandboxTemplate'): 'sandboxtemplates',
    ('ate.dev', 'WorkerPool'): 'workerpools',
}
WORKLOADS = {('apps', kind) for kind in ('Deployment', 'StatefulSet', 'DaemonSet')} | {('batch', 'Job'), ('batch', 'CronJob')}
INGRESS = (NETWORK, 'Ingress')
UNSUPPORTED_ROUTES = {(GATEWAY, kind) for kind in ('GRPCRoute', 'TCPRoute', 'TLSRoute', 'UDPRoute')}
UNSUPPORTED_ROUTES |= {('networking.istio.io', 'VirtualService'), (KAGENT, 'AgentRoute')}
RESOURCES = {
    ROUTE: 'httproutes', POLICY: 'agentgatewaypolicies', AGENT: 'agents', TEMPLATE: 'agenttemplates',
    BACKEND: 'agentgatewaybackends', PEER: 'peerauthentications', AUTH: 'authorizationpolicies',
    NET: 'networkpolicies', SERVICE: 'services', POD: 'pods', INGRESS: 'ingresses',
    REMOTE: 'remotemcpservers', (GATEWAY, 'Gateway'): 'gateways', NAMESPACE: 'namespaces',
    ('apps', 'Deployment'): 'deployments', ('apps', 'StatefulSet'): 'statefulsets',
    ('apps', 'DaemonSet'): 'daemonsets', ('batch', 'Job'): 'jobs', ('batch', 'CronJob'): 'cronjobs',
    (GATEWAY, 'GRPCRoute'): 'grpcroutes', (GATEWAY, 'TCPRoute'): 'tcproutes',
    (GATEWAY, 'TLSRoute'): 'tlsroutes', (GATEWAY, 'UDPRoute'): 'udproutes',
    ('networking.istio.io', 'VirtualService'): 'virtualservices',
    (KAGENT, 'AgentRoute'): 'agentroutes',
    **AGENT_CONFIG,
}
OPTIONAL = UNSUPPORTED_ROUTES | WORKLOADS | AGENT_CONFIG.keys() | {BACKEND}
MATRIX_KEYS = {'mesh_root', 'namespaces', 'gateway', 'grants'}
GATEWAY_KEYS = {'namespace', 'name', 'principal', 'pod_labels'}
GRANT_KEYS = {'namespace', 'agent', 'server', 'backend', 'subject', 'tools'}
# RT-01: a row may name its server's namespace (the SecureAgent grant's spec.tools[].namespace); drift compares grants
# per agent namespace and server name, so the field is checked for shape only.
GRANT_OPTIONAL = {'server_namespace'}
SUBJECT = re.compile(r'jwt\.sub\s*==\s*("[^"\\*]+")')
TOOL_RULE = re.compile(SUBJECT.pattern + r'\s*&&\s*mcp\.tool\.name\s*(?:==\s*("[^"\\*]+")|in\s*(\[.*\]))')
NAME = re.compile(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?|<[A-Z][A-Z0-9_]*>')
TOOL = check_naming.TOOL_NAME
FIXES = {
    'SEC-001': ('high', 'Replace literal credentials with references and rotate exposed values.'),
    'SEC-002': ('high', 'Reconcile explicit per-server tool names with the approved grant matrix.'),
    'SEC-003': ('high', 'Bind the MCP backend to an Allow policy with exactly the approved subjects and tools.'),
    'SEC-008': ('high', 'Attach one whole-route Strict JWT policy with issuers, route-specific audiences, JWKS and explicit allowed subjects.'),
    'SEC-009': ('high', 'Keep backends internal and restrict ingress to the approved gateway pods and mesh identity.'),
    'MSH-001': ('high', 'Declare one STRICT mesh-root baseline and remove weaker namespace, workload and port overrides.'),
    'MSH-011': ('high', 'Label the namespace uk8s.io/mesh=enabled with the revision label and roll the pod so it gets a mesh data plane.'),
    'DRF-001': ('medium', 'Reconcile the audited resource with GitOps or update the approved GitOps input through review.'),
}
LIMITS = [
    'TEST configuration evidence only; live collection is untested on a cluster.',
    'Runtime JWT rejection, CNI enforcement, effective mesh policy and reachability require separate evidence.',
    'Secret payloads are checked only in GitOps. The collector never requests Kubernetes Secrets.',
]


class InputError(Exception):
    """An input or collection error with a public-safe diagnostic."""


def pairs(items):
    result = dict(items)
    if len(result) != len(items):
        raise InputError('Duplicate JSON key.')
    return result


def read_json(raw):
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=reject_constant)


def reject_constant(_):
    raise InputError('Non-finite JSON number.')


def at(obj, *path, default=None):
    for key in path:
        if not isinstance(obj, dict) or key not in obj:
            return default
        obj = obj[key]
    return obj


def yaml_value(node):
    if isinstance(node, Mapping):
        return {key: yaml_value(child) for key, (_, child) in node.entries.items()}
    if isinstance(node, Sequence):
        return [yaml_value(child) for child in node.items]
    convert = {'integer': int, 'number': float, 'null': lambda _: None,
               'boolean': lambda text: text == 'true'}
    return convert.get(kind_of(node), str)(node.text)


def naming_node(value):
    if isinstance(value, dict):
        return Mapping({key: (1, naming_node(child)) for key, child in value.items()}, 1)
    if isinstance(value, list):
        return Sequence([naming_node(child) for child in value], 1)
    return Scalar(value if isinstance(value, str) else '', 1, quoted=isinstance(value, str))


def text(value):
    return isinstance(value, str) and bool(value.strip()) and '*' not in value


def names(value, pattern=NAME):
    return (isinstance(value, list) and bool(value) and
            all(isinstance(item, str) and pattern.fullmatch(item) for item in value) and
            len(set(value)) == len(value))


def matrix(path):
    data = read_json(path.read_text(encoding='utf-8'))
    # 'agents' (owner team, owner contact and callers per SecureAgent) is optional here: it feeds the admission
    # ConfigMap (tools/kro/grant_matrix.py, policies/kro/uk8s-grant-matrix.yaml) and is validated there.
    if not isinstance(data, dict) or data.keys() - {'agents'} != MATRIX_KEYS:
        raise InputError('Invalid audit matrix fields.')
    root, namespaces, gateway, grants = (data[k] for k in ('mesh_root', 'namespaces', 'gateway', 'grants'))
    if not names([root]) or not names(namespaces) or root in namespaces:
        raise InputError('Invalid audit namespaces or mesh root.')
    if (not isinstance(gateway, dict) or gateway.keys() != GATEWAY_KEYS or
            not all(names([gateway[k]]) for k in ('namespace', 'name')) or
            not text(gateway['principal']) or not re.fullmatch(
                r'[^/\s]+/ns/' + re.escape(gateway['namespace']) + r'/sa/[^/\s]+', gateway['principal']) or
            not isinstance(gateway['pod_labels'], dict) or not gateway['pod_labels'] or
            not all(text(key) and text(value) for key, value in gateway['pod_labels'].items())):
        raise InputError('Invalid approved gateway identity.')
    if gateway['namespace'] in namespaces or gateway['namespace'] == root:
        raise InputError('The gateway, mesh root and audited namespaces must be distinct.')
    if not isinstance(grants, list):
        raise InputError('Invalid grant matrix.')
    seen = set()
    for row in grants:
        if (not isinstance(row, dict) or row.keys() - GRANT_OPTIONAL != GRANT_KEYS or
                ('server_namespace' in row and not names([row['server_namespace']])) or
                row['namespace'] not in namespaces or
                not all(names([row[k]]) for k in ('agent', 'server', 'backend')) or
                not text(row['subject']) or not names(row['tools'], TOOL)):
            raise InputError('Invalid grant row.')
        key = tuple(row[k] for k in ('namespace', 'agent', 'server'))
        if key in seen:
            raise InputError('Duplicate agent/server grant row.')
        seen.add(key)
    return data


@dataclass
class Resource:
    body: dict
    source: str
    ast: Mapping | None = None
    ordinal: int = 0

    @property
    def spec(self):
        return self.body.get('spec', {})

    @property
    def key(self):
        api, kind = self.body.get('apiVersion'), self.body.get('kind')
        name = at(self.body, 'metadata', 'name')
        namespace = at(self.body, 'metadata', 'namespace', default='')
        if not all(isinstance(x, str) for x in (api, kind, namespace, name)) or not kind or not name:
            raise InputError('Manifest lacks an API version, kind or resource identity.')
        group = api.rpartition('/')[0]
        if not api or kind.endswith('List') or ((group, kind) in RESOURCES and (group, kind) != NAMESPACE and not namespace):
            raise InputError('Expected individually named resources with explicit namespaces.')
        return group, kind, namespace, name

    @property
    def owner_generated(self):
        return any(at(ref, 'controller') is True for ref in at(self.body, 'metadata', 'ownerReferences', default=[]))

    @property
    def locator(self):
        # No raw file path, cluster identifier, resource name or object payload enters a report.
        digest = hashlib.sha256(json.dumps(self.key).encode()).hexdigest()[:16]
        return f'object-{digest}'


def index(resources):
    result = {}
    for resource in resources:
        key = resource.key
        if key in result:
            raise InputError('Duplicate resource identity.')
        if not isinstance(resource.spec, dict):
            raise InputError('Expected a mapping for resource spec.')
        result[key] = resource
    return result


def walk_error(error):
    raise error


def gitops(root, audit):
    if not root.is_dir() or root.is_symlink():
        raise InputError('GitOps directory is unavailable.')
    resources = []
    file_number = 0
    for folder, dirs, files in os.walk(root, onerror=walk_error):
        dirs[:] = sorted(d for d in dirs if d not in ('.git', '.worktrees'))
        if any((Path(folder) / d).is_symlink() for d in dirs):
            raise InputError('GitOps directory links are unsupported.')
        for filename in sorted(files):
            path = Path(folder) / filename
            if path.suffix not in ('.yaml', '.yml', '.json'):
                continue
            if path.is_symlink() or not path.is_file():
                raise InputError('Expected regular GitOps manifest files.')
            file_number += 1
            raw = path.read_text(encoding='utf-8-sig')
            lines = raw.splitlines()
            for line, content in enumerate(lines, 1):
                if any(hit.category == 'secret' for hit in check_bundle.scan_line(content)):
                    audit.add('SEC-001', 'gitops', 'Credential pattern in manifest text.',
                              location=f'file-{file_number}', line=line)
            if path.suffix == '.json':
                nodes = [(read_json(raw), None)]
            else:
                nodes = [(yaml_value(ast), ast) for ast in parse(raw)]
            for body, ast in nodes:
                if not isinstance(body, dict):
                    raise InputError('Expected a manifest mapping.')
                resource = Resource(body, 'gitops', ast, file_number)
                resources.append(resource)
                if has_literal_secret(body):
                    audit.add('SEC-001', resource, 'Literal credential in a manifest field.')
    if not resources:
        raise InputError('GitOps directory contains no resource manifests.')
    return index(resources)


def literal(value):
    return value is not None and not (isinstance(value, str) and check_bundle.is_placeholder(value))


def has_literal_secret(body):
    if body.get('apiVersion') == 'v1' and body.get('kind') == 'Secret':
        for key in ('data', 'stringData'):
            entries = body.get(key, {})
            if not isinstance(entries, dict) or any(literal(v) or v is None for v in entries.values()):
                return True
    if str(body.get('apiVersion', '')).startswith(AGW + '/') and body.get('kind') == 'AgentgatewayBackend':
        targets = at(body, 'spec', 'mcp', 'targets', default=[])
        if (literal(at(body, 'spec', 'policies', 'auth', 'key')) or
                any(literal(at(target, 'static', 'policies', 'auth', 'key')) for target in targets)):
            return True
    if str(body.get('apiVersion', '')).startswith(AGW + '/') and body.get('kind') == 'AgentgatewayPolicy':
        if literal(at(body, 'spec', 'backend', 'auth', 'key')):
            return True
        providers = at(body, 'spec', 'traffic', 'jwtAuthentication', 'providers', default=[])
        for provider in providers:
            inline = at(provider, 'jwks', 'inline')
            if isinstance(inline, str) and literal(inline):
                try:
                    keyset = read_json(inline)
                except (ValueError, InputError):
                    continue  # The JWT check reports unusable JWKS.
                if any(isinstance(key, dict) and {'d', 'p', 'q', 'dp', 'dq', 'qi', 'oth', 'k'} & key.keys()
                       for key in at(keyset, 'keys', default=[])):
                    return True
    return credential_field(body)


def credential_field(value):
    fields = {'authorization', 'proxyauthorization', 'xapikey', 'apikey', 'password',
              'passwd', 'clientsecret', 'accesstoken', 'refreshtoken', 'azureadtoken',
              'privatekey', 'bearertoken'}
    if isinstance(value, list):
        return any(credential_field(item) for item in value)
    if not isinstance(value, dict):
        return False
    for key, child in value.items():
        if re.sub(r'[-_]', '', key.lower()) in fields and not isinstance(child, (dict, list)) and literal(child):
            return True
        if credential_field(child):
            return True
    name = value.get('name')
    return (isinstance(name, str) and re.search(r'(?i)(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH)', name)
            and literal(value.get('value')))


def live_inventory(args):
    prefix = ['kubectl', '--kubeconfig', str(args.kubeconfig), '--context', args.test_context,
              '--request-timeout=15s']

    def run(*command):
        try:
            result = subprocess.run([*prefix, *command], stdin=subprocess.DEVNULL,
                                    capture_output=True, check=True, timeout=25)
        except (OSError, subprocess.SubprocessError):
            raise InputError('TEST API request failed; check context, access and required APIs.') from None
        return result.stdout.decode('utf-8')

    available = set(run('api-resources', '--verbs=list', '-o', 'name').splitlines())
    resources = []
    for (group, kind), plural in RESOURCES.items():
        qualified = f'{plural}.{group}' if group else plural
        if qualified not in available and (group, kind) in OPTIONAL:
            continue
        if qualified not in available:
            raise InputError('Required TEST resource API is absent.')
        scope = [] if (group, kind) == NAMESPACE else ['--all-namespaces']
        payload = read_json(run('get', qualified, *scope, '-o', 'json'))
        if not isinstance(payload, dict) or not isinstance(payload.get('items'), list):
            raise InputError('Expected a complete kubectl List response.')
        if at(payload, 'metadata', 'continue') or not str(payload.get('kind', '')).endswith('List'):
            raise InputError('Incomplete or invalid kubectl List response.')
        for body in payload['items']:
            if not isinstance(body, dict):
                raise InputError('Malformed kubectl resource.')
            resource = Resource(body, 'live')
            if resource.key[:2] != (group, kind):
                raise InputError('Unexpected resource type in kubectl List.')
            resources.append(resource)
    return index(resources)


class Audit:
    def __init__(self, config):
        self.config = config
        self.findings = []
        self.namespaces = set(config['namespaces'])
        self.root = config['mesh_root']
        self.gateway = config['gateway']

    def add(self, rule, source, evidence, location=None, line=None):
        severity, fix = FIXES.get(rule, ('low', 'Review and align names and references with the approved naming convention.'))
        finding = {'rule_id': rule, 'source': source if isinstance(source, str) else source.source,
                   'severity': severity, 'status': 'work-unverified', 'evidence': evidence, 'fix': fix}
        if isinstance(source, Resource):
            finding['location'] = source.locator
            if source.ordinal:
                finding['file'] = f'file-{source.ordinal}'
            if source.ast is not None:
                finding['line'] = source.ast.line
        if location is not None:
            finding['location'] = location
        if line is not None:
            finding['line'] = line
        self.findings.append(finding)

    def in_scope(self, key, resource):
        group, kind, ns, name = key
        if ns in self.namespaces or (group, kind) == NAMESPACE and name in self.namespaces:
            return True
        if (group, kind) in (AUTH, PEER) and ns == self.root:
            return True
        if (group, kind) == ('networking.istio.io', 'VirtualService'):
            for protocol in ('http', 'tls', 'tcp'):
                for rule in resource.spec.get(protocol, []):
                    destinations = [at(entry, 'destination') for entry in rule.get('route', [])]
                    destinations += [rule.get('mirror')] + [entry.get('destination') for entry in rule.get('mirrors', [])]
                    for destination in destinations:
                        host = at(destination, 'host', default='')
                        parts = host.split('.')
                        if len(parts) > 2 and parts[2] == 'svc' and parts[1] in self.namespaces:
                            return True
        if (group, kind) in UNSUPPORTED_ROUTES | {ROUTE}:
            return any(at(ref, 'namespace', default=ns) in self.namespaces for ref in route_backends(resource))
        return (group, kind, ns, name) == (GATEWAY, 'Gateway', self.gateway['namespace'], self.gateway['name'])

    def inspect(self, source, docs):
        for key, resource in docs.items():
            if source == 'live' and (not self.in_scope(key, resource) or
                                     key[:2] in WORKLOADS | {POD} and resource.owner_generated):
                continue
            ast = resource.ast if resource.ast is not None else naming_node(resource.body)
            for finding in check_naming.check_document(ast, '', ()):
                self.add(finding.rule_id, resource, 'A resource name or reference differs from the convention.',
                         line=finding.line if resource.ast is not None else None)
        self.routes(source, docs)
        self.mesh(source, docs)
        if source == 'live':
            self.dataplane(source, docs)
        self.isolation(source, docs)
        self.grants(source, docs)

    def routes(self, source, docs):
        policies = select(docs, POLICY)
        gateway_key = (GATEWAY, 'Gateway', self.gateway['namespace'], self.gateway['name'])
        gateway = docs.get(gateway_key)
        if gateway is None or gateway.spec.get('gatewayClassName') != 'agentgateway':
            self.add('SEC-008', source, 'The approved agentgateway Gateway is absent or has a different class.')
        routes = [r for r in select(docs, ROUTE) if self.in_scope(r.key, r)]
        if not routes:
            self.add('SEC-008', source, 'No auditable agent HTTPRoute is declared.')
        route_audiences = {}
        for route in routes:
            ns = route.key[2]
            parents = route.spec.get('parentRefs', [])
            if not parents or not all(
                at(ref, 'group', default=GATEWAY) == GATEWAY and at(ref, 'kind', default='Gateway') == 'Gateway' and
                (at(ref, 'namespace', default=ns), at(ref, 'name')) == gateway_key[2:] for ref in parents
            ):
                self.add('SEC-009', route, 'A route has an absent or unapproved gateway parent.')
            refs = list(route_backends(route))
            if not refs or any(
                at(ref, 'group', default='') != '' or at(ref, 'kind', default='Service') != 'Service' or
                at(ref, 'namespace', default=ns) not in self.namespaces or
                (*SERVICE, at(ref, 'namespace', default=ns), at(ref, 'name')) not in docs for ref in refs
            ):
                self.add('SEC-009', route, 'Route backends are absent, unresolved or outside the supported Service boundary.')
            candidates = [p for p in policies if p.key[2] == ns and targets(p, route)]
            inherited = [p for p in policies if p.key[2] in (ns, gateway_key[2]) and 'traffic' in p.spec and
                         ('targetSelectors' in p.spec or gateway is not None and p.key[2] == gateway_key[2] and targets(p, gateway))]
            audiences = jwt_audiences(candidates[0]) if len(candidates) == 1 and whole_target(candidates[0], route) and not inherited else set()
            if not audiences:
                self.add('SEC-008', route, 'A unique whole-route JWT and subject policy could not be established.')
            for audience in audiences:
                route_audiences.setdefault(audience, []).append(route)
        for route in {r.key: r for used in route_audiences.values() if len(used) > 1 for r in used}.values():
            self.add('SEC-008', route, 'JWT audience is shared by multiple audited routes.')
        for key, resource in docs.items():
            if key[:2] in UNSUPPORTED_ROUTES and self.in_scope(key, resource):
                self.add('SEC-008', resource, 'A route uses an unsupported attachment or protocol.')
            if key[:2] == INGRESS and key[2] in self.namespaces:
                self.add('SEC-009', resource, 'An Ingress provides a potential alternate path.')

    def mesh(self, source, docs):
        peers = select(docs, PEER)
        baseline = [r for r in peers if r.key[2] == self.root and not r.spec.get('selector')]
        if len(baseline) != 1 or at(baseline[0].spec, 'mtls', 'mode') != 'STRICT':
            self.add('MSH-001', source, 'One mesh-root STRICT baseline could not be established.')
        for peer in peers:
            if peer.key[2] not in self.namespaces | {self.root}:
                continue
            ports = peer.spec.get('portLevelMtls', {})
            modes = [at(peer.spec, 'mtls', 'mode', default='UNSET')]
            modes.extend(at(entry, 'mode') for entry in ports.values())
            if any(mode not in ('STRICT', 'UNSET') for mode in modes):
                self.add('MSH-001', peer, 'A mesh, namespace, workload or port policy weakens STRICT mTLS.')

    def dataplane(self, source, docs):
        # Live mode only (MSH-011): a running pod in an audited namespace without a mesh data plane is not protected
        # by the STRICT and allow-nothing policies declared for it. scripts/replica/mesh-check.sh applies the same test.
        for pod in select(docs, POD):
            if pod.key[2] in self.namespaces and at(pod.body, 'status', 'phase', default='Pending') in ('Running', 'Pending') \
                    and not has_dataplane(pod.body):
                self.add('MSH-011', pod, 'A live pod in an audited namespace has no mesh data plane.')

    def isolation(self, source, docs):
        expected_peer = {
            'namespaceSelector': {'matchLabels': {'kubernetes.io/metadata.name': self.gateway['namespace']}},
            'podSelector': {'matchLabels': self.gateway['pod_labels']},
        }
        for ns in sorted(self.namespaces):
            policies = select(docs, NET, ns)
            ingress = [r for r in policies if 'Ingress' in r.spec.get('policyTypes', ['Ingress'])]
            if not any(p.spec.get('podSelector') == {} for p in ingress):
                self.add('SEC-009', source, 'An audited namespace lacks namespace-wide ingress isolation.')
            allowed = False
            for policy in ingress:
                for rule in policy.spec.get('ingress', []):
                    peers = rule.get('from', [])
                    if not peers or any(peer != expected_peer for peer in peers):
                        self.add('SEC-009', policy, 'An additive NetworkPolicy allows a source beyond the approved gateway pods.')
                    elif policy.spec.get('podSelector') == {}:
                        allowed = True
            if not allowed:
                self.add('SEC-009', source, 'An audited namespace lacks a namespace-wide gateway ingress allow.')
            auth = select(docs, AUTH, ns) + select(docs, AUTH, self.root)
            allow = [p for p in auth if p.spec.get('action', 'ALLOW') == 'ALLOW']
            approved = False
            for p in allow:
                rules = p.spec.get('rules', [])
                for rule in rules:
                    sources = rule.get('from', [])
                    if not sources or any(entry != {'source': {'principals': [self.gateway['principal']]}} for entry in sources):
                        self.add('SEC-009', p, 'An additive mesh ALLOW does not require the approved gateway identity.')
                    elif p.key[2] == ns and not (p.spec.get('selector') or p.spec.get('targetRefs') or p.spec.get('targetRef')):
                        approved = True
            if not approved:
                self.add('SEC-009', source, 'An audited namespace lacks a namespace-wide mesh ALLOW for the gateway.')
            for service in select(docs, SERVICE, ns):
                spec = service.spec
                if (spec.get('type', 'ClusterIP') != 'ClusterIP' or spec.get('externalIPs') or
                        not spec.get('selector') or any(p.get('nodePort') for p in spec.get('ports', []))):
                    self.add('SEC-009', service, 'A Service is externally exposed or lacks a pod selector.')
            for workload in docs.values():
                if workload.key[2] == ns and workload.key[:2] in WORKLOADS | {POD} and host_exposure(workload):
                    self.add('SEC-009', workload, 'A workload declares host network exposure.')

    def grants(self, source, docs):
        rows = self.config['grants']
        agents = [r for r in select(docs, AGENT) if r.key[2] in self.namespaces]
        known = {r.key[2:] for r in agents}
        if not agents:
            self.add('SEC-002', source, 'No supported Agent is present in the audited scope.')
        for row in rows:
            if (row['namespace'], row['agent']) not in known:
                self.add('SEC-002', source, 'A grant matrix row has no corresponding Agent.')
        for agent in agents:
            ns, name = agent.key[2:]
            desired = {(r['server'], tool) for r in rows if (r['namespace'], r['agent']) == (ns, name)
                       for tool in r['tools']}
            if agent_grants(agent, docs) != desired:
                self.add('SEC-002', agent, 'Declared MCP grants differ from the matrix or cannot be resolved.')
        backends = {}
        for row in rows:
            key = (*BACKEND, row['namespace'], row['backend'])
            backends.setdefault(key, set()).update((row['subject'], tool) for tool in row['tools'])
        policies = [p for p in select(docs, POLICY) if p.key[2] in self.namespaces and
                    at(p.spec, 'backend', 'mcp', 'authorization') is not None]
        for key, expected in backends.items():
            backend = docs.get(key)
            candidates = [p for p in policies if p.key[2] == key[2] and backend and targets(p, backend)]
            if (not backend or not at(backend.spec, 'mcp', 'targets') or len(candidates) != 1 or
                    at(backend.spec, 'policies', 'mcp', 'authorization') is not None or
                    backend_grants(candidates[0], backend) != expected):
                self.add('SEC-003', backend or source, 'A matrix backend lacks an unambiguous bounded subject and tool policy.')
        for backend in select(docs, BACKEND):
            if backend.key[2] in self.namespaces and 'mcp' in backend.spec and backend.key not in backends:
                self.add('SEC-003', backend, 'An MCP backend in the audited scope is absent from the grant matrix.')
        for policy in policies:
            refs = policy.spec.get('targetRefs', [])
            if not refs or any((*BACKEND, policy.key[2], at(ref, 'name')) not in backends or
                               at(ref, 'group') != AGW or at(ref, 'kind') != 'AgentgatewayBackend' for ref in refs):
                self.add('SEC-003', policy, 'An MCP authorization policy has targets outside the grant matrix.')

    def compare(self, git, live):
        managed = {}
        for docs in (git, live):
            for key, resource in docs.items():
                if (key[:2] in RESOURCES and self.in_scope(key, resource) and
                        (key in git or key[:2] not in WORKLOADS | {POD} or not resource.owner_generated)):
                    managed[key] = resource
        for key, resource in sorted(managed.items()):
            if key not in live:
                self.add('DRF-001', resource, 'A GitOps resource is missing from the TEST inventory.')
            elif key not in git:
                self.add('DRF-001', resource, 'An audited TEST resource has no GitOps declaration.')
            elif not same_declaration(git[key], live[key]):
                self.add('DRF-001', git[key], 'An audited declaration differs between GitOps and TEST.')


def select(docs, kind, namespace=None):
    return [r for key, r in docs.items() if key[:2] == kind and (namespace is None or key[2] == namespace)]


def host_exposure(resource):
    if resource.key[:2] == POD:
        spec = resource.spec
    elif resource.key[:2] == ('batch', 'CronJob'):
        spec = at(resource.spec, 'jobTemplate', 'spec', 'template', 'spec', default={})
    else:
        spec = at(resource.spec, 'template', 'spec', default={})
    return spec.get('hostNetwork') or any(
        port.get('hostPort')
        for field in ('containers', 'initContainers', 'ephemeralContainers')
        for container in spec.get(field, []) for port in container.get('ports', [])
    )


def route_backends(route):
    # RequestMirror can expose an agent even when the primary backend is unrelated.
    for rule in route.spec.get('rules', []):
        for ref in rule.get('backendRefs', []):
            yield ref
            for filter_ in at(ref, 'filters', default=[]):
                if at(filter_, 'type') == 'RequestMirror':
                    yield at(filter_, 'requestMirror', 'backendRef')
        for filter_ in rule.get('filters', []):
            if at(filter_, 'type') == 'RequestMirror':
                yield at(filter_, 'requestMirror', 'backendRef')


def targets(policy, resource):
    group, kind, _, name = resource.key
    return any(at(ref, 'group') == group and at(ref, 'kind') == kind and at(ref, 'name') == name
               for ref in policy.spec.get('targetRefs', []))


def whole_target(policy, resource):
    group, kind, _, name = resource.key
    return ('targetSelectors' not in policy.spec and
            policy.spec.get('targetRefs') == [{'group': group, 'kind': kind, 'name': name}])


def jwt_audiences(policy):
    jwt = at(policy.spec, 'traffic', 'jwtAuthentication')
    auth = at(policy.spec, 'traffic', 'authorization')
    expressions = at(auth, 'policy', 'matchExpressions', default=[])
    providers = at(jwt, 'providers', default=[])
    if (at(jwt, 'mode') != 'Strict' or at(auth, 'action') != 'Allow' or not isinstance(expressions, list) or
            not expressions or not all(isinstance(x, str) and SUBJECT.fullmatch(x) for x in expressions) or
            not isinstance(providers, list) or not providers):
        return set()
    audiences = set()
    for p in providers:
        values = at(p, 'audiences', default=[])
        if (not text(at(p, 'issuer')) or not valid_jwks(at(p, 'jwks')) or
                not isinstance(values, list) or not values or not all(map(text, values))):
            return set()
        audiences.update(values)
    return audiences


def valid_jwks(jwks):
    if not isinstance(jwks, dict):
        return False
    if set(jwks) == {'remote'}:
        remote = jwks['remote']
        url = at(remote, 'url')
        ref = at(remote, 'backendRef')
        if ref is None:
            return text(url) and at(remote, 'jwksPath') is None
        return url is None and text(at(ref, 'name')) and text(at(remote, 'jwksPath'))
    if set(jwks) != {'inline'} or not isinstance(jwks['inline'], str):
        return False
    if check_naming.PLACEHOLDER.fullmatch(jwks['inline']):
        return True
    try:
        keys = at(read_json(jwks['inline']), 'keys')
    except (InputError, ValueError):
        return False
    return isinstance(keys, list) and bool(keys) and all(text(at(key, 'kty')) for key in keys)


def agent_grants(agent, docs):
    if agent.body['apiVersion'] != KAGENT + '/v1alpha3':
        return None
    ns = agent.key[2]
    template = agent.spec.get('template', {})
    if set(template) == {'ref'} and at(template, 'ref', 'namespace', default=ns) == ns:
        return referenced_grants(docs, ns, at(template, 'ref', 'name'), frozenset())
    if set(template) == {'inline'} and isinstance(template['inline'], dict):
        return template_grants(template['inline'], docs, ns, frozenset())
    return None


def referenced_grants(docs, namespace, name, ancestors):
    target = docs.get((*TEMPLATE, namespace, name))
    if not target or name in ancestors or target.body['apiVersion'] != KAGENT + '/v1alpha3':
        return None
    return template_grants(target.spec, docs, namespace, ancestors | {name})


def template_grants(spec, docs, ns, ancestors):
    actual = set()
    for entry in spec.get('tools', []):
        if isinstance(entry, dict) and set(entry) == {'subAgent'}:
            nested = referenced_grants(docs, ns, at(entry, 'subAgent', 'templateRef', 'name'), ancestors)
            if nested is None:
                return None
            actual.update(nested)
            continue
        if not isinstance(entry, dict) or set(entry) != {'mcp'}:
            return None
        mcp = entry['mcp']
        ref = at(mcp, 'server')
        server = at(ref, 'name')
        tools = at(mcp, 'tools')
        if (not names([server]) or at(ref, 'kind', default='RemoteMCPServer') != 'RemoteMCPServer' or
                at(ref, 'namespace', default=ns) != ns or at(ref, 'apiGroup') is not None or
                (*REMOTE, ns, server) not in docs or
                not names(tools, TOOL)):
            return None
        actual.update((server, tool) for tool in tools)
    return actual


def backend_grants(policy, backend):
    auth = at(policy.spec, 'backend', 'mcp', 'authorization')
    expressions = at(auth, 'policy', 'matchExpressions', default=[])
    if not whole_target(policy, backend) or at(auth, 'action') != 'Allow' or not isinstance(expressions, list) or not expressions:
        return None
    actual = set()
    for expr in expressions:
        match = TOOL_RULE.fullmatch(expr) if isinstance(expr, str) else None
        if not match:
            return None
        subject, single, group = match.groups()
        try:
            tools = [json.loads(single)] if single else json.loads(group)
        except ValueError:
            return None
        if not names(tools, TOOL):
            return None
        actual.update((json.loads(subject), name) for name in tools)
    return actual


def has_dataplane(pod):
    """An istio-proxy sidecar (container or native sidecar), ambient redirection, or agentgateway's Istio integration."""
    spec = pod.get('spec', {}) if isinstance(pod.get('spec'), dict) else {}
    containers = [c for key in ('containers', 'initContainers') for c in spec.get(key) or [] if isinstance(c, dict)]
    if any(c.get('name') == 'istio-proxy' for c in containers):
        return True
    if at(pod, 'metadata', 'annotations', 'ambient.istio.io/redirection') == 'enabled':
        return True
    return any(isinstance(env, dict) and env.get('name') == 'CA_ADDRESS' and
               re.fullmatch(r'https://istiod[-.a-z0-9]*:15012', str(env.get('value', '')))
               for c in spec.get('containers') or [] if isinstance(c, dict) for env in c.get('env') or [])


def same_declaration(git, live):
    labels = at(live.body, 'metadata', 'labels', default={})
    return (comparable(git) == comparable(live) and
            all(labels.get(k) == v for k, v in at(git.body, 'metadata', 'labels', default={}).items()))


def comparable(resource):
    spec = resource.spec.copy()
    if resource.key[:2] == ROUTE:
        spec['parentRefs'] = [{'group': GATEWAY, 'kind': 'Gateway', **ref} for ref in spec.get('parentRefs', [])]
        spec['rules'] = [
            {'matches': [{'path': {'type': 'PathPrefix', 'value': '/'}}], **rule,
             'backendRefs': [{'group': '', 'kind': 'Service', 'weight': 1, **ref} for ref in rule.get('backendRefs', [])]}
            for rule in spec.get('rules', [])
        ]
    if resource.key[:2] == NET:
        spec.setdefault('policyTypes', ['Ingress', 'Egress'] if spec.get('egress') else ['Ingress'])
        spec['policyTypes'] = sorted(spec['policyTypes'])
    if resource.key[:2] == AUTH:
        spec.setdefault('action', 'ALLOW')
    if resource.key[:2] == NAMESPACE:
        return {field: spec[field] for field in spec if field != 'finalizers'}
    if resource.key[:2] == SERVICE:
        # Allocation and defaulting fields are distinct from the Service exposure intent.
        fields = ('selector', 'externalIPs', 'externalName')
        return {**{field: spec.get(field) for field in fields}, 'type': spec.get('type', 'ClusterIP'),
                'ports': sorted((p.get('port'), p.get('protocol', 'TCP'), str(p.get('targetPort', p.get('port'))),
                                 p.get('nodePort', 0), p.get('name', '')) for p in spec.get('ports', []))}
    return spec


def report(out, mode, findings, error):
    findings.sort(key=lambda f: (f['severity'] != 'high', f['rule_id'], f['source'],
                                 f.get('location', ''), f.get('line', 0), f['evidence']))
    result = 'incomplete' if error else 'gaps' if findings else 'aligned'
    report_data = {'schema': 'drift/v1', 'mode': mode, 'result': result, 'error': error,
                   'limits': LIMITS + (['TEST API comparison was not requested.'] if mode == 'offline' else []),
                   'findings': findings}
    out.mkdir(parents=True, exist_ok=True)
    if any((out / name).exists() or (out / name).is_symlink() for name in ('drift.json', 'drift.md')):
        raise FileExistsError('output files must be fresh')
    md = ['# Alignment report', '', f'Mode **{mode}**. Result **{result}**.', '']
    if error:
        md.extend([error, ''])
    md.extend(f'- {limit}' for limit in report_data['limits'])
    for f in findings:
        place = ' '.join(str(f[k]) for k in ('source', 'file', 'location', 'line') if k in f)
        md.extend(['', f"## {f['rule_id']} · {f['severity']} · {f['status']}", '',
                   f"{place}. {f['evidence']} {f['fix']}"])
    for name, content in {'drift.json': json.dumps(report_data, indent=2) + '\n',
                          'drift.md': '\n'.join(md) + '\n'}.items():
        with (out / name).open('x', encoding='utf-8') as handle:
            handle.write(content)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('gitops', type=Path)
    parser.add_argument('--matrix', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--live-test', action='store_true', help='Collect read-only TEST API declarations (cluster-untested).')
    parser.add_argument('--kubeconfig', type=Path)
    parser.add_argument('--test-context')
    args = parser.parse_args(argv)
    if args.live_test:
        if not args.kubeconfig or not args.kubeconfig.is_file() or not args.test_context:
            parser.error('Live TEST mode requires an explicit TEST-only kubeconfig and context.')
    elif args.kubeconfig or args.test_context:
        parser.error('Kubeconfig and context require --live-test.')
    error, findings = None, []
    mode = 'live-test' if args.live_test else 'offline'
    try:
        audit = Audit(matrix(args.matrix))
        findings = audit.findings
        desired = gitops(args.gitops, audit)
        audit.inspect('gitops', desired)
        if args.live_test:
            observed = live_inventory(args)
            audit.inspect('live', observed)
            audit.compare(desired, observed)
    except InputError as exc:
        error = str(exc)
    except YamlError as exc:
        error = f'Unsupported YAML at line {exc.line}.'
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        error = 'Unreadable or malformed audit input.'
    try:
        if args.out.resolve().is_relative_to(args.gitops.resolve()):
            raise OSError('output must be outside GitOps')
        report(args.out, mode, findings, error)
    except OSError:
        print('drift: could not write fresh report files', file=sys.stderr)
        return 2
    return 2 if error else 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main())
