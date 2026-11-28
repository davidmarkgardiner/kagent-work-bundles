"""Offline, synthetic readiness scanner contract checks."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCAN = ROOT / 'tools/readiness/scan.py'
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tools/readiness'))
from naming_yaml import parse
from compare import node, value
from scan import backend_tls_status



class ScanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.out = self.root / 'out'
        self.out.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def fixture(self, version):
        target = self.root / ('target-' + version)
        shutil.copytree(ROOT / ('templates/secure-' + version), target)
        return target

    def run_scan(self, target, *args, out=None):
        output = out or self.out
        proc = subprocess.run([sys.executable, '-B', str(SCAN), str(target), '--out', str(output), *args], capture_output=True, text=True)
        report = output / 'gap-report.json'
        return proc, json.loads(report.read_text()) if report.exists() and not report.is_symlink() else None

    def mutate(self, target, old, new):
        for path in sorted(target.glob('*.yaml')):
            content = path.read_text()
            if old in content:
                changed = content.replace(old, new, 1)
                self.assertNotEqual(content, changed)
                path.write_text(changed)
                return path.name, content[:content.index(old)].count('\n') + 1
        self.fail('mutation source absent')

    def test_gaps_clean_references(self):
        for version in ('0.9', '1.0'):
            target = self.fixture(version)
            docs = parse((target / 'gateway.yaml').read_text())
            route = next(d for d in docs if value(d, 'kind') == 'HTTPRoute')
            policy = next(d for d in docs if value(d, 'kind') == 'BackendTLSPolicy')
            names = [value(ref, 'name') for rule in node(route, 'spec', 'rules').items
                     for ref in node(rule, 'backendRefs').items]
            targets = [value(ref, 'name') for ref in node(policy, 'spec', 'targetRefs').items
                       if value(ref, 'kind') == 'Service']
            self.assertEqual(names, ['<AGENT_SERVICE_NAME>'])
            self.assertEqual(names, targets)
            proc, report = self.run_scan(target)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(report['profile'], 'kagent-' + version)
            self.assertEqual(report['findings'], [])
            self.assertTrue(report['coverage'])
            self.assertIn('work-unverified', ' '.join(report['unknowns']))
            self.assertIn('not a deployment attestation', report['limit'])

    def test_gaps_backend_tls_binding(self):
        for version in ('0.9', '1.0'):
            with self.subTest(version=version):
                target = self.fixture(version)
                gateway = target / 'gateway.yaml'
                original = gateway.read_text()
                before_out = self.root / ('before-' + version)
                before_out.mkdir()
                proc, report = self.run_scan(target, out=before_out)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(report['profile'], 'kagent-' + version)
                self.assertEqual(report['findings'], [])
                old = 'kind: Service\n      name: <AGENT_SERVICE_NAME>'
                new = 'kind: Service\n      name: <UNRELATED_SERVICE_NAME>'
                self.assertEqual(original.count(old), 1)
                changed = original.replace(old, new)
                self.assertEqual(changed.replace(new, old), original)
                gateway.write_text(changed)
                after_out = self.root / ('after-' + version)
                after_out.mkdir()
                proc, report = self.run_scan(target, out=after_out)
                self.assertEqual(proc.returncode, 1, (proc.stderr, report))
                self.assertEqual(report['profile'], 'kagent-' + version)
                fields = ('rule_id', 'file', 'line', 'severity', 'classification')
                expected = ('ENC-009', 'gateway.yaml', 1, 'medium', 'breaking')
                self.assertEqual([tuple(f[k] for k in fields) for f in report['findings']], [expected])
                md = (after_out / 'gap-report.md').read_text().split('## Findings', 1)[1]
                rows = [line.split('|')[1:-1] for line in md.splitlines() if line.startswith('|')][2:]
                self.assertEqual(len(rows), 1)
                cells = [cell.strip() for cell in rows[0]]
                self.assertEqual((cells[0], cells[1], int(cells[2]), cells[3], cells[6]), expected)

    def test_backend_tls_reference_shapes(self):
        route_text = """apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  namespace: example
spec:
  rules:
    - backendRefs:
        - name: service-a
"""
        policy_text = """apiVersion: gateway.networking.k8s.io/v1
kind: BackendTLSPolicy
metadata:
  namespace: example
spec:
  targetRefs:
    - group: ""
      kind: Service
      name: service-a
  validation:
    hostname: example
    caCertificateRefs:
      - name: ca
"""
        def status(route, policy):
            return backend_tls_status(parse(route)[0], [('p', parse(policy)[0])])
        self.assertEqual(status(route_text, policy_text), (False, False))
        self.assertEqual(status(route_text.replace('name: service-a', 'name: service-b'), policy_text), (True, False))
        for extra in ('group: other', 'kind: Other', 'namespace: other', 'name: ""'):
            changed = route_text.replace('- name: service-a', '- name: service-a\n          ' + extra) if not extra.startswith('name:') else route_text.replace('name: service-a', extra)
            self.assertEqual(status(changed, policy_text), (False, True))
        self.assertEqual(status(route_text, policy_text.replace('name: service-a', 'name: service-a\n      sectionName: port')), (False, True))
        multiple = route_text.replace('- name: service-a', '- name: service-a\n        - name: service-b')
        self.assertEqual(status(multiple, policy_text), (True, False))
        multiple_rules = route_text + '    - backendRefs:\n        - name: service-b\n'
        self.assertEqual(status(multiple_rules, policy_text), (True, False))

    def test_gaps_mutations(self):
        cases = [
            ('mode: Strict', 'mode: Optional', 'SEC-008', 'gateway.yaml', 1, 'high', 'breaking'),
            ('pod-security.kubernetes.io/enforce: restricted', 'pod-security.kubernetes.io/enforce: baseline', 'SEC-010', 'agent.yaml', 1, 'medium', 'breaking'),
            ('mode: STRICT', 'mode: PERMISSIVE', 'MSH-001', 'istio.yaml', 1, 'high', 'breaking'),
            ('<CALLER_SUBJECT>', '*', 'SEC-008', 'gateway.yaml', 1, 'high', 'breaking'),
            ('- <AGENT_ROUTE_AUDIENCE>', '- "*"', 'SEC-008', 'gateway.yaml', 1, 'high', 'breaking'),
            ('hostname: <BACKEND_HOSTNAME>', 'hostname: ""', 'ENC-009', 'gateway.yaml', 1, 'medium', 'breaking'),
        ]
        for version in ('0.9', '1.0'):
            for i, (old, new, rule, file, line, severity, classification) in enumerate(cases):
                target = self.fixture(version)
                self.mutate(target, old, new)
                proc, report = self.run_scan(target)
                self.assertEqual(proc.returncode, 1, (version, old, proc.stderr, report))
                self.assertEqual(report['profile'], 'kagent-' + version)
                self.assertTrue(any(x['rule_id'] == rule and x['file'] == file and x['line'] == line and x['severity'] == severity and x['classification'] == classification for x in report['findings']), (version, old, report['findings']))
                shutil.rmtree(target)

    def test_gaps_tool_grants(self):
        for version, old in (('0.9', '- read_ticket'), ('1.0', '- get_ticket')):
            target = self.fixture(version)
            self.mutate(target, old, '- "*"')
            proc, report = self.run_scan(target)
            self.assertEqual(proc.returncode, 1)
            self.assertTrue(any(x['rule_id'] == 'SEC-002' and x['file'] == 'agent.yaml' and x['line'] == 1 and x['severity'] == 'high' and x['classification'] == 'breaking' for x in report['findings']))

    def test_gaps_policy_scope_and_overrides(self):
        additions = [
            ("""apiVersion: security.istio.io/v1
kind: PeerAuthentication
metadata:
  name: uk8s-override
  namespace: NS
spec:
  mtls:
    mode: PERMISSIVE
""", 'MSH-001'),
            ("""apiVersion: security.istio.io/v1
kind: AuthorizationPolicy
metadata:
  name: uk8s-broad
  namespace: NS
spec:
  action: ALLOW
  rules:
    - from:
        - source:
            principals:
              - "*"
""", 'MSH-003'),
            ("""apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: uk8s-broad
  namespace: NS
spec:
  podSelector: {}
  ingress:
    - from:
        - ipBlock:
            cidr: 0.0.0.0/0
""", 'SEC-006'),
        ]
        for version in ('0.9', '1.0'):
            for text, rule in additions:
                target = self.fixture(version)
                namespace = 'uk8s-readiness-legacy' if version == '0.9' else 'uk8s-readiness-modern'
                (target / 'extra.yaml').write_text(text.replace('NS', namespace))
                proc, report = self.run_scan(target)
                self.assertEqual(proc.returncode, 1, report)
                self.assertEqual(report['profile'], 'kagent-' + version)
                self.assertTrue(any(f['rule_id'] == rule and f['file'] == 'extra.yaml' and f['line'] == 1 and f['severity'] == 'high' and f['classification'] == 'breaking' for f in report['findings']), report)
                shutil.rmtree(target)

    def test_gaps_workload_port_mtls_override(self):
        for version in ('0.9', '1.0'):
            target = self.fixture(version)
            suffix = 'legacy' if version == '0.9' else 'modern'
            (target / 'override.yaml').write_text('apiVersion: security.istio.io/v1\nkind: PeerAuthentication\nmetadata:\n  name: uk8s-override\n  namespace: uk8s-readiness-' + suffix + '\nspec:\n  selector:\n    matchLabels:\n      app.kubernetes.io/name: uk8s-readiness-' + suffix + '-agent\n  portLevelMtls:\n    8080:\n      mode: PERMISSIVE\n')
            proc, report = self.run_scan(target)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(report['profile'], 'kagent-' + version)
            self.assertTrue(any(x['rule_id'] == 'MSH-001' and x['file'] == 'override.yaml' and x['line'] == 1 and x['severity'] == 'high' and x['classification'] == 'breaking' for x in report['findings']))

    def test_gaps_wrong_target_and_unknown_selector(self):
        for version in ('0.9', '1.0'):
            target = self.fixture(version)
            suffix = 'legacy' if version == '0.9' else 'modern'
            self.mutate(target, 'name: uk8s-readiness-' + suffix + '-route\n  traffic:', 'name: uk8s-wrong-route\n  traffic:')
            proc, report = self.run_scan(target)
            self.assertEqual(proc.returncode, 1)
            self.assertTrue(any(x['rule_id'] == 'SEC-008' and x['severity'] == 'high' for x in report['findings']))
            shutil.rmtree(target)
            target = self.fixture(version)
            namespace = 'uk8s-readiness-' + suffix
            (target / 'extra.yaml').write_text('apiVersion: security.istio.io/v1\nkind: AuthorizationPolicy\nmetadata:\n  name: uk8s-unknown\n  namespace: ' + namespace + '\nspec:\n  selector:\n    matchExpressions:\n      - key: unknown\n  action: ALLOW\n')
            proc, report = self.run_scan(target)
            self.assertEqual(proc.returncode, 0, report)
            self.assertTrue(any('selector requires manual' in x for x in report['unknowns']))

    def test_gaps_credential_and_public_oracles(self):
        for version in ('0.9', '1.0'):
            target = self.fixture(version)
            canary = 'gh' + 'p_' + 'D' * 36
            (target / 'sample.yaml').write_text('apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: uk8s-sample\ndata:\n  value: ' + canary + '\n')
            proc, report = self.run_scan(target)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(report['profile'], 'kagent-' + version)
            for rule in ('SEC-001', 'PUB-001'):
                self.assertTrue(any(x['rule_id'] == rule and x['file'] == 'sample.yaml' and x['line'] == 6 and x['severity'] == 'high' and x['classification'] == 'needs-a-human' for x in report['findings']))

    def test_gaps_transport_and_namespace_scope(self):
        for version in ('0.9', '1.0'):
            target = self.fixture(version)
            self.mutate(target, 'mode: STRICT', 'mode: PERMISSIVE')
            proc, report = self.run_scan(target)
            self.assertEqual(proc.returncode, 1)
            self.assertTrue(any(x['rule_id'] == 'ENC-008' and x['file'] == 'agent.yaml' and x['line'] == 1 and x['severity'] == 'medium' and x['classification'] == 'breaking' for x in report['findings']))
            shutil.rmtree(target)
            target = self.fixture(version)
            ns = 'uk8s-readiness-legacy' if version == '0.9' else 'uk8s-readiness-modern'
            (target / 'transport.yaml').write_text('apiVersion: gateway.networking.k8s.io/v1\nkind: Gateway\nmetadata:\n  name: uk8s-test\n  namespace: ' + ns + '\nspec:\n  listeners:\n    - name: http\n      protocol: HTTP\n      port: 80\n')
            proc, report = self.run_scan(target)
            self.assertEqual(proc.returncode, 1)
            self.assertTrue(any(x['rule_id'] == 'ENC-007' and x['file'] == 'transport.yaml' and x['line'] == 8 and x['severity'] == 'medium' and x['classification'] == 'breaking' for x in report['findings']))
            shutil.rmtree(target)
            target = self.fixture(version)
            path = target / 'istio.yaml'
            text = path.read_text().replace('namespace: ' + ns, 'namespace: uk8s-other')
            path.write_text(text)
            proc, report = self.run_scan(target)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(report['profile'], 'kagent-' + version)
            self.assertTrue(any(x['rule_id'] == 'MSH-001' and x['file'] == 'agent.yaml' and x['line'] == 1 for x in report['findings']))
            shutil.rmtree(target)

    def test_gaps_exact_anchored_oracles(self):
        for version in ('0.9', '1.0'):
            # Every case mutates one valid declaration and checks a specific result.
            cases = [
                ('jwt.sub == "<AGENT_SUBJECT>"', 'jwt.sub == "*"', 'SEC-003', 'agent.yaml', 'high', 'breaking'),
                ('uk8s-readiness-' + ('legacy' if version == '0.9' else 'modern') + '-agent', 'INVALID_AGENT', 'NAM-001', 'agent.yaml', 'low', 'breaking'),
                ('apiKeySecret: uk8s-readiness-legacy-model-gateway' if version == '0.9' else 'actorJwt:', 'apiKeySecret: ""' if version == '0.9' else 'unusedJwt:', 'SEC-001' if version == '0.9' else 'SEC-004', 'agent.yaml' if version == '0.9' else 'modelconfig.yaml', 'medium' if version == '0.9' else 'high', 'breaking'),
                ('name: uk8s-allow-nothing', 'name: uk8s-allow-nothing\n  namespace: uk8s-other', 'MSH-002', 'agent.yaml', 'medium', 'breaking'),
            ]
            for old, new, rule, file, severity, classification in cases:
                target = self.fixture(version)
                # Replace namespace rather than introducing a duplicate YAML key.
                if rule == 'MSH-002':
                    path = target / 'istio.yaml'
                    contents = path.read_text()
                    start = contents.index('  name: uk8s-allow-nothing')
                    ns_start = contents.index('  namespace: ', start)
                    ns_end = contents.index('\n', ns_start)
                    changed = contents[:ns_start] + '  namespace: uk8s-other' + contents[ns_end:]
                    self.assertNotEqual(contents, changed)
                    path.write_text(changed)
                else:
                    self.mutate(target, old, new)
                proc, report = self.run_scan(target)
                self.assertEqual(proc.returncode, 1, (version, rule, report, proc.stderr))
                self.assertEqual(report['profile'], 'kagent-' + version)
                content = (target / file).read_text()
                if rule == 'NAM-001':
                    anchor = content[:content.index('INVALID_AGENT')].count('\n') + 1
                elif rule == 'SEC-001' and version == '0.9':
                    anchor = content[:content.index('apiVersion: kagent.dev/v1alpha2\nkind: ModelConfig')].count('\n') + 1
                else:
                    anchor = 1
                self.assertTrue(any(x['rule_id'] == rule and x['file'] == file and x['line'] == anchor and x['severity'] == severity and x['classification'] == classification for x in report['findings']), (version, rule, report['findings']))
                shutil.rmtree(target)

    def test_safety_parity_and_denylist(self):
        target = self.fixture('1.0')
        secret = 'sample' + 'hiddenword'
        deny = self.root / 'deny.txt'
        deny.write_text(secret + '\n')
        (target / (secret + '.yaml')).write_text('apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: uk8s-test\ndata:\n  value: ' + secret + '\n')
        proc, report = self.run_scan(target, '--denylist', str(deny))
        self.assertEqual(proc.returncode, 1)
        md = (self.out / 'gap-report.md').read_text()
        self.assertNotIn(secret, md + json.dumps(report) + proc.stdout + proc.stderr)
        rows = [line for line in md.split('## Findings', 1)[1].splitlines() if line.startswith('| PUB-001 |')]
        expected = [x for x in report['findings'] if x['rule_id'] == 'PUB-001']
        self.assertEqual(len(rows), len(expected))
        for row, finding in zip(rows, expected):
            self.assertIn(finding['file'], row)
            self.assertIn(finding['classification'], row)

    def test_safety_constructed_canaries_and_markdown(self):
        target = self.fixture('1.0')
        hostname = 'service' + '.internal'
        identifier = '-'.join(['12345678', '1234', '1234', '1234', '123456789abc'])
        credential = 'gh' + 'p_' + 'C' * 36
        filename = 'unsafe[click](https___invalid).yaml'
        (target / filename).write_text('apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: uk8s-canary\ndata:\n  value: ' + hostname + '\n  id: ' + identifier + '\n  credential: ' + credential + '\n')
        proc, report = self.run_scan(target)
        self.assertEqual(proc.returncode, 1, report)
        json_text = (self.out / 'gap-report.json').read_text()
        md = (self.out / 'gap-report.md').read_text()
        for canary in (hostname, identifier, credential, filename):
            self.assertNotIn(canary, json_text + md + proc.stdout + proc.stderr)
        self.assertIn('redacted-', md)
        findings_rows = [line for line in md.split('## Findings', 1)[1].splitlines() if line.startswith('| ')][2:]
        self.assertEqual(len(findings_rows), len(report['findings']))

    def test_safety_special_input_and_argument_redaction(self):
        target = self.fixture('0.9')
        os.mkfifo(target / 'pipe.yaml')
        proc, report = self.run_scan(target)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(report['input_status'], 'incomplete')
        marker = 'secret' + 'CLIARG'
        proc = subprocess.run([sys.executable, '-B', str(SCAN), str(target), '--out', str(self.out), '--bad-' + marker], text=True, capture_output=True)
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn(marker, proc.stdout + proc.stderr)

    def test_gaps_target_reference_not_namespace_policy(self):
        for version in ('0.9', '1.0'):
            for field in ('targetRefs', 'targetRef', 'extensionField'):
                target = self.fixture(version)
                path = target / 'istio.yaml'
                original = path.read_text()
                if field == 'targetRefs':
                    replacement = 'spec:\n  targetRefs:\n    - group: gateway.networking.k8s.io\n      kind: Gateway\n      name: uk8s-other-gateway'
                else:
                    replacement = 'spec:\n  ' + field + ':\n    group: gateway.networking.k8s.io\n    kind: Gateway\n    name: uk8s-other-gateway'
                changed = original.replace('spec: {}', replacement, 1)
                self.assertNotEqual(original, changed)
                path.write_text(changed)
                proc, report = self.run_scan(target)
                self.assertEqual(proc.returncode, 1, report)
                self.assertEqual(report['profile'], 'kagent-' + version)
                self.assertTrue(any(x['rule_id'] == 'MSH-002' and x['file'] == 'agent.yaml' and x['line'] == 1 and x['classification'] == 'breaking' for x in report['findings']))
                self.assertIn('AuthorizationPolicy target references or unsupported fields require manual evaluation.', report['unknowns'])
                shutil.rmtree(target)
            target = self.fixture(version)
            path = target / 'istio.yaml'
            original = path.read_text()
            changed = original.replace('spec:\n  action: ALLOW', 'spec:\n  targetRef:\n    kind: Gateway\n    name: uk8s-other-gateway\n  action: ALLOW', 1)
            self.assertNotEqual(original, changed)
            path.write_text(changed)
            proc, report = self.run_scan(target)
            self.assertEqual(proc.returncode, 1, report)
            self.assertTrue(any(x['rule_id'] == 'MSH-003' and x['file'] == 'agent.yaml' and x['line'] == 1 for x in report['findings']))
            self.assertIn('AuthorizationPolicy target references or unsupported fields require manual evaluation.', report['unknowns'])
            shutil.rmtree(target)

    def test_safety_binary_and_large_files_do_not_change_selection(self):
        for version in ('0.9', '1.0'):
            target = self.fixture(version)
            before = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/readiness/compare.py'), str(target)], capture_output=True, text=True)
            self.assertEqual(before.returncode, 0)
            (target / 'asset.png').write_bytes(b'\x89PNG\r\n\x00\xff')
            (target / 'large.txt').write_bytes(b'x' * 2000001)
            after = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/readiness/compare.py'), str(target)], capture_output=True, text=True)
            self.assertEqual(after.returncode, 0)
            self.assertEqual(json.loads(before.stdout), json.loads(after.stdout))
            proc, report = self.run_scan(target)
            self.assertEqual(proc.returncode, 0, report)
            self.assertEqual(report['profile'], 'kagent-' + version)
            self.assertEqual(report['findings'], [])
            self.assertIn('Some non-YAML files were not scanned for public-safety patterns.', report['unknowns'])
            self.assertIn('Some non-YAML files were not scanned', (self.out / 'gap-report.md').read_text())

    def test_safety_repeat_and_incomplete(self):
        target = self.fixture('0.9')
        proc, report = self.run_scan(target)
        self.assertEqual(proc.returncode, 0)
        first = [(self.out / p).read_bytes() for p in ('gap-report.json', 'gap-report.md')]
        self.run_scan(target)
        self.assertEqual(first, [(self.out / p).read_bytes() for p in ('gap-report.json', 'gap-report.md')])
        (target / 'invalid.yaml').write_text('broken: [\n')
        proc, report = self.run_scan(target)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(report['input_status'], 'incomplete')
        self.assertIsNone(report['profile'])
        self.assertIn('incomplete', (self.out / 'gap-report.md').read_text())

    def test_safety_output_links_and_target(self):
        target = self.fixture('1.0')
        proc, _ = self.run_scan(target, out=target)
        self.assertEqual(proc.returncode, 2)
        self.assertFalse((target / 'gap-report.json').exists())
        link = self.root / 'link'
        link.symlink_to(self.out, target_is_directory=True)
        proc, _ = self.run_scan(target, out=link)
        self.assertEqual(proc.returncode, 2)
        (self.out / 'gap-report.json').symlink_to(target / 'agent.yaml')
        before = (target / 'agent.yaml').read_bytes()
        proc, _ = self.run_scan(target)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(before, (target / 'agent.yaml').read_bytes())

    def test_safety_redaction(self):
        target = self.fixture('0.9')
        canary = 'ghp_' + 'A' * 36
        bad_name = 'secret-' + canary + '.yaml'
        (target / bad_name).write_text('apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: uk8s-redaction\ndata:\n  value: ' + canary + '\n')
        proc, report = self.run_scan(target)
        self.assertEqual(proc.returncode, 1)
        self.assertTrue(any(x['rule_id'] == 'PUB-001' for x in report['findings']))
        for contents in ((self.out / 'gap-report.json').read_text(), (self.out / 'gap-report.md').read_text(), proc.stdout, proc.stderr):
            self.assertNotIn(canary, contents)
            self.assertNotIn(str(self.root), contents)
            self.assertNotIn(bad_name, contents)
        self.assertTrue(any(x['file'].startswith('redacted-') for x in report['findings']))

    def test_safety_incomplete_public_and_excluded_worktree(self):
        target = self.fixture('0.9')
        canary = 'ghp_' + 'B' * 36
        (target / 'a-incomplete.yaml').write_text('bad: [\n')
        (target / 'z-sensitive.yaml').write_text('apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: uk8s-canary\ndata:\n  value: ' + canary + '\n')
        nested = target / 'nested'
        nested.mkdir()
        (nested / '.git').write_text('gitdir: /not-used')
        hidden_canary = 'gh' + 'p_' + 'E' * 36
        (nested / 'hidden.yaml').write_text('apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: uk8s-hidden\ndata:\n  value: ' + hidden_canary + '\n')
        proc, report = self.run_scan(target)
        self.assertEqual(proc.returncode, 2)
        self.assertTrue(any(x['rule_id'] == 'PUB-001' for x in report['findings']))
        self.assertNotIn(canary, json.dumps(report))
        self.assertFalse(any(x['file'].startswith('nested/') for x in report['findings']))
        self.assertNotIn(hidden_canary, (self.out / 'gap-report.md').read_text())

    def test_docs_and_cli(self):
        target = self.fixture('0.9')
        proc, report = self.run_scan(target)
        self.assertEqual(proc.returncode, 0)
        self.assertIn('gap-report.json', (ROOT / 'docs-site/production-readiness.md').read_text())
        self.assertIn('production-readiness.md', (ROOT / 'tools/site/build_site.py').read_text())
        self.assertTrue((ROOT / 'skills/production-readiness/SKILL.md').exists())


class ReadinessSiteTests(unittest.TestCase):
    def test_readiness_page_builds(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        site = Path(holder.name) / 'built-site'
        build = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/site/build_site.py'), '--site-dir', str(site)], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(build.returncode, 0, build.stderr)
        page = (site / 'production-readiness.html').read_text()
        self.assertIn('gap-report.json', page)
        self.assertIn('skills/production-readiness/SKILL.html', page)
        self.assertTrue((site / 'skills/production-readiness/SKILL.html').is_file())


if __name__ == '__main__':
    unittest.main()
