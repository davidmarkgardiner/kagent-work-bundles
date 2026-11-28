"""Exercise the drift CLI with rendered declarations and a local kubectl stub."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests' / 'fixtures' / 'drift'
CLI = ROOT / 'tools' / 'drift' / 'drift.py'
SPEC = importlib.util.spec_from_file_location('drift', CLI)
drift = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = drift
SPEC.loader.exec_module(drift)

STUB = r"""#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

expected = ['--kubeconfig', os.environ['DRIFT_KUBECONFIG'], '--context', 'fixture',
            '--request-timeout=15s']
assert sys.argv[1:6] == expected
args = sys.argv[6:]
with open(os.environ['DRIFT_CALLS'], 'a', encoding='utf-8') as handle:
    handle.write(json.dumps(args) + '\n')
payloads = json.loads(Path(os.environ['DRIFT_API']).read_text())
if args == ['api-resources', '--verbs=list', '-o', 'name']:
    print('\n'.join(payloads))
elif args[0] == 'get' and args[1] in payloads:
    assert args[2:] == (['-o', 'json'] if args[1] == 'namespaces' else ['--all-namespaces', '-o', 'json'])
    failure = os.environ.get('DRIFT_FAILURE')
    if failure and args[1] == 'httproutes.gateway.networking.k8s.io':
        if failure == 'forbidden':
            sys.exit('SENSITIVE_STUB_ERROR')
        if failure == 'malformed':
            print('SENSITIVE_STUB_ERROR')
        elif failure == 'partial':
            print(json.dumps({'kind': 'List', 'items': [], 'metadata': {'continue': 'next'}}))
    else:
        print(json.dumps({'kind': 'List', 'items': payloads[args[1]]}))
else:
    sys.exit('unexpected command')
"""


class DriftTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.gitops = self.root / 'gitops'
        shutil.copytree(FIXTURE / 'gitops', self.gitops)
        self.matrix = self.root / 'matrix.json'
        shutil.copy(FIXTURE / 'matrix.json', self.matrix)
        self.kubeconfig = self.root / 'fixture-config'
        self.kubeconfig.touch()
        self.calls = self.root / 'calls.jsonl'
        self.api = self.root / 'api.json'
        kubectl = self.root / 'kubectl'
        kubectl.write_text(STUB, encoding='utf-8')
        kubectl.chmod(0o700)
        self.env = {**os.environ, 'PATH': f'{self.root}{os.pathsep}{os.environ["PATH"]}',
                    'DRIFT_API': str(self.api), 'DRIFT_CALLS': str(self.calls),
                    'DRIFT_KUBECONFIG': str(self.kubeconfig)}
        self.runs = 0

    def baseline(self):
        audit = drift.Audit(drift.matrix(self.matrix))
        return {key: r.body for key, r in drift.gitops(self.gitops, audit).items()}

    def snapshot(self, docs, missing=None):
        payloads = {}
        for (group, kind), plural in drift.RESOURCES.items():
            if (group, kind) == missing:
                continue
            name = f'{plural}.{group}' if group else plural
            payloads[name] = [body for key, body in docs.items() if key[:2] == (group, kind)]
        self.api.write_text(json.dumps(payloads), encoding='utf-8')

    def invoke(self, live=False, flags=None):
        self.runs += 1
        out = self.root / f'report-{self.runs}'
        command = [sys.executable, '-B', str(CLI), str(self.gitops),
                   '--matrix', str(self.matrix), '--out', str(out)]
        if live:
            command.extend(['--live-test', '--kubeconfig', str(self.kubeconfig), '--test-context', 'fixture'])
        result = subprocess.run(command + (flags or []), env=self.env, cwd=ROOT,
                                capture_output=True, text=True, timeout=15)
        if not out.exists():
            return result, None, ''
        return result, json.loads((out / 'drift.json').read_text()), (out / 'drift.md').read_text()

    def change(self, filename, old, new):
        path = self.gitops / filename
        raw = path.read_text()
        self.assertIn(old, raw)
        path.write_text(raw.replace(old, new))

    def test_offline_baseline_never_calls_kubectl(self):
        result, report, _ = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report['mode'], 'offline')
        self.assertEqual(report['findings'], [])
        self.assertFalse(self.calls.exists())

    def test_seeded_gitops_drift_produces_both_reports_without_leaking_secret(self):
        self.change('gateway.yaml', 'mode: Strict', 'mode: Optional')
        self.change('mesh.yaml', 'mode: STRICT', 'mode: PERMISSIVE')
        self.change('mesh.yaml', '  selector:', '  type: NodePort\n  selector:')
        self.change('agent.yaml', 'tools: [get_ticket]', 'tools: []')
        self.change('agent.yaml', 'name: uk8s-support-triage-agent', 'name: uk8s-support-triage')
        self.change('agent.yaml', 'mcp.tool.name == "get_ticket"', 'mcp.tool.name == "add_ticket_note"')
        secret = 'fixture' + '-sensitive'
        (self.gitops / 'literal.json').write_text(json.dumps({
            'apiVersion': 'v1', 'kind': 'Secret',
            'metadata': {'name': 'uk8s-credential', 'namespace': 'uk8s-support-triage'},
            'stringData': {'field': secret},
        }))
        result, report, markdown = self.invoke()
        self.assertEqual(result.returncode, 1, result.stderr)
        ids = {f['rule_id'] for f in report['findings']}
        self.assertTrue({'SEC-001', 'SEC-002', 'SEC-003', 'SEC-008', 'SEC-009', 'MSH-001', 'NAM-003'} <= ids)
        for finding in report['findings']:
            self.assertIn(finding['rule_id'], markdown)
            self.assertTrue(finding['fix'])
            self.assertIn(finding['severity'], ('high', 'medium', 'low'))
            self.assertEqual(finding['status'], 'work-unverified')
        self.assertNotIn(secret, json.dumps(report) + markdown + result.stderr)
        self.assertFalse(self.calls.exists())

    def test_matching_stub_inventory_with_server_defaults(self):
        docs = self.baseline()
        route = next(d for key, d in docs.items() if key[:2] == drift.ROUTE)
        route['status'] = {'parents': []}
        route['spec']['parentRefs'][0].update(group=drift.GATEWAY, kind='Gateway')
        rule = route['spec']['rules'][0]
        rule['backendRefs'][0].update(group='', kind='Service', weight=1)
        rule['matches'] = [{'path': {'type': 'PathPrefix', 'value': '/'}}]
        route['metadata']['labels'] = {'managed-by': 'controller'}
        self.snapshot(docs)
        result, report, _ = self.invoke(live=True)
        self.assertEqual(result.returncode, 0, report)
        self.assertEqual(report['mode'], 'live-test')
        requests = [json.loads(line) for line in self.calls.read_text().splitlines()]
        self.assertTrue(any(args[0] == 'get' for args in requests))
        self.assertTrue(all(args[1] != 'secrets' for args in requests))

    def live_pod(self, containers, init=None):
        return {'apiVersion': 'v1', 'kind': 'Pod',
                'metadata': {'name': 'uk8s-support-triage-workers-abc', 'namespace': 'uk8s-support-triage',
                             'ownerReferences': [{'apiVersion': 'apps/v1', 'kind': 'ReplicaSet', 'name': 'rs',
                                                  'uid': 'u', 'controller': True}]},
                'spec': {'containers': containers, 'initContainers': init or []},
                'status': {'phase': 'Running'}}

    def test_live_pod_without_a_mesh_data_plane_is_msh_011(self):
        docs = self.baseline()
        key = ('', 'Pod', 'uk8s-support-triage', 'uk8s-support-triage-workers-abc')
        docs[key] = self.live_pod([{'name': 'worker'}])
        self.snapshot(docs)
        result, report, _ = self.invoke(live=True)
        self.assertEqual(result.returncode, 1, report)
        self.assertIn(('MSH-011', 'live'), {(f['rule_id'], f['source']) for f in report['findings']})
        for meshed in (self.live_pod([{'name': 'worker'}], init=[{'name': 'istio-proxy'}]),
                       self.live_pod([{'name': 'agentgateway', 'env': [
                           {'name': 'CA_ADDRESS', 'value': 'https://istiod-1-31.istio-system.svc:15012'}]}])):
            docs[key] = meshed
            self.snapshot(docs)
            result, report, _ = self.invoke(live=True)
            self.assertNotIn('MSH-011', {f['rule_id'] for f in report['findings']}, report)

    def test_offline_mode_never_reports_msh_011(self):
        result, report, _ = self.invoke()
        self.assertNotIn('MSH-011', {f['rule_id'] for f in report['findings']})

    def test_live_drift_reports_missing_extra_and_changed_objects(self):
        docs = self.baseline()
        route_key = next(key for key in docs if key[:2] == drift.ROUTE)
        jwt_key = next(key for key in docs if key[-1] == 'uk8s-route-jwt')
        docs.pop(jwt_key)
        extra = copy.deepcopy(docs[route_key])
        extra_key = (*route_key[:2], 'uk8s-external-route', 'other-route')
        extra['metadata'].update(namespace=extra_key[2], name=extra_key[3])
        extra['spec']['rules'][0]['backendRefs'][0]['namespace'] = route_key[2]
        extra['spec']['parentRefs'][0]['name'] = 'uk8s-other-gateway'
        docs[extra_key] = extra
        net = next(d for key, d in docs.items() if key[:2] == drift.NET)
        net['spec']['ingress'].append({})
        peer = next(d for key, d in docs.items() if key[:2] == drift.PEER)
        peer['spec']['portLevelMtls'] = {'8080': {'mode': 'DISABLE'}}
        template = next(d for key, d in docs.items() if key[:2] == drift.TEMPLATE)
        template['spec']['tools'][0]['mcp']['tools'].append('add_ticket_note')
        self.snapshot(docs)
        result, report, _ = self.invoke(live=True)
        self.assertEqual(result.returncode, 1, report)
        ids = {(f['rule_id'], f['source']) for f in report['findings']}
        for rule in ('SEC-002', 'SEC-008', 'SEC-009', 'MSH-001', 'NAM-010'):
            self.assertIn((rule, 'live'), ids)
        self.assertEqual(sum(f['rule_id'] == 'DRF-001' for f in report['findings']), 5)

    def test_shallow_attachment_does_not_establish_route_auth(self):
        self.change('gateway.yaml', 'name: uk8s-support-triage-service-route\n  traffic',
                    'name: uk8s-support-triage-service-route\n      sectionName: only-one-rule\n  traffic')
        result, report, _ = self.invoke()
        self.assertEqual(result.returncode, 1, report)
        self.assertIn('SEC-008', {f['rule_id'] for f in report['findings']})

    def test_subagent_tool_grants_are_included_and_cycles_fail(self):
        docs = self.baseline()
        key = next(key for key in docs if key[:2] == drift.TEMPLATE)
        nested = copy.deepcopy(docs[key])
        nested_name = 'uk8s-nested-template'
        nested['metadata']['name'] = nested_name
        link = {'subAgent': {'templateRef': {'name': nested_name}}}
        docs[key]['spec']['tools'] = [link]
        nested_key = (*key[:3], nested_name)
        docs[nested_key] = nested
        source = self.gitops / 'agent.yaml'
        source.unlink()
        for index, (identity, resource) in enumerate(docs.items()):
            if identity[:2] in (drift.AGENT, drift.TEMPLATE, drift.REMOTE, drift.BACKEND) or identity[-1] == 'uk8s-ticket-grants':
                (self.gitops / f'agent-{index}.json').write_text(json.dumps(resource))
        result, report, _ = self.invoke()
        self.assertEqual(result.returncode, 0, report)

        nested['spec']['tools'].append(link)
        self.snapshot(docs)
        result, report, _ = self.invoke(live=True)
        self.assertEqual(result.returncode, 1, report)
        self.assertIn(('SEC-002', 'live'), {(f['rule_id'], f['source']) for f in report['findings']})

    def test_inline_backend_authorization_takes_precedence(self):
        docs = self.baseline()
        backend = next(body for key, body in docs.items() if key[:2] == drift.BACKEND)
        backend['spec']['policies'] = {'mcp': {'authorization': {'action': 'Allow',
                                             'policy': {'matchExpressions': ['true']}}}}
        self.snapshot(docs)
        result, report, _ = self.invoke(live=True)
        self.assertEqual(result.returncode, 1, report)
        self.assertIn(('SEC-003', 'live'), {(f['rule_id'], f['source']) for f in report['findings']})

    def test_competing_ingress_mesh_policy_is_flagged(self):
        docs = self.baseline()
        source = next(key for key in docs if key[:2] == drift.AUTH)
        added = (*source[:3], 'uk8s-extra-allow')
        docs[added] = {
            'apiVersion': drift.ISTIO + '/v1', 'kind': 'AuthorizationPolicy',
            'metadata': {'name': added[-1], 'namespace': added[2]},
            'spec': {'selector': {'matchLabels': {'app': 'uk8s-example'}}, 'rules': [{}]},
        }
        self.snapshot(docs)
        result, report, _ = self.invoke(live=True)
        self.assertEqual(result.returncode, 1, report)
        self.assertIn(('SEC-009', 'live'), {(f['rule_id'], f['source']) for f in report['findings']})

    def test_live_api_errors_do_not_become_empty_success(self):
        docs = self.baseline()
        self.snapshot(docs)
        for failure in ('forbidden', 'malformed', 'partial'):
            with self.subTest(failure=failure):
                self.env['DRIFT_FAILURE'] = failure
                result, report, markdown = self.invoke(live=True)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(report['result'], 'incomplete')
                self.assertNotIn('SENSITIVE_STUB_ERROR', json.dumps(report) + markdown + result.stderr)

    def test_missing_required_discovery_and_explicit_test_context(self):
        self.snapshot(self.baseline(), missing=drift.PEER)
        result, report, _ = self.invoke(live=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(report['result'], 'incomplete')
        self.calls.unlink()
        result, report, _ = self.invoke(flags=['--live-test'])
        self.assertEqual(result.returncode, 2)
        self.assertIsNone(report)
        self.assertFalse(self.calls.exists())

    def test_incomplete_matrix_and_unsupported_yaml_are_errors(self):
        document = self.gitops / 'unsupported.yaml'
        document.write_text('apiVersion: v1\nkind: List\nmetadata: {}\nitems: []\n')
        result, report, _ = self.invoke()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(report['result'], 'incomplete')
        document.unlink()
        self.matrix.write_text('{"mesh_root":"a","mesh_root":"b"}')
        result, report, _ = self.invoke()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(report['result'], 'incomplete')


if __name__ == '__main__':
    unittest.main()
