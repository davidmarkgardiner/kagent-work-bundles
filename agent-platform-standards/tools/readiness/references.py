"""Fail-closed offline checks for the two bundled readiness reference sets.

This is a narrow static check, not an admission or runtime policy evaluator.
"""
import json
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_schema
from naming_yaml import Mapping, Sequence
from compare import compare, inventory, node, value

IDS = {f'{name}-{i:03}' for name, end in [('NAM', 11), ('PUB', 1), ('SEC', 11),
       ('MSH', 8), ('ENC', 9), ('MAN', 3)] for i in range(1, end + 1)}
STATES = {'applicable', 'equivalent', 'not applicable', 'manual/conditional'}
APPLICABLE = {'ENC-008', 'ENC-009', 'MAN-002', 'MSH-001', 'MSH-002', 'MSH-003', 'MSH-004', 'MSH-005', 'MSH-007', 'NAM-001', 'NAM-002', 'NAM-003', 'NAM-005', 'NAM-006', 'NAM-007', 'NAM-008', 'NAM-009', 'NAM-010', 'NAM-011', 'PUB-001', 'SEC-001', 'SEC-002', 'SEC-005', 'SEC-006', 'SEC-008', 'SEC-010'}


def items(obj):
    return obj.items if isinstance(obj, Sequence) else []


def check(root):
    root = Path(root)
    findings = []
    def fail(path, line, reason):
        findings.append((path, line or 1, reason))
    try:
        legacy = json.loads((root / 'schemas/kagent-v0.9.0-projection.json').read_text())['schemas']
        if set(legacy) != {'Agent', 'ModelConfig', 'RemoteMCPServer'}:
            raise ValueError
    except (OSError, ValueError, TypeError, KeyError):
        legacy = {}
        fail('schemas/kagent-v0.9.0-projection.json', 1, 'MAN-001: missing or malformed legacy projection')
    for version in ('0.9', '1.0'):
        profile = f'profiles/kagent-{version}'
        template = f'templates/secure-{version}'
        try:
            data = json.loads((root / profile / 'coverage.json').read_text())
            rows = data['rules']
            if data['profile'] != f'kagent-{version}' or len(rows) != len(IDS) or {r['rule'] for r in rows} != IDS:
                raise ValueError
            rule_files = {'NAM': 'naming/CONVENTION.md', 'SEC': 'rules/security.md', 'MSH': 'rules/istio.md', 'ENC': 'rules/encryption.md', 'MAN': 'rules/manifests.md'}
            for row in rows:
                if version == '0.9' and row['rule'] in ('SEC-002', 'SEC-005', 'SEC-007', 'MAN-001', 'MAN-003'):
                    source = {'SEC-002':'go/api/v1alpha2/agent_types.go', 'SEC-005':'go/api/v1alpha2/modelconfig_types.go', 'SEC-007':'go/core/internal/controller/translator/agent/deployments.go', 'MAN-001':'helm/kagent-crds/templates/kagent.dev_agents.yaml', 'MAN-003':'helm/kagent-crds/templates/kagent.dev_agents.yaml'}[row['rule']]
                    valid_source = row['source'] == 'https://github.com/kagent-dev/kagent/blob/v0.9.0/' + source
                elif row['rule'] == 'PUB-001':
                    valid_source = row['source'] == 'https://github.com/agentsmd/agents.md/tree/d001185d792e'
                else:
                    rule_text = (root / rule_files[row['rule'][:3]]).read_text()
                    section = re.search(r'^## ' + re.escape(row['rule']) + r':[^\n]*\n(.*?)(?=^## |\Z)', rule_text, re.M | re.S)
                    valid_source = bool(section and row['source'] in section.group(1))
                expected = 'applicable' if row['rule'] in APPLICABLE else 'manual/conditional'
                if version == '0.9' and row['rule'] == 'SEC-004': expected = 'not applicable'
                if version == '0.9' and row['rule'] in ('SEC-007', 'MAN-001', 'MAN-003'): expected = 'equivalent'
                if (not valid_source or row['state'] != expected or row['state'] not in STATES or not row['rationale'].strip() or
                    not row['source'].startswith('https://') or not row['version'].strip() or
                    not re.fullmatch(r'\d{4}-\d{2}-\d{2}', row['checked']) or
                    'work-unverified' not in row['evidence'] or not row['specialist'].strip()):
                    raise ValueError
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            fail(profile + '/coverage.json', 1, 'profile: invalid coverage or citation')
        if not (root / profile / 'README.md').is_file() or not (root / template / 'README.md').is_file():
            fail(template, 1, 'profile: missing reference documentation')
        selection = compare(root / template)
        if selection['status'] != 'selected' or selection['profile'] != f'kagent-{version}':
            fail(template, 1, 'profile: release selection incomplete or conflicting')
        docs, error = inventory(root / template)
        if error or not docs:
            fail(template, 1, 'MAN-001: missing or malformed reference')
            continue
        indexed = {}
        for path, doc in docs:
            kind, api = value(doc, 'kind'), value(doc, 'apiVersion')
            if not kind or not api:
                fail(template + '/' + path, doc.line, 'MAN-001: missing kind or API'); continue
            indexed.setdefault(kind, []).append((path, doc))
            if version == '1.0' and (api.startswith('api.kagent.dev/') or api.startswith('ate.dev/')):
                for finding in check_schema.check_document(doc, template + '/' + path, []):
                    fail(finding.path, finding.line, finding.message)
            if api.startswith('kagent.dev/'):
                if version != '0.9' or api != 'kagent.dev/v1alpha2' or kind not in legacy:
                    fail(template + '/' + path, doc.line, 'MAN-001: unsupported legacy resource'); continue
                spec = node(doc, 'spec')
                if spec is None:
                    fail(template + '/' + path, doc.line, 'MAN-001: missing spec'); continue
                def report(field, line, reason):
                    fail(template + '/' + path, line, 'MAN-001: invalid legacy structural field')
                check_schema.validate(spec, legacy[kind], (), report)
        def one(kind):
            records = indexed.get(kind, [])
            if len(records) != 1:
                fail(template, 1, f'MAN-003: expected one {kind}')
                return None
            return records[0][1]
        agent, model, server = one('Agent'), one('ModelConfig'), one('RemoteMCPServer')
        route, tls = one('HTTPRoute'), one('BackendTLSPolicy')
        policies = [d for _, d in indexed.get('AgentgatewayPolicy', []) if node(d, 'spec', 'traffic')]
        policy = policies[0] if len(policies) == 1 else None
        if not policy:
            fail(template, 1, 'SEC-008: expected one route authentication policy')
        namespace = one('Namespace')
        if not all((agent, model, server, route, policy, tls, namespace)):
            continue
        if value(namespace, 'metadata', 'labels', 'pod-security.kubernetes.io/enforce') != 'restricted':
            fail(template, namespace.line, 'SEC-010: restricted admission missing')
        if version == '0.9':
            block = node(agent, 'spec', 'declarative')
            names = [value(x, 'mcpServer', 'name') for x in items(node(block, 'tools'))]
            toolsets = [items(node(x, 'mcpServer', 'toolNames')) for x in items(node(block, 'tools'))]
            if value(block, 'modelConfig') != value(model, 'metadata', 'name') or names != [value(server, 'metadata', 'name')]:
                fail(template, agent.line, 'MAN-003: dangling legacy binding')
            if not toolsets or any(not t or any(not value(x) or value(x) == '*' for x in t) for t in toolsets):
                fail(template, agent.line, 'SEC-002: tool grant missing')
            sa = one('ServiceAccount')
            if not sa or value(block, 'deployment', 'serviceAccountName') != value(sa, 'metadata', 'name') or value(sa, 'automountServiceAccountToken') != 'false':
                fail(template, agent.line, 'SEC-007: workload identity missing')
            if value(block, 'deployment', 'securityContext', 'allowPrivilegeEscalation') != 'false' or value(block, 'deployment', 'podSecurityContext', 'runAsNonRoot') != 'true':
                fail(template, agent.line, 'SEC-010: security context missing')
            if not value(model, 'spec', 'apiKeySecret') or not value(model, 'spec', 'apiKeySecretKey'):
                fail(template, model.line, 'SEC-005: scoped credential reference missing')
        else:
            harness = one('Harness'); pool = one('WorkerPool')
            if not harness or not pool or value(agent, 'spec', 'harnessRef', 'name') != value(harness, 'metadata', 'name') or value(harness, 'spec', 'substrate', 'workerPoolRef', 'name') != value(pool, 'metadata', 'name'):
                fail(template, agent.line, 'MAN-003: dangling harness binding')
            if value(agent, 'spec', 'template', 'inline', 'modelConfig', 'name') != value(model, 'metadata', 'name'):
                fail(template, agent.line, 'MAN-003: dangling model binding')
            grants = items(node(agent, 'spec', 'template', 'inline', 'tools'))
            if not grants or any(value(x, 'mcp', 'server', 'name') != value(server, 'metadata', 'name') or not items(node(x, 'mcp', 'tools')) for x in grants):
                fail(template, agent.line, 'MAN-003: dangling tool binding')
            if not node(model, 'spec', 'actorJwt') or not node(server, 'spec', 'actorJwt'):
                fail(template, agent.line, 'SEC-004: actor credential boundary missing')
        targets = items(node(policy, 'spec', 'targetRefs'))
        if not any(value(t, 'group') == 'gateway.networking.k8s.io' and value(t, 'kind') == 'HTTPRoute' and value(t, 'name') == value(route, 'metadata', 'name') for t in targets):
            fail(template, policy.line, 'SEC-008: JWT policy targets wrong route')
        jwt = node(policy, 'spec', 'traffic', 'jwtAuthentication')
        providers = items(node(jwt, 'providers'))
        if value(jwt, 'mode') != 'Strict' or not providers or any(not value(p, 'issuer') or not items(node(p, 'audiences')) or not value(p, 'jwks', 'remote', 'url') for p in providers):
            fail(template, policy.line, 'SEC-008: JWT validation missing')
        tool_policies = [d for _, d in indexed.get('AgentgatewayPolicy', []) if node(d, 'spec', 'backend', 'mcp', 'authorization')]
        if len(tool_policies) != 1:
            fail(template, 1, 'SEC-003: gateway tool authorization missing')
        else:
            tool_policy = tool_policies[0]
            targets = items(node(tool_policy, 'spec', 'targetRefs'))
            tool_auth = node(tool_policy, 'spec', 'backend', 'mcp', 'authorization')
            expr = [value(x) for x in items(node(tool_auth, 'policy', 'matchExpressions'))]
            expected_expr = ('jwt.sub == "<AGENT_SUBJECT>" && mcp.tool.name == "read_ticket"' if version == '0.9' else 'jwt.sub == "<AGENT_SUBJECT>" && mcp.tool.name in ["get_ticket", "add_ticket_note"]')
            if value(tool_auth, 'action') != 'Allow' or expr != [expected_expr] or not any(value(t, 'group') == 'agentgateway.dev' and value(t, 'kind') == 'AgentgatewayBackend' and value(t, 'name') for t in targets):
                fail(template, tool_policy.line, 'SEC-003: gateway tool authorization invalid')
        auth = node(policy, 'spec', 'traffic', 'authorization')
        expressions = items(node(auth, 'policy', 'matchExpressions'))
        if value(auth, 'action') != 'Allow' or not expressions or any(not re.fullmatch(r'jwt\.sub == "<CALLER_SUBJECT>"', value(x) or '') for x in expressions):
            fail(template, policy.line, 'SEC-008: subject authorization missing')
        if not value(tls, 'spec', 'validation', 'hostname') or not items(node(tls, 'spec', 'validation', 'caCertificateRefs')):
            fail(template, tls.line, 'ENC-009: backend TLS validation missing')
    return findings
