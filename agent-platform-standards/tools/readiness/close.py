#!/usr/bin/env python3
"""Plan gap closure and optionally commit fixed review scaffolds in a local dev copy."""

import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

from close_actions import SCAFFOLDS
from scan import open_dir, read_terms, scan

# Approval and routing stay with the actual owner. These roles are starting points.
OWNERS = {
    'PUB': 'Repository owner and security owner',
    'NAM': 'GitOps owner and consumers',
    'ENC': 'Network and application owners',
    'MSH': 'Mesh owner and workload owner',
    'SEC': 'Security owner and workload owner',
}


def git(repo, *args):
    environment = {key: val for key, val in os.environ.items() if not key.startswith('GIT_')}
    environment.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                       GIT_NO_REPLACE_OBJECTS='1', GIT_TERMINAL_PROMPT='0',
                       GIT_NO_LAZY_FETCH='1', GIT_ALLOW_PROTOCOL='file' if args[0] == 'clone' else '',
                       GIT_ATTR_NOSYSTEM='1', GIT_LITERAL_PATHSPECS='1')
    return subprocess.run(
        ['git', '-c', 'core.hooksPath=' + os.devnull, '-c', 'core.fsmonitor=false',
         '-c', 'maintenance.auto=false', '-c', 'gc.auto=0', *args],
        cwd=repo, env=environment, check=True, capture_output=True, text=True, timeout=120,
    ).stdout.rstrip('\n')


def checked_scan(target, terms, **options):
    fd = open_dir(target)
    try:
        return scan(fd, terms, **options)
    finally:
        os.close(fd)


def match_report(target, terms, report):
    """Trust only a fresh scanner result. A part 1 report is still usable for planning."""
    for extended in (True, False):
        fresh = checked_scan(target, terms, close_gaps=extended)
        if fresh['input_status'] == 'selected' and fresh == report:
            return fresh
    raise ValueError('report mismatch')


def entry(gap):
    return {key: gap[key] for key in ('rule_id', 'file', 'line', 'severity', 'evidence')}


def plan(report):
    result = {'profile': report['profile'], 'version': report['version'],
              'status': 'work-unverified', 'additive_safe': [], 'breaking': [],
              'needs_a_human': [], 'commits': [], 'unknowns': report['unknowns']}
    for gap in report['findings']:
        row = entry(gap)
        rule = gap['rule_id']
        owner = OWNERS.get(rule.split('-')[0], 'Platform owner')
        if gap['classification'] == 'additive-safe' and rule in SCAFFOLDS and gap['file'] == SCAFFOLDS[rule][0]:
            result['additive_safe'].append(row)
        elif gap['classification'] == 'breaking':
            if rule.startswith('NAM-'):
                migration = ('Keep existing identities. Inventory consumers and references, agree on the target names with the owner, '
                             'and plan a parallel identity and staged reference cutover in dev.')
            elif rule.startswith('ENC-'):
                migration = ('Inventory each affected hop and its termination. Agree the target service, expected peer '
                             'identity and trust configuration with the owners. Stage in dev and verify the intended '
                             'connection, peer validation and plaintext rejection separately.')
            else:
                migration = ('Capture current rules and dependencies. Agree the allowed callers, tools or traffic '
                             'with the owner. Stage the revised policy in dev and verify expected allow and deny cases.')
            row.update(owner=owner, disposition='refused', needed=gap['fix'], migration=migration,
                       rollback='Keep the pre-change GitOps revision and known-good artifact digests. Restore that '
                                'policy or route consumers back to the existing identity and rerun the dev checks.')
            result['breaking'].append(row)
        else:
            row.update(owner=owner, needed=gap['fix'])
            result['needs_a_human'].append(row)
    return result


def apply(target, destination, report, terms, result):
    root = Path(git(target, 'rev-parse', '--show-toplevel'))
    scope = target.relative_to(root)
    base = git(root, 'rev-parse', '--verify', 'HEAD^{commit}')
    if destination.is_relative_to(root) or destination.is_relative_to(root.resolve()):
        raise ValueError('dev copy must be outside source repo')
    os.close(open_dir(destination.parent))
    # Reserve the name exclusively. Retain a copy created by this run for inspection on failure.
    destination.mkdir(mode=0o700)
    git(destination, 'clone', '--local', '--no-hardlinks', '--no-checkout',
        '--single-branch', '--no-tags', '--template=', '--', str(root), '.')
    git(destination, 'remote', 'remove', 'origin')
    alternates = destination / '.git/objects/info/alternates'
    if os.path.lexists(alternates) or git(destination, 'rev-parse', 'HEAD') != base:
        raise ValueError('clone must have independent objects and the expected base')
    git(destination, 'switch', '--no-recurse-submodules', '-C', 'readiness-dev', base)
    work = destination / scope
    current = checked_scan(work, terms, close_gaps=True)
    if current != report:
        raise ValueError('report must match the committed target')
    result['base_commit'] = base
    result['dev_branch'] = 'readiness-dev'
    for row in result['additive_safe']:
        rule = row['rule_id']
        name, contents = SCAFFOLDS[rule]
        path = (scope / name).as_posix()
        with (work / name).open('x', encoding='utf-8') as stream:
            stream.write(contents)
        git(destination, 'add', '-f', '--', path)
        after = checked_scan(work, terms, close_gaps=True)
        expected = dict(current, findings=[gap for gap in current['findings']
                                          if entry(gap) != row or gap['classification'] != 'additive-safe'])
        if (after != expected or git(destination, 'diff', '--cached', '--no-renames', '--name-status') != 'A\t' + path
                or git(destination, 'show', ':' + path) != contents.rstrip('\n')):
            raise ValueError('addition did not pass its check')
        git(destination, 'diff', '--cached', '--check')
        git(destination, '-c', 'user.name=Readiness Check', '-c', 'user.email=readiness@example.org',
            'commit', '--no-gpg-sign', '-m', 'Add ' + rule + ' readiness scaffold',
            '-m', 'Check: staged single-file addition, exact scaffold content and offline rescan.')
        result['commits'].append({'rule_id': rule, 'commit': git(destination, 'rev-parse', 'HEAD'),
                                  'check': 'single-file addition, exact staged content, offline rescan'})
        current = after


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', type=Path)
    parser.add_argument('gap_report', type=Path)
    parser.add_argument('--denylist')
    parser.add_argument('--dev-copy', type=Path,
                        help='apply to a new local copy outside the source repo and outside GitOps watches')
    args = parser.parse_args(argv)
    result = None
    try:
        if '..' in args.target.parts or (args.dev_copy and '..' in args.dev_copy.parts):
            raise ValueError('unsafe path')
        terms = read_terms(args.denylist) if args.denylist else []
        fd = os.open(args.gap_report, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError('invalid report file')
            data = stream.read(4_000_001)
            if len(data) > 4_000_000:
                raise ValueError('oversized report')
            report = json.loads(data)
        target = args.target.absolute()
        validated = match_report(target, terms, report)
        result = plan(validated)
        if args.dev_copy and result['additive_safe']:
            apply(target, args.dev_copy.absolute(), validated, terms, result)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 1 if (result['breaking'] or result['needs_a_human']
                     or len(result['additive_safe']) != len(result['commits'])) else 0
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        if result is not None:
            result['apply_incomplete'] = True
            print(json.dumps(result, indent=2, sort_keys=True))
        print('close: unable to complete safely', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
