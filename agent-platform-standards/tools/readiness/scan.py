#!/usr/bin/env python3
"""Compare bounded local declarations with versioned static references.

No result from this tool attests to effective or observed runtime behavior.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_bundle
import check_naming
from naming_yaml import Mapping, Scalar, Sequence
from compare import compare, inventory, node, value
from close_actions import SCAFFOLDS

ROOT = Path(__file__).resolve().parents[2]


def items(item):
    return item.items if isinstance(item, Sequence) else []


def path_label(path, terms):
    # Only ordinary relative file labels may be displayed; other labels get a stable digest.
    if (not re.fullmatch(r'[A-Za-z0-9_./-]{1,256}', path) or '..' in path.split('/') or
            list(check_bundle.scan_line(path)) or check_bundle.denylist_terms_in(path, terms) or
            re.search(r'(?i)(secret|password|token|credential|private|key)', path)):
        return 'redacted-' + hashlib.sha256(path.encode()).hexdigest()[:16] + '.yaml'
    return path


def ns(doc):
    return value(doc, 'metadata', 'namespace') or 'default'


def scalars(item):
    if isinstance(item, Scalar):
        yield item.text
    elif isinstance(item, Sequence):
        for x in item.items:
            yield from scalars(x)
    elif isinstance(item, Mapping):
        for _, x in item.entries.values():
            yield from scalars(x)


def bounded(item):
    return bool(items(item)) and all(isinstance(x, Scalar) and x.text and '*' not in x.text for x in items(item))


def target(policy, kind, name, group):
    return any(value(t, 'kind') == kind and value(t, 'name') == name and value(t, 'group') == group
               for t in items(node(policy, 'spec', 'targetRefs')))


def backend_tls_status(route, policies):
    """Return definite gap and uncertainty for declared same-namespace Service refs."""
    uncertain = False
    gap = False
    rules = node(route, 'spec', 'rules')
    if not isinstance(rules, Sequence) or not rules.items:
        return False, True
    for rule in rules.items:
        refs = node(rule, 'backendRefs')
        if not isinstance(refs, Sequence) or not refs.items:
            uncertain = True
            continue
        for ref in refs.items:
            name = value(ref, 'name')
            # Defaults apply only to omitted fields, not malformed fields.
            def field(obj, key, default):
                return default if node(obj, key) is None else value(obj, key)
            if (not isinstance(ref, Mapping) or not name or
                    field(ref, 'group', '') != '' or field(ref, 'kind', 'Service') != 'Service' or
                    field(ref, 'namespace', ns(route)) != ns(route)):
                uncertain = True
                continue
            covered = False
            ambiguous = False
            for _, policy in policies:
                api = value(policy, 'apiVersion') or ''
                if not api.startswith('gateway.networking.k8s.io/'):
                    continue
                targets = node(policy, 'spec', 'targetRefs')
                if not isinstance(targets, Sequence):
                    uncertain = True
                    continue
                for target_ref in targets.items:
                    if value(target_ref, 'name') != name:
                        continue
                    if (value(target_ref, 'kind') != 'Service' or value(target_ref, 'group') != '' or
                            node(target_ref, 'sectionName') is not None):
                        ambiguous = True
                        continue
                    if (value(policy, 'spec', 'validation', 'hostname') and
                            items(node(policy, 'spec', 'validation', 'caCertificateRefs'))):
                        covered = True
            if not covered:
                if ambiguous:
                    uncertain = True
                else:
                    gap = True
    return gap, uncertain


def selector_status(selector, labels):
    if selector is None:
        return 'match'
    if not isinstance(selector, Mapping) or any(k != 'matchLabels' for k in selector.entries):
        return 'unknown'
    match = node(selector, 'matchLabels')
    if match is None:
        return 'match'
    if not isinstance(match, Mapping):
        return 'unknown'
    for k, (_, v) in match.entries.items():
        if not isinstance(v, Scalar):
            return 'unknown'
        if labels.get(k) != v.text:
            # Agent metadata is not a reliable inventory of generated pod labels.
            return 'unknown'
    return 'match'


def scan(target_dir, terms, *, close_gaps=False):
    records = []
    skipped = []
    inv = inventory(target_dir, records, skipped)
    selected = compare(target_dir, inv)
    docs = inv[0]
    findings = []
    unknown = set()
    if skipped:
        unknown.add('Some non-YAML files were not scanned for public-safety patterns.')

    def add(rule, path, line, severity, evidence, fix, classification, code):
        findings.append({'rule_id': rule, 'file': path_label(path, terms), 'line': line or 1,
                         'severity': severity, 'evidence': evidence, 'fix': fix,
                         'classification': classification, '_code': code})

    for path, text in records:
        lines = text.splitlines()
        for line, raw in enumerate(lines, 1):
            hits = list(check_bundle.scan_line(raw))
            if any(h.category == 'secret' for h in hits):
                add('SEC-001', path, line, 'high', 'A literal credential pattern is present.',
                    'Ask an owner to remove and rotate sensitive material.', 'needs-a-human', 'literal-credential')
            if hits or check_bundle.denylist_terms_in(raw, terms):
                add('PUB-001', path, line, 'high', 'Public-safety pattern detected.',
                    'Ask an owner to remove sensitive material.', 'needs-a-human', 'public-pattern')
        if path.lower().endswith(('.yaml', '.yml')):
            for line in check_bundle.secret_manifests(type('Record', (), {'path': path, 'lines': lines})()):
                add('SEC-001', path, line, 'high', 'Literal Secret data is declared.',
                    'Ask an owner to replace and rotate sensitive material.', 'needs-a-human', 'secret-data')
    if selected['status'] == 'selected':
        # Reuse the naming check's structural selection and predicates, never its formatted text.
        # Legacy names receive generic metadata checks; profile-specific naming is manual where unsupported.
        for path, doc in docs:
            if value(doc, 'apiVersion') == 'kagent.dev/v1alpha2':
                name = node(doc, 'metadata', 'name')
                if isinstance(name, Scalar) and name.text and not name.text.startswith('<'):
                    if not check_naming.syntax_ok(name.text):
                        add('NAM-001', path, name.line, 'low', 'A declared name does not match the approved naming convention.', 'Review the approved naming convention with the owner.', 'breaking', 'legacy-syntax')
                    if not check_naming.has_prefix(name.text):
                        add('NAM-010', path, name.line, 'low', 'A declared name does not match the approved naming convention.', 'Review the approved naming convention with the owner.', 'breaking', 'legacy-prefix')
                    if value(doc, 'kind') == 'Agent' and not name.text.endswith('-agent'):
                        add('NAM-003', path, name.line, 'low', 'A declared name does not match the approved naming convention.', 'Review the approved naming convention with the owner.', 'breaking', 'legacy-agent')
                    if value(doc, 'kind') == 'RemoteMCPServer' and not name.text.endswith('-mcp'):
                        add('NAM-005', path, name.line, 'low', 'A declared name does not match the approved naming convention.', 'Review the approved naming convention with the owner.', 'breaking', 'legacy-server')
            for f in check_naming.check_document(doc, path, terms):
                add(f.rule_id, path, f.line, 'low', 'A declared name does not match the approved naming convention.',
                    'Review the approved naming convention with the owner.', 'breaking', f.rule_id)

        by_ns = {}
        for path, doc in docs:
            by_ns.setdefault(ns(doc), []).append((path, doc))
        agents = [(p, d) for p, d in docs if value(d, 'kind') == 'Agent' and value(d, 'apiVersion') in ('kagent.dev/v1alpha2', 'api.kagent.dev/v1alpha3')]
        checked_tls_routes = set()
        for path, agent in agents:
            namespace = ns(agent)
            related = by_ns.get(namespace, [])
            def of(kind):
                return [(p, d) for p, d in related if value(d, 'kind') == kind]
            def fail(rule, ev, fix, severity='medium', classification='breaking', code=None, anchor=None):
                add(rule, path, anchor or agent.line, severity, ev, fix, classification, code or rule)
            modern = selected['profile'] == 'kagent-1.0'
            grants = items(node(agent, 'spec', 'template', 'inline', 'tools') if modern else node(agent, 'spec', 'declarative', 'tools'))
            if not grants or any(not bounded(node(g, 'mcp', 'tools') if modern else node(g, 'mcpServer', 'toolNames')) for g in grants):
                fail('SEC-002', 'A named tool grant is missing or unbounded.', 'Declare only the required named tools.', 'high')
            servers = of('RemoteMCPServer')
            for grant in grants:
                name = value(grant, 'mcp', 'server', 'name') if modern else value(grant, 'mcpServer', 'name')
                ref_ns = value(grant, 'mcp', 'server', 'namespace') if modern else value(grant, 'mcpServer', 'namespace')
                if not name or (ref_ns and ref_ns != namespace) or not any(value(d, 'metadata', 'name') == name for _, d in servers):
                    fail('SEC-002', 'A tool server reference is unresolved.', 'Bind a same-namespace named tool server.', code='tool-ref')
            ns_docs = [d for _, d in docs if value(d, 'kind') == 'Namespace' and value(d, 'metadata', 'name') == namespace]
            if not any(value(d, 'metadata', 'labels', 'pod-security.kubernetes.io/enforce') == 'restricted' for d in ns_docs):
                fail('SEC-010', 'Restricted namespace admission is not declared.', 'Declare the Restricted namespace label.')
            labels = {}
            lab = node(agent, 'metadata', 'labels')
            if isinstance(lab, Mapping):
                labels = {k: v.text for k, (_, v) in lab.entries.items() if isinstance(v, Scalar)}
            peers = of('PeerAuthentication')
            strict = False
            for pp, peer in peers:
                match = selector_status(node(peer, 'spec', 'selector'), labels)
                if match == 'unknown': unknown.add('PeerAuthentication selector requires manual evaluation.')
                elif match == 'match':
                    mode = value(peer, 'spec', 'mtls', 'mode')
                    port_modes = node(peer, 'spec', 'portLevelMtls')
                    port_bad = False
                    if port_modes is not None:
                        if not isinstance(port_modes, Mapping):
                            unknown.add('Port-level mTLS policy requires manual evaluation.')
                        else:
                            for _, entry in port_modes.entries.values():
                                port_mode = value(entry, 'mode')
                                if port_mode in ('PERMISSIVE', 'DISABLE'):
                                    port_bad = True
                                elif port_mode != 'STRICT':
                                    unknown.add('Port-level mTLS inheritance requires manual evaluation.')
                    if port_bad or mode in ('PERMISSIVE', 'DISABLE'):
                        add('MSH-001', pp, peer.line, 'high', 'Matching mTLS policy may weaken strict transport.', 'Review the workload and port policy.', 'breaking', 'mtls-override')
                        add('ENC-008', pp, peer.line, 'high', 'A matching workload or port policy weakens encrypted transport intent.', 'Review the workload and port transport policy.', 'breaking', 'mtls-override')
                    elif mode not in ('STRICT', None, 'UNSET'):
                        unknown.add('mTLS policy mode requires manual evaluation.')
                    if mode == 'STRICT': strict = True
            if not strict:
                fail('MSH-001', 'Strict mTLS intent is not established for this workload.', 'Declare scoped strict mTLS intent.')
                fail('ENC-008', 'In-cluster encrypted transport intent is not established.', 'Declare scoped transport protection.')
            auths = of('AuthorizationPolicy')
            allow = False
            deny_baseline = False
            for pp, policy in auths:
                spec = node(policy, 'spec')
                if not isinstance(spec, Mapping) or any(k not in ('selector', 'action', 'rules') for k in spec.entries):
                    unknown.add('AuthorizationPolicy target references or unsupported fields require manual evaluation.')
                    continue
                match = selector_status(node(policy, 'spec', 'selector'), labels)
                if match == 'unknown': unknown.add('AuthorizationPolicy selector requires manual evaluation.'); continue
                if match != 'match': continue
                action = value(policy, 'spec', 'action') or 'ALLOW'
                rules = node(policy, 'spec', 'rules')
                if action != 'ALLOW':
                    unknown.add('Non-ALLOW authorization policy requires manual evaluation.'); continue
                if rules is None:
                    if node(policy, 'spec', 'selector') is None:
                        deny_baseline = True
                    continue
                if not isinstance(rules, Sequence):
                    unknown.add('Authorization policy rule shape requires manual evaluation.'); continue
                for rule in rules.items:
                    sources = items(node(rule, 'from'))
                    if not sources or any(not bounded(node(s, 'source', 'principals')) for s in sources):
                        add('MSH-003', pp, policy.line, 'high', 'A matching allow rule lacks bounded principals.', 'Scope matching authorization to identities.', 'breaking', 'broad-auth')
                    else:
                        allow = True
                    if node(rule, 'when') is not None or node(rule, 'to') is not None:
                        unknown.add('Additional authorization conditions require manual evaluation.')
            if not allow: fail('MSH-003', 'Identity-bound authorization is not established.', 'Declare an identity-scoped allow rule.')
            if not deny_baseline: fail('MSH-002', 'A default-deny authorization baseline is not established.', 'Declare scoped default-deny authorization.')
            networks = of('NetworkPolicy')
            deny = False
            for _, policy in networks:
                types = set(scalars(node(policy, 'spec', 'policyTypes')))
                selector = node(policy, 'spec', 'podSelector')
                if isinstance(selector, Mapping) and not selector.entries and {'Ingress', 'Egress'} <= types and node(policy, 'spec', 'ingress') is None and node(policy, 'spec', 'egress') is None:
                    deny = True
            if not deny: fail('SEC-006', 'A default-deny ingress and egress baseline is not established.', 'Declare scoped ingress and egress policy.')
            for pp, policy in networks:
                match = selector_status(node(policy, 'spec', 'podSelector'), labels)
                if match == 'unknown': unknown.add('NetworkPolicy selector requires manual evaluation.'); continue
                if match != 'match': continue
                for direction, field in [('ingress', 'from'), ('egress', 'to')]:
                    entries = node(policy, 'spec', direction)
                    if entries is None: continue
                    if not isinstance(entries, Sequence): unknown.add('NetworkPolicy rule shape requires manual evaluation.'); continue
                    for entry in entries.items:
                        peers_ = items(node(entry, field))
                        if not peers_ or any(not isinstance(x, Mapping) or not x.entries or value(x, 'ipBlock', 'cidr') in ('0.0.0.0/0', '::/0') or any(isinstance(node(x, key), Mapping) and not node(x, key).entries for key in ('namespaceSelector', 'podSelector')) for x in peers_):
                            add('SEC-006', pp, policy.line, 'high', 'A matching network rule is broad or unbounded.', 'Restrict matching network peers.', 'breaking', 'broad-network-' + direction)
                        for peer in peers_:
                            if node(peer, 'ipBlock') is not None and value(peer, 'ipBlock', 'cidr') not in ('0.0.0.0/0', '::/0'):
                                unknown.add('NetworkPolicy IP range scope requires manual evaluation.')
                            for sel in ('namespaceSelector', 'podSelector'):
                                s = node(peer, sel)
                                if s is not None and selector_status(s, {}) == 'unknown': unknown.add('NetworkPolicy peer selector requires manual evaluation.')
            tools = [(p, d) for p, d in of('AgentgatewayPolicy') if node(d, 'spec', 'backend', 'mcp', 'authorization') is not None]
            if not any(value(d, 'spec', 'backend', 'mcp', 'authorization', 'action') == 'Allow' and
                       bool(items(node(d, 'spec', 'backend', 'mcp', 'authorization', 'policy', 'matchExpressions'))) and all(isinstance(x, Scalar) and re.fullmatch(r'jwt\.sub\s*==\s*"[^"*]+"\s*&&\s*mcp\.tool\.name\s*(?:==\s*"[^"*]+"|in\s*\[\s*"[^"*]+"(?:\s*,\s*"[^"*]+")*\s*\])', x.text) for x in items(node(d, 'spec', 'backend', 'mcp', 'authorization', 'policy', 'matchExpressions'))) and
                       any(value(t, 'group') == 'agentgateway.dev' and value(t, 'kind') == 'AgentgatewayBackend' and value(t, 'name') for t in items(node(d, 'spec', 'targetRefs'))) for _, d in tools):
                fail('SEC-003', 'Bounded gateway tool authorization is not established.', 'Declare scoped subject and tool authorization.', 'high')
            if len(tools) > 1:
                unknown.add('Multiple gateway tool policies require effective-policy review.')
            model_ref = value(agent, 'spec', 'template', 'inline', 'modelConfig', 'name') if modern else value(agent, 'spec', 'declarative', 'modelConfig')
            server_refs = {value(g, 'mcp', 'server', 'name') for g in grants}
            if modern:
                scoped = [(p, d) for p, d in of('ModelConfig') if value(d, 'metadata', 'name') == model_ref]
                scoped += [(p, d) for p, d in servers if value(d, 'metadata', 'name') in server_refs]
                for p, d in scoped:
                    if not bounded(node(d, 'spec', 'actorJwt', 'audiences')):
                        add('SEC-004', p, d.line, 'high', 'Actor credential boundary is missing or unbounded.', 'Configure scoped actor identity.', 'breaking', 'actor-jwt')
            if not model_ref or not any(value(d, 'metadata', 'name') == model_ref for _, d in of('ModelConfig')):
                fail('SEC-001', 'A model configuration reference is unresolved.', 'Resolve the same-namespace model reference.', code='model-ref')
            for p, model in of('ModelConfig'):
                if value(model, 'metadata', 'name') != model_ref:
                    continue
                if not modern and (not value(model, 'spec', 'apiKeySecret') or not value(model, 'spec', 'apiKeySecretKey')):
                    add('SEC-001', p, model.line, 'medium', 'A scoped credential reference is missing.', 'Reference an owner-managed credential.', 'breaking', 'credential-ref')
            for p, gateway in of('Gateway'):
                listeners = items(node(gateway, 'spec', 'listeners'))
                for listener in listeners:
                    protocol = value(listener, 'protocol')
                    if protocol == 'HTTP':
                        add('ENC-007', p, listener.line, 'medium', 'A Gateway listener declares HTTP transport.', 'Review caller-to-gateway transport intent.', 'breaking', 'gateway-http')
                    elif protocol not in ('HTTPS', 'TLS'):
                        unknown.add('Gateway listener transport requires manual evaluation.')
            for p, route in of('HTTPRoute'):
                route_name = value(route, 'metadata', 'name')
                candidates = [d for _, d in of('AgentgatewayPolicy') if target(d, 'HTTPRoute', route_name, 'gateway.networking.k8s.io')]
                valid = False
                if len(candidates) > 1:
                    unknown.add('Multiple route policies require effective-policy review.')
                for policy in candidates:
                    jwt = node(policy, 'spec', 'traffic', 'jwtAuthentication')
                    providers = items(node(jwt, 'providers'))
                    auth = node(policy, 'spec', 'traffic', 'authorization')
                    expressions = items(node(auth, 'policy', 'matchExpressions'))
                    if (value(jwt, 'mode') == 'Strict' and providers and all(value(x, 'issuer') and '*' not in value(x, 'issuer') and bounded(node(x, 'audiences')) and value(x, 'jwks', 'remote', 'url') and '*' not in value(x, 'jwks', 'remote', 'url') for x in providers) and value(auth, 'action') == 'Allow' and expressions and all(isinstance(x, Scalar) and re.fullmatch(r'jwt\.sub\s*==\s*"[^"*]+"', x.text) for x in expressions)):
                        valid = True
                if not valid:
                    add('SEC-008', p, route.line, 'high', 'Route-scoped strict JWT and bounded subject authorization are not established.', 'Configure route-scoped authentication and authorization.', 'breaking', 'route-auth')
                route_key = (p, route.line)
                if route_key not in checked_tls_routes:
                    checked_tls_routes.add(route_key)
                    gap, uncertain = backend_tls_status(route, of('BackendTLSPolicy'))
                    if uncertain:
                        unknown.add('Backend TLS references or scoped targets require manual evaluation.')
                    if gap:
                        add('ENC-009', p, route.line, 'medium', 'Backend peer-validation intent is not established.', 'Declare scoped backend TLS validation.', 'breaking', 'backend-validation')
        unknown.update({'ENC-007: encryption for each hop requires manual inventory.',
                        'ENC-008: configured encryption does not establish observed encryption.',
                        'ENC-009: peer validation and plaintext rejection are work-unverified.',
                        'Effective admission, policy union, trust, token validation and enforcement are work-unverified.',
                        'Unsupported selectors and policy constructs require manual review.',
                        'Generated workload labels and gateway backend bindings require manual correlation.'})
    else:
        unknown.add('Profile selection is incomplete; control coverage cannot be established.')
    if close_gaps and selected['status'] == 'selected':
        paths = {path for path, _ in records}
        for rule, (path, _) in SCAFFOLDS.items():
            if path not in paths:
                add(rule, path, 1, 'low', 'The review scaffold was not found in the scanned files.',
                    'Add a work-unverified scaffold for the owner to complete.', 'additive-safe', 'scaffold')
    profile = selected['profile']
    coverage = []
    if profile:
        with (ROOT / 'profiles' / profile / 'coverage.json').open(encoding='utf-8') as f:
            matrix = json.load(f)
        implemented = {'NAM-001','NAM-002','NAM-003','NAM-004','NAM-005','NAM-006','NAM-007','NAM-008','NAM-009','NAM-010','NAM-011','PUB-001','SEC-001','SEC-002','SEC-003','SEC-004','SEC-006','SEC-008','SEC-010','MSH-001','MSH-002','MSH-003','ENC-007','ENC-008','ENC-009'}
        coverage = [{'rule_id': x['rule'], 'state': x['state'], 'evidence': 'partial static checks; work-unverified' if x['rule'] in implemented else 'manual/conditional; work-unverified'} for x in matrix['rules']]
    findings.sort(key=lambda x: (x['file'], x['line'], x['rule_id'], x['_code']))
    for item in findings: del item['_code']
    return {'input_status': selected['status'], 'diagnostics': selected['diagnostics'], 'profile': profile,
            'version': selected['version'], 'coverage': coverage, 'unknowns': sorted(unknown),
            'findings': findings, 'limit': 'Static declarations only; not a deployment attestation.'}


def open_dir(path):
    """Open an existing directory without traversing links at any component."""
    path = os.path.abspath(path)
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.split('/'):
            if not part: continue
            next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


def output_dir(target_path, output_path):
    if '..' in Path(target_path).parts or '..' in Path(output_path).parts:
        raise ValueError('unsafe path')
    target = os.path.abspath(target_path)
    output = os.path.abspath(output_path)
    if os.path.commonpath((target, output)) == target:
        raise ValueError('unsafe output')
    # Open both paths without following any link, before any writes.
    tfd = open_dir(target)
    try:
        ofd = open_dir(output)
    except BaseException:
        os.close(tfd)
        raise
    # Also reject aliases to the target tree by checking ancestor device/inode pairs.
    target_stat = os.fstat(tfd)
    cursor = os.dup(ofd)
    try:
        while True:
            here = os.fstat(cursor)
            if (here.st_dev, here.st_ino) == (target_stat.st_dev, target_stat.st_ino):
                raise ValueError('unsafe output')
            up = os.open('..', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=cursor)
            parent = os.fstat(up)
            os.close(cursor)
            cursor = up
            if (here.st_dev, here.st_ino) == (parent.st_dev, parent.st_ino): break
    except BaseException:
        os.close(ofd)
        os.close(tfd)
        raise
    finally:
        os.close(cursor)
    try:
        for name in ('gap-report.json', 'gap-report.md'):
            try:
                st = os.stat(name, dir_fd=ofd, follow_symlinks=False)
                if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                    raise ValueError('unsafe output')
            except FileNotFoundError:
                pass
    except BaseException:
        os.close(ofd)
        os.close(tfd)
        raise
    return ofd, tfd


def markdown(model):
    def cell(v):
        return str(v).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('|', '&#124;').replace('`', '&#96;').replace('[', '&#91;').replace(']', '&#93;').replace('\n', ' ')
    lines = ['# Static readiness gaps', '', model['limit'], '',
             'Input status: ' + cell(model['input_status']), 'Profile: ' + cell(model['profile'] or 'none'),
             'Version: ' + cell(model['version'] or 'none'), '', '## Coverage', '',
             '| Rule | State | Evidence |', '| --- | --- | --- |']
    for row in model['coverage']:
        lines.append('| ' + ' | '.join(cell(row[k]) for k in ('rule_id', 'state', 'evidence')) + ' |')
    lines += ['', '## Unknowns and limits', ''] + ['- ' + cell(x) for x in model['unknowns']]
    lines += ['', '## Findings', '', '| Rule | File | Line | Severity | Evidence | Fix | Classification |', '| --- | --- | --- | --- | --- | --- | --- |']
    for row in model['findings']:
        lines.append('| ' + ' | '.join(cell(row[k]) for k in ('rule_id', 'file', 'line', 'severity', 'evidence', 'fix', 'classification')) + ' |')
    return '\n'.join(lines) + '\n'


class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError('invalid arguments')


def read_terms(path):
    parent, name = os.path.split(os.path.abspath(path))
    fd = open_dir(parent)
    try:
        src = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        try:
            info = os.fstat(src)
            if not stat.S_ISREG(info.st_mode) or info.st_size > 1000000:
                raise ValueError('invalid denylist')
            with os.fdopen(src, 'rb') as stream:
                src = -1
                data = stream.read(1000001)
            if len(data) > 1000000: raise ValueError('invalid denylist')
            return [line.strip() for line in data.decode('utf-8-sig').splitlines() if line.strip() and not line.strip().startswith('#')]
        finally:
            if src != -1: os.close(src)
    finally:
        os.close(fd)


def main(argv=None):
    parser = SafeParser(add_help=False)
    parser.add_argument('target')
    parser.add_argument('--out', required=True)
    parser.add_argument('--denylist')
    parser.add_argument('--close-gaps', action='store_true')
    try:
        args = parser.parse_args(argv)
        ofd, tfd = output_dir(args.target, args.out)
        try:
            terms = read_terms(args.denylist) if args.denylist else []
            model = scan(tfd, terms, close_gaps=args.close_gaps)
            data = {'gap-report.json': json.dumps(model, indent=2, sort_keys=True) + '\n', 'gap-report.md': markdown(model)}
            # Open and validate both destinations before truncating either.
            fds = []
            try:
                for name in data:
                    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=ofd)
                    st = os.fstat(fd)
                    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                        os.close(fd)
                        raise ValueError('unsafe output')
                    fds.append(fd)
                for fd, text in zip(fds, data.values()):
                    os.ftruncate(fd, 0)
                    encoded = text.encode('utf-8')
                    while encoded:
                        n = os.write(fd, encoded)
                        encoded = encoded[n:]
            finally:
                for fd in fds: os.close(fd)
            if model['input_status'] != 'selected': return 2
            return 1 if model['findings'] else 0
        finally:
            os.close(ofd)
            os.close(tfd)
    except SystemExit:
        return 2
    except Exception:
        print('scan: unable to complete safely', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
