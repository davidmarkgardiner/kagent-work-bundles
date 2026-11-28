"""Exact-result tests of the offline chart and runtime selector."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / 'tools/readiness/compare.py'
spec = importlib.util.spec_from_file_location('readiness_compare', MODULE)
compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compare)

ARGO = '''apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: sample
spec:
  source:
    chart: {chart}
    repoURL: ghcr.io/kagent-dev/kagent/helm
    targetRevision: {version}
'''
AGENT = '''apiVersion: {api}
kind: Agent
metadata:
  name: example
spec:
{spec}
'''
HARNESS = '''apiVersion: api.kagent.dev/v1alpha3
kind: Harness
metadata:
  name: test
spec:
  substrate:
    workerPoolRef:
      name: test
'''
WORKERPOOL = '''apiVersion: ate.dev/v1
kind: WorkerPool
metadata:
  name: test
spec:
  replicas: 1
'''
FLUX = '''apiVersion: source.toolkit.fluxcd.io/v1
kind: HelmRepository
metadata:
  name: source
spec:
  type: oci
  url: oci://ghcr.io/kagent-dev/kagent/helm
---
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata:
  name: sample
spec:
  chart:
    spec:
      chart: {chart}
      version: {version}
      sourceRef:
        kind: HelmRepository
        name: source
'''


class Selection(unittest.TestCase):
    def result(self, *documents):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, 'input.yaml').write_text('\n---\n'.join(documents))
            return compare.compare(tmp)

    def assert_result(self, result, code, version=None):
        if code == 'selected':
            self.assertEqual(result['status'], 'selected')
            self.assertEqual(result['version'], version)
            self.assertEqual(result['profile'], {'0.9.0': 'kagent-0.9', '1.0.1': 'kagent-1.0'}[version])
            self.assertEqual(result['diagnostics'], [])
        else:
            self.assertEqual(result['status'], 'incomplete')
            self.assertIsNone(result['profile'])
            self.assertEqual(result['diagnostics'], [code])

    def test_selection_flux_and_argo(self):
        for version, api, body in [('0.9.0', 'kagent.dev/v1alpha2', '  type: Declarative\n  declarative:\n    deployment:\n      replicas: 1'),
                                   ('1.0.1', 'api.kagent.dev/v1alpha3', '  harnessRef:\n    name: test')]:
            for chart in (ARGO, FLUX):
                with self.subTest(version=version, chart=chart):
                    result = self.result(chart.format(chart='kagent', version=version), AGENT.format(api=api, spec=body), *([HARNESS, WORKERPOOL] if version == '1.0.1' else []))
                    self.assert_result(result, 'selected', version)
                    self.assertEqual(result['evidence'][0]['path'], 'input.yaml')
                    self.assertGreater(result['evidence'][0]['line'], 0)

    def test_selection_malformed_sources(self):
        import json
        import shutil
        import subprocess
        import sys
        root = MODULE.parents[2]
        argo = "apiVersion: argoproj.io/v1alpha1\nkind: Application\nmetadata:\n  name: malformed\nspec:\n"
        flux = "apiVersion: helm.toolkit.fluxcd.io/v2\nkind: HelmRelease\nmetadata:\n  name: malformed\nspec:\n  chart:\n"
        cases = [argo + "  source: ghcr.io/kagent-dev/kagent/helm/kagent\n",
                 argo + "  source:\n    - invalid\n",
                 argo + "  sources:\n    - invalid\n    - chart: other\n      repoURL: example.invalid\n",
                 argo + "  sources: []\n", argo + "  other: value\n",
                 flux + "    spec: invalid\n",
                 flux + "    - invalid\n",
                 flux.replace("  chart:\n", "  chart: kagent\n"),
                 flux.replace("  chart:\n", "  chartRef: invalid\n"),
                 flux.replace("  chart:\n", "  other: value\n"),
                 flux.replace("spec:\n  chart:\n", "spec: invalid\n"),
                 flux + "    spec:\n      chart: kagent\n      sourceRef: invalid\n"]
        for suffix, version in [('0.9', '0.9.0'), ('1.0', '1.0.1')]:
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / 'target'
                shutil.copytree(root / 'templates' / ('secure-' + suffix), target)
                self.assert_result(compare.compare(str(target)), 'selected', version)
                for content in cases:
                    with self.subTest(version=version, content=content):
                        extra = target / 'malformed.yaml'
                        extra.write_text(content)
                        result = subprocess.run([sys.executable, str(MODULE), str(target)], text=True, capture_output=True)
                        self.assertEqual(result.returncode, 2)
                        self.assert_result(json.loads(result.stdout), 'input-incomplete')
                        extra.unlink()

    def test_selection_rows(self):
        legacy = AGENT.format(api='kagent.dev/v1alpha2', spec='  type: Declarative\n  declarative:\n    deployment:\n      replicas: 1')
        v3 = AGENT.format(api='api.kagent.dev/v1alpha3', spec='  harnessRef:\n    name: test')
        cases = [([ARGO.format(chart='kagent', version='>=0.9.0'), legacy], 'input-incomplete'),
                 ([ARGO.format(chart='kagent', version='0.9.0'), ARGO.format(chart='kagent-crds', version='1.0.1')], 'pin-conflict'),
                 ([ARGO.format(chart='kagent-crds', version='0.9.0'), legacy], 'missing-pin'),
                 ([ARGO.format(chart='kagent', version='0.9.1'), legacy], 'unsupported-version'),
                 ([ARGO.format(chart='kagent', version='0.9.0'), v3], 'api-conflict'),
                 ([ARGO.format(chart='kagent', version='0.9.0'), AGENT.format(api='kagent.dev/v1alpha1', spec='  type: Declarative\n  declarative:\n    deployment:\n      replicas: 1')], 'input-incomplete'),
                 ([ARGO.format(chart='kagent', version='0.9.0')], 'runtime-unknown')]
        for documents, expected in cases:
            with self.subTest(expected=expected):
                self.assert_result(self.result(*documents), expected)

    def test_selection_agree_and_unresolved(self):
        agent = AGENT.format(api='kagent.dev/v1alpha2', spec='  type: Declarative\n  declarative:\n    deployment:\n      replicas: 1')
        pin = ARGO.format(chart='kagent', version='v0.9.0')
        self.assert_result(self.result(pin, ARGO.format(chart='kagent-crds', version='0.9.0'), agent), 'selected', '0.9.0')
        self.assert_result(self.result(pin, ARGO.format(chart='kagent', version='0.9.0').replace('    repoURL: ghcr.io/kagent-dev/kagent/helm\n', ''), agent), 'input-incomplete')

    def test_selection_decoys_and_sources_precedence(self):
        agent = AGENT.format(api='kagent.dev/v1alpha2', spec='  type: Declarative\n  declarative:\n    deployment:\n      replicas: 1')
        good = ARGO.format(chart='kagent', version='0.9.0')
        decoy = ARGO.format(chart='other', version='9.9.9')
        foreign = ARGO.format(chart='kagent', version='9.9.9').replace('ghcr.io/kagent-dev/kagent/helm', 'example.invalid/chart')
        self.assert_result(self.result(good, decoy, foreign, agent), 'selected', '0.9.0')
        self.assert_result(self.result(decoy), 'missing-pin')
        multi = '''apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: sample
spec:
  source:
    chart: kagent
    repoURL: ghcr.io/kagent-dev/kagent/helm
    targetRevision: 1.0.1
  sources:
    - chart: kagent
      repoURL: ghcr.io/kagent-dev/kagent/helm
      targetRevision: v0.9.0
    - chart: kagent-crds
      repoURL: ghcr.io/kagent-dev/kagent/helm
      targetRevision: 0.9.0
'''
        self.assert_result(self.result(multi, agent), 'selected', '0.9.0')

    def test_selection_reference_and_crd_only(self):
        pin = ARGO.format(chart='kagent', version='0.9.0')
        crd = '''apiVersion: apiextensions.k8s.io/v1
kind: CustomResourceDefinition
metadata:
  name: agents.kagent.dev
'''
        self.assert_result(self.result(crd), 'missing-pin')
        self.assert_result(self.result(pin, crd), 'runtime-unknown')
        self.assert_result(self.result(pin, ARGO.format(chart='kagent', version='0.9.0').replace('    chart: kagent', '    path: nested/kagent')), 'input-incomplete')

    def test_selection_symlink_and_malformed(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / 'a.yaml').write_text('kind: Agent\nkind: Agent\n')
            self.assert_result(compare.compare(tmp), 'input-incomplete')
            (p / 'a.yaml').unlink()
            (p / 'a.yaml').symlink_to('/dev/null')
            self.assert_result(compare.compare(tmp), 'input-incomplete')

    def test_selection_cli_exit_and_redaction(self):
        import json
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'one.yaml').write_text(ARGO.format(chart='kagent', version='0.9.0') + '\n---\n' + AGENT.format(api='kagent.dev/v1alpha2', spec='  type: Declarative\n  declarative:\n    deployment:\n      replicas: 1'))
            result = subprocess.run([sys.executable, str(MODULE), tmp], text=True, capture_output=True)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stdout)['profile'], 'kagent-0.9')
            self.assertNotIn(tmp, result.stdout)
            (folder / 'one.yaml').write_text(ARGO.format(chart='kagent', version='v0.9.0-alpha'))
            result = subprocess.run([sys.executable, str(MODULE), tmp], text=True, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stdout)['diagnostics'], ['input-incomplete'])
            self.assertNotIn('0.9.0-alpha', result.stdout)

    def test_selection_unexpected_exception_is_sanitized(self):
        import contextlib
        import io
        import json
        import sys
        from unittest.mock import patch
        stdout, stderr = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, patch.object(sys, 'argv', ['compare.py', tmp]), \
                patch.object(compare, 'compare', side_effect=KeyError(tmp)), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.assertEqual(compare.main(), 2)
            self.assertEqual(json.loads(stdout.getvalue())['diagnostics'], ['input-incomplete'])
            self.assertNotIn(tmp, stdout.getvalue() + stderr.getvalue())
            self.assertNotIn('Traceback', stdout.getvalue() + stderr.getvalue())

    def test_selection_deep_path_is_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'valid.yaml').write_text(ARGO.format(chart='kagent', version='0.9.0') + '\n---\n' + AGENT.format(api='kagent.dev/v1alpha2', spec='  type: Declarative\n  declarative:\n    deployment:\n      replicas: 1'))
            for _ in range(65):
                folder = folder / 'd'
                folder.mkdir()
            self.assert_result(compare.compare(tmp), 'input-incomplete')

    def test_selection_flux_unresolved_and_conflict(self):
        legacy = AGENT.format(api='kagent.dev/v1alpha2', spec='  type: Declarative\n  declarative:\n    deployment:\n      replicas: 1')
        valid = FLUX.format(chart='kagent', version='0.9.0')
        bad = valid.replace('  type: oci', '  type: default')
        self.assert_result(self.result(bad, legacy), 'input-incomplete')
        absent = valid.replace('  name: source\nspec:', '  name: other\nspec:', 1)
        self.assert_result(self.result(absent, legacy), 'input-incomplete')
        self.assert_result(self.result(valid, ARGO.format(chart='kagent-crds', version='v0.9.0'), legacy), 'selected', '0.9.0')
        self.assert_result(self.result(valid, ARGO.format(chart='kagent-crds', version='1.0.1'), legacy), 'pin-conflict')

    def test_selection_flux_canonical_variants_fail_closed(self):
        pin = ARGO.format(chart='kagent', version='0.9.0')
        agent = AGENT.format(api='kagent.dev/v1alpha2', spec='  type: Declarative\n  declarative:\n    deployment:\n      replicas: 1')
        for url in ('oci://ghcr.io/kagent-dev/kagent/helm/', 'OCI://GHCR.IO/kagent-dev/kagent/helm?tag=x', 'ghcr.io/kagent-dev/kagent/helm/#x'):
            bad = FLUX.format(chart='kagent', version='1.0.1').replace('oci://ghcr.io/kagent-dev/kagent/helm', url)
            self.assert_result(self.result(bad), 'input-incomplete')
            self.assert_result(self.result(pin, agent, bad), 'input-incomplete')

    def test_selection_config_directories_and_nested_worktrees(self):
        pin = ARGO.format(chart='kagent', version='0.9.0')
        agent = AGENT.format(api='kagent.dev/v1alpha2', spec='  type: Declarative\n  declarative:\n    deployment:\n      replicas: 1')
        for directory in ('site', 'dist'):
            with self.subTest(directory=directory), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'base.yaml').write_text(pin + '\n---\n' + agent)
                (root / directory).mkdir()
                (root / directory / 'release.yaml').write_text(ARGO.format(chart='kagent', version='1.0.1'))
                self.assert_result(compare.compare(tmp), 'pin-conflict')
        for marker_is_dir in (False, True):
            with self.subTest(marker_is_dir=marker_is_dir), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'base.yaml').write_text(pin + '\n---\n' + agent)
                nested = root / 'nested'
                nested.mkdir()
                if marker_is_dir:
                    (nested / '.git').mkdir()
                else:
                    (nested / '.git').write_text('gitdir: elsewhere')
                (nested / 'release.yaml').write_text(ARGO.format(chart='kagent', version='1.0.1'))
                self.assert_result(compare.compare(tmp), 'selected', '0.9.0')

    def test_selection_unsupported_relevant_declarations(self):
        pin = ARGO.format(chart='kagent', version='0.9.0')
        agent = AGENT.format(api='kagent.dev/v1alpha2', spec='  type: Declarative\n  declarative:\n    deployment:\n      replicas: 1')
        old_flux = FLUX.format(chart='kagent', version='1.0.1').replace('helm.toolkit.fluxcd.io/v2', 'helm.toolkit.fluxcd.io/v2beta2')
        appset = """apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
spec:
  template:
    spec:
      source:
        repoURL: ghcr.io/kagent-dev/kagent/helm
        chart: kagent
        targetRevision: 1.0.1
"""
        https = ARGO.format(chart='kagent', version='1.0.1').replace('ghcr.io/kagent-dev/kagent/helm', 'https://ghcr.io/kagent-dev/kagent/helm')
        artifact = """apiVersion: source.toolkit.fluxcd.io/v1
kind: OCIRepository
spec:
  url: OCI://GHCR.IO/kagent-dev/kagent/helm/kagent/?x=1
"""
        for declaration in (old_flux, appset, https, artifact):
            with self.subTest(declaration=declaration):
                self.assert_result(self.result(declaration), 'input-incomplete')
                self.assert_result(self.result(pin, agent, declaration), 'input-incomplete')

    def test_selection_unresolved_oci_artifacts(self):
        pin = ARGO.format(chart='kagent', version='0.9.0')
        agent = AGENT.format(api='kagent.dev/v1alpha2', spec='  type: Declarative\n  declarative:\n    deployment:\n      replicas: 1')
        for name in ('kagent', 'kagent-crds'):
            for prefix, suffix in (('', ''), ('oci://', ''), ('', '/'), ('oci://', '/'), ('oci://', '//'), ('oci://', '/?ref=tag'), ('oci://', '#fragment'), ('OCI://', '/')):
                source = f"""apiVersion: argoproj.io/v1alpha1
kind: Application
spec:
  source:
    repoURL: {prefix}ghcr.io/kagent-dev/kagent/helm/{name}{suffix}
    targetRevision: 0.9.0
"""
                with self.subTest(name=name, prefix=prefix, suffix=suffix):
                    self.assert_result(self.result(source), 'input-incomplete')
                    self.assert_result(self.result(pin, agent, source), 'input-incomplete')
        for repo in ('oci://ghcr.io/kagent-dev/kagent/helm', 'ghcr.io/kagent-dev/kagent/helm/', 'oci://ghcr.io/kagent-dev/kagent/helm/', 'oci://ghcr.io/kagent-dev/kagent/helm//', 'ghcr.io/kagent-dev/kagent/helm?ref=tag', 'oci://ghcr.io/kagent-dev/kagent/helm/#fragment', 'OCI://GHCR.IO/kagent-dev/kagent/helm/'):
            bad_scheme = ARGO.format(chart='kagent', version='0.9.0').replace('ghcr.io/kagent-dev/kagent/helm', repo)
            self.assert_result(self.result(bad_scheme), 'input-incomplete')
            self.assert_result(self.result(pin, agent, bad_scheme), 'input-incomplete')
        foreign = ARGO.format(chart='kagent', version='0.9.0').replace('ghcr.io/kagent-dev/kagent/helm', 'oci://foreign.invalid/helm/')
        self.assert_result(self.result(pin, agent, foreign), 'selected', '0.9.0')
        with tempfile.TemporaryDirectory() as empty:
            self.assert_result(compare.compare(empty), 'input-incomplete')

    def test_selection_other_unresolved_references(self):
        pin = ARGO.format(chart='kagent', version='0.9.0')
        agent = AGENT.format(api='kagent.dev/v1alpha2', spec='  type: Declarative\n  declarative:\n    deployment:\n      replicas: 1')
        chartref = """apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
spec:
  chartRef:
    kind: OCIRepository
    name: kagent
"""
        rendered = """apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
helmCharts:
  - name: kagent
"""
        duplicate = FLUX.format(chart='kagent', version='0.9.0').split('---')[0]
        for bad in (chartref, rendered):
            self.assert_result(self.result(pin, agent, bad), 'input-incomplete')
        self.assert_result(self.result(FLUX.format(chart='kagent', version='0.9.0'), duplicate, agent), 'input-incomplete')
        sandbox = """apiVersion: kagent.dev/v1alpha2
kind: SandboxAgent
metadata:
  name: sandbox
"""
        self.assert_result(self.result(pin, agent, sandbox), 'runtime-unknown')
        incompatible = AGENT.format(api='api.kagent.dev/v1alpha3', spec='  harnessRef:\n    name: test')
        self.assert_result(self.result(pin, agent, incompatible), 'api-conflict')
        conflict = self.result(pin, ARGO.format(chart='kagent-crds', version='1.0.1'))
        self.assert_result(conflict, 'pin-conflict')
        self.assertIsNone(conflict['version'])


class References(unittest.TestCase):
    def setUp(self):
        import shutil
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        repo = MODULE.parents[2]
        for name in ('profiles', 'templates', 'schemas', 'rules', 'naming'):
            shutil.copytree(repo / name, self.root / name)
        import sys
        sys.path.insert(0, str(MODULE.parent))
        self.addCleanup(sys.path.remove, str(MODULE.parent))
        import references
        self.references = references
        for version, pin in [('0.9', '0.9.0'), ('1.0', '1.0.1')]:
            directory = self.root / f'templates/secure-{version}'
            (directory / 'release.yaml').write_text(ARGO.format(chart='kagent', version=pin))
            selected = compare.compare(directory)
            self.assertEqual(selected['profile'], f'kagent-{version}', selected)

    def test_references_valid(self):
        self.assertEqual(self.references.check(self.root), [])

    def test_references_matrix_drift(self):
        import json
        for mutation in ('state', 'source', 'checked'):
            with self.subTest(mutation=mutation):
                p = self.root / 'profiles/kagent-0.9/coverage.json'
                original = p.read_text()
                data = json.loads(original)
                data['rules'][0][mutation] = ''
                p.write_text(json.dumps(data))
                self.assertTrue(any('invalid coverage' in r[2] for r in self.references.check(self.root)))
                p.write_text(original)

    def test_references_manifest_and_binding_mutations(self):
        for version, old, new, expected in [
            ('0.9', 'modelConfig: uk8s-readiness-legacy-model', 'modelConfig: uk8s-absent-model', 'MAN-003'),
            ('0.9', 'allowPrivilegeEscalation: false', 'allowPrivilegeEscalation: true', 'SEC-010'),
            ('0.9', 'replicas: 1', 'replicas: invalid', 'MAN-001'),
            ('1.0', 'name: uk8s-readiness-modern-harness', 'name: uk8s-absent-harness', 'MAN-003'),
            ('1.0', 'mode: Strict', 'mode: Optional', 'SEC-008'),
            ('1.0', 'expirationSeconds: 900', 'expirationSeconds: invalid', 'MAN-001'),
        ]:
            with self.subTest(version=version, expected=expected, old=old):
                directory = self.root / f'templates/secure-{version}'
                path = next(p for p in directory.glob('*.yaml') if old in p.read_text())
                original = path.read_text()
                path.write_text(original.replace(old, new, 1))
                self.assertTrue(any(expected in r[2] for r in self.references.check(self.root)))
                path.write_text(original)

    def test_references_missing_fails(self):
        (self.root / 'templates/secure-0.9/agent.yaml').unlink()
        self.assertTrue(any('MAN-003' in r[2] for r in self.references.check(self.root)))

    def test_references_original_dispatch_still_rejects(self):
        import subprocess
        import sys
        repo = MODULE.parents[2]
        agent = self.root / 'templates/agent/agent.yaml'
        agent.write_text(agent.read_text().replace('name: uk8s-support-triage-harness', 'name: uk8s-missing-harness', 1))
        result = subprocess.run([sys.executable, '-B', str(repo / 'tools/check_manifests.py'), str(agent.parent)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('MAN-003', result.stdout)
        fixture = repo / 'tests/fixtures/agent-map/bad/dangling-model'
        result = subprocess.run([sys.executable, '-B', str(repo / 'tools/agent-map/agent_map.py'), str(fixture)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('MAP-', result.stderr)
