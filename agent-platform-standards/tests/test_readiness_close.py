"""Exercise close through the offline scanner and CLI against both shipped fixtures."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CloseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / 'out'
        self.out.mkdir()
        self.report = self.out / 'gap-report.json'
        self.dev = self.root / 'dev'

    def git(self, repo, *args):
        return subprocess.check_output(['git', '-C', repo, *args], text=True).strip()

    def fixture(self, version, *, breaking=False, human=False, repo=False):
        target = self.root / ('fixture-' + version)
        shutil.copytree(ROOT / ('templates/secure-' + version), target)
        if breaking:
            gateway = target / 'gateway.yaml'
            text = gateway.read_text()
            old = 'kind: Service\n      name: <AGENT_SERVICE_NAME>'
            self.assertEqual(text.count(old), 1)
            gateway.write_text(text.replace(old, 'kind: Service\n      name: <UNRELATED_SERVICE_NAME>'))
        if human:
            (target / 'fixture.txt').write_text('password' + '=' + 'synthetic-value\n')
        if repo:
            self.git(target, 'init', '-q')
            self.git(target, 'add', '.')
            self.git(target, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.org',
                     'commit', '--no-gpg-sign', '-qm', 'Fixture')
        return target

    def cli(self, name, *args):
        return subprocess.run([sys.executable, str(ROOT / 'tools/readiness' / name), *map(str, args)],
                              capture_output=True, text=True)

    def scan(self, target, *args):
        proc = self.cli('scan.py', target, '--out', self.out, *args)
        self.assertIn(proc.returncode, (0, 1), proc.stderr)
        return json.loads(self.report.read_text())

    def test_both_versions_close_only_scaffolds(self):
        for version in ('0.9', '1.0'):
            with self.subTest(version=version):
                target = self.fixture(version, breaking=True, repo=True)
                self.dev = self.root / ('dev-' + version)
                base = self.git(target, 'rev-parse', 'HEAD')
                report = self.scan(target, '--close-gaps')
                self.assertEqual(
                    {(row['rule_id'], row['classification']) for row in report['findings']},
                    {('ENC-009', 'breaking'), ('MSH-008', 'additive-safe'), ('ENC-001', 'additive-safe')},
                )
                proc = self.cli('close.py', target, self.report, '--dev-copy', self.dev)
                self.assertEqual(proc.returncode, 1, (proc.stderr, proc.stdout))
                close = json.loads(proc.stdout)
                self.assertEqual(close['profile'], 'kagent-' + version)
                self.assertEqual(close['base_commit'], base)
                self.assertEqual(self.git(self.dev, 'remote'), '')
                self.assertEqual(self.git(target, 'rev-parse', 'HEAD'), base)
                self.assertEqual(self.git(target, 'status', '--porcelain'), '')
                self.assertEqual(self.git(self.dev, 'status', '--porcelain'), '')
                commits = self.git(self.dev, 'rev-list', '--reverse', base + '..HEAD').splitlines()
                self.assertEqual(commits, [row['commit'] for row in close['commits']])
                self.assertEqual([self.git(self.dev, 'diff-tree', '--no-commit-id', '--name-status', '-r', sha)
                                  for sha in commits],
                                 ['A\treadiness-connections.md', 'A\treadiness-mesh-exceptions.md'])
                self.assertEqual(self.scan(self.dev, '--close-gaps')['findings'],
                                 [row for row in report['findings'] if row['classification'] == 'breaking'])
                self.assertEqual(close['breaking'][0]['disposition'], 'refused')
                self.assertTrue(close['breaking'][0]['migration'])
                self.assertTrue(close['breaking'][0]['rollback'])

    def test_human_routing_and_forged_classification(self):
        target = self.fixture('1.0', breaking=True, human=True)
        report = self.scan(target)
        proc = self.cli('close.py', target, self.report, '--dev-copy', self.dev)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual({row['rule_id'] for row in result['needs_a_human']}, {'SEC-001', 'PUB-001'})
        self.assertTrue(all(row['owner'] and row['needed'] for row in result['needs_a_human']))
        self.assertFalse(self.dev.exists())
        breaking = next(row for row in report['findings'] if row['classification'] == 'breaking')
        breaking['classification'] = 'additive-safe'
        self.report.write_text(json.dumps(report))
        proc = self.cli('close.py', target, self.report, '--dev-copy', self.dev)
        self.assertEqual(proc.returncode, 2)
        self.assertFalse(self.dev.exists())

    def test_uncommitted_scan_cannot_authorize_commits(self):
        target = self.fixture('0.9', repo=True)
        base = self.git(target, 'rev-parse', 'HEAD')
        label = target / 'fixture.txt'
        label.write_text('password' + '=' + 'synthetic-value\n')
        self.scan(target, '--close-gaps')
        proc = self.cli('close.py', target, self.report, '--dev-copy', self.dev)
        self.assertEqual(proc.returncode, 2, proc.stdout)
        self.assertEqual(self.git(self.dev, 'rev-parse', 'HEAD'), base)
        self.assertEqual(self.git(target, 'rev-parse', 'HEAD'), base)

    def test_clean_completion_and_exclusive_destination(self):
        target = self.fixture('0.9', repo=True)
        self.scan(target, '--close-gaps')
        planned = self.cli('close.py', target, self.report)
        self.assertEqual(planned.returncode, 1)
        self.assertFalse(self.dev.exists())
        self.dev.mkdir()
        refused = self.cli('close.py', target, self.report, '--dev-copy', self.dev)
        self.assertEqual(refused.returncode, 2)
        self.assertEqual(list(self.dev.iterdir()), [])
        self.dev.rmdir()
        done = self.cli('close.py', target, self.report, '--dev-copy', self.dev)
        self.assertEqual(done.returncode, 0, (done.stderr, done.stdout))
        self.assertEqual(self.scan(self.dev, '--close-gaps')['findings'], [])

    def test_gitops_subtree_and_source_hooks(self):
        target = self.fixture('1.0')
        repo = self.root / 'source'
        repo.mkdir()
        target = target.rename(repo / 'gitops')
        (repo / 'README.md').write_text('# Parent scope\n')
        self.git(repo, 'init', '-q')
        self.git(repo, 'add', '.')
        self.git(repo, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.org',
                 'commit', '--no-gpg-sign', '-qm', 'Fixture')
        hooks = self.root / 'hooks'
        hooks.mkdir()
        hook = hooks / 'pre-commit'
        hook.write_text('#!/bin/sh\nexit 99\n')
        hook.chmod(0o700)
        self.git(repo, 'config', 'core.hooksPath', str(hooks))

        self.scan(target, '--close-gaps')
        proc = self.cli('close.py', target, self.report, '--dev-copy', self.dev)
        self.assertEqual(proc.returncode, 0, (proc.stderr, proc.stdout))
        self.assertEqual(self.git(self.dev, 'diff', '--name-status', 'HEAD~2', 'HEAD'),
                         'A\tgitops/readiness-connections.md\nA\tgitops/readiness-mesh-exceptions.md')
        self.assertEqual(self.git(repo, 'status', '--porcelain'), '')
