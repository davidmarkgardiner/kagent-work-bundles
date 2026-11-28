"""Offline checks for the checked s6 decision provenance."""
import datetime
from pathlib import Path
import unittest
from urllib.parse import urlsplit, urlunsplit

CHOICES = ['Material for MkDocs 9.8.2, despite its announced end of life',
 'MkDocs pinned at 1.6.1',
 'Strict mode with every `links` and `nav` check at `warn`',
 '`use_directory_urls: false`',
 'Site pages are generated at build time, not committed',
 'Links to repository files outside the site become text and a path',
 'The agent map is embedded with an iframe and the GitOps files are copied beside it',
 '`theme.font: false`',
 'A generated `build/mkdocs-site.yml` with `INHERIT` and a nav built from sorted globs',
 '`pymdownx.superfences` added to the Markdown extensions',
 'Heading anchors use the `pymdownx.slugs` lower-case slugify',
 'The build refuses risky `--site-dir` and `--gitops` values',
 "The docs site's light palette is the deck tokens, for docs and map alike: red, white and black",
 "The docs site's dark palette is the fieldnotes night neutrals with the deck red, for docs and map alike",
 'A 4px red bar on top of the site header',
 'Links are underlined in dark, and the current navigation entry is bold',
 'The site uses the deck system font stacks, with `theme.font: false`',
 'Open: the contrast of highlighted code on the new code backgrounds has not been checked',
 'Docs site screenshots are taken from the site served on 127.0.0.1, once the search input is visible and '
 'the page is still',
 'GitHub actions are pinned to a full commit SHA, with the tag in a comment',
 'The workflow token has `contents: read` only, and checkout has `persist-credentials: false`',
 'CI installs with `pip install --require-hashes` from the locked requirements',
 'GitLab runs the job on merge request pipelines and on the default branch',
 'CI only builds and keeps `site/` as an artifact for 14 days; it publishes nothing',
 'CI uses Python 3.14.10 (latest stable 3.15.2)',
 'The GitHub job runs on `ubuntu-26.04`, not `ubuntu-latest`']
ASSIGNED = [['S1-release', 'S1-eol'],
 ['S2-release', 'S2-python'],
 ['S2-config'],
 ['S2-config', 'S4-config'],
 ['S2-config', 'S2-build'],
 ['S2-config'],
 ['F-iframe', 'F-csp', 'S2-build'],
 ['S3-fonts'],
 ['S2-config'],
 ['F-fences', 'F-fences-compat'],
 ['F-slugs', 'F-slugs-compat'],
 ['S2-build', 'F-paths'],
 ['D1-launch', 'D1-helper', 'S3-colors'],
 ['D2-css', 'D1-launch', 'D1-helper', 'S3-colors'],
 ['D1-launch', 'D1-helper', 'D3-wcag'],
 ['D2-css', 'D3-wcag'],
 ['D1-launch', 'D1-helper', 'S3-fonts'],
 ['S3-colors', 'D3-wcag'],
 ['S3-search', 'D4-shot'],
 ['S5-pin', 'S5-checkout-release', 'S5-python-release', 'S5-upload-release'],
 ['S5-permissions', 'S5-checkout-input'],
 ['F-hashes'],
 ['S6-rules'],
 ['F-github-artifacts', 'F-gitlab-artifacts'],
 ['S7-pin', 'S7-stable', 'S7-image', 'S2-python'],
 ['S5-runner']]
SOURCES = {'D1-helper': ('https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/kagent-a2a-eval-pipeline/presentation/helper-crew-deck.html',
               'commit 7a0401b6d676946f64e3699110e0b28653da5fb9'),
 'D1-launch': ('https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/kagent-a2a-eval-pipeline/presentation/launch-deck.html',
               'commit 7a0401b6d676946f64e3699110e0b28653da5fb9'),
 'D2-css': ('https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-platform-mkdocs/custom_theme/assets/fieldnotes.css',
            'commit 7a0401b6d676946f64e3699110e0b28653da5fb9'),
 'D3-wcag': ('https://www.w3.org/TR/2024/REC-WCAG22-20241212/', 'edition 2024-12-12'),
 'D4-shot': ('https://chromium.googlesource.com/chromium/src/+/refs/tags/155.0.8059.84/components/headless/command_handler/headless_command_switches.cc',
             'tag 155.0.8059.84'),
 'F-csp': ('https://github.com/w3c/webappsec-csp/blob/e3461f7cc529/index.bs', 'commit e3461f7cc529'),
 'F-fences': ('https://github.com/facelessuser/pymdown-extensions/blob/13.1.2/docs/src/markdown/extensions/superfences.md',
              'tag 13.1.2'),
 'F-fences-compat': ('https://github.com/facelessuser/pymdown-extensions/blob/12.3/docs/src/markdown/extensions/superfences.md',
                     'tag 12.3'),
 'F-github-artifacts': ('https://github.com/actions/upload-artifact/blob/cf430e030ddbb5b0abf93d22962f4752f3646cd9/action.yml',
                        'commit cf430e030ddbb5b0abf93d22962f4752f3646cd9'),
 'F-gitlab-artifacts': ('https://github.com/gitlabhq/gitlabhq/blob/d7b9a6176ab4/doc/ci/yaml/_index.md',
                        'commit d7b9a6176ab4'),
 'F-hashes': ('https://github.com/pypa/pip/blob/26.3/docs/html/topics/secure-installs.md', 'tag 26.3'),
 'F-iframe': ('https://github.com/whatwg/html/blob/0162cee0c42a82267354d38fbc6a2503ee295b77/source',
              'commit 0162cee0c42a82267354d38fbc6a2503ee295b77'),
 'F-paths': ('https://github.com/python/cpython/blob/v3.14.10/Doc/library/os.path.rst', 'tag v3.14.10'),
 'F-slugs': ('https://github.com/facelessuser/pymdown-extensions/blob/13.1.2/pymdownx/slugs.py', 'tag 13.1.2'),
 'F-slugs-compat': ('https://github.com/facelessuser/pymdown-extensions/blob/12.3/pymdownx/slugs.py', 'tag 12.3'),
 'S1-eol': ('https://github.com/squidfunk/mkdocs-material/releases/tag/9.8.0', 'tag 9.8.0'),
 'S1-release': ('https://github.com/squidfunk/mkdocs-material/releases/tag/9.8.2', 'tag 9.8.2'),
 'S2-build': ('https://github.com/mkdocs/mkdocs/blob/1.6.1/mkdocs/commands/build.py', 'tag 1.6.1'),
 'S2-config': ('https://github.com/mkdocs/mkdocs/blob/1.6.1/docs/user-guide/configuration.md', 'tag 1.6.1'),
 'S2-python': ('https://github.com/mkdocs/mkdocs/blob/1.6.1/pyproject.toml', 'tag 1.6.1'),
 'S2-release': ('https://github.com/mkdocs/mkdocs/releases/tag/1.6.1', 'tag 1.6.1'),
 'S3-colors': ('https://github.com/squidfunk/mkdocs-material/blob/9.8.2/docs/setup/changing-the-colors.md',
               'tag 9.8.2'),
 'S3-fonts': ('https://github.com/squidfunk/mkdocs-material/blob/9.8.2/docs/setup/changing-the-fonts.md', 'tag 9.8.2'),
 'S3-search': ('https://github.com/squidfunk/mkdocs-material/blob/9.8.2/docs/plugins/offline.md', 'tag 9.8.2'),
 'S4-config': ('https://example.org/source-bundles/blob/7a0401b6d676946f64e3699110e0b28653da5fb9/agent-platform-mkdocs/mkdocs.yml',
               'commit 7a0401b6d676946f64e3699110e0b28653da5fb9'),
 'S5-checkout-input': ('https://github.com/actions/checkout/blob/3d3c42e5aac5ba805825da76410c181273ba90b1/action.yml',
                       'commit 3d3c42e5aac5ba805825da76410c181273ba90b1'),
 'S5-checkout-release': ('https://github.com/actions/checkout/releases/tag/v7.0.1', 'tag v7.0.1'),
 'S5-permissions': ('https://github.com/github/docs/blob/df6faa250dc4/content/actions/reference/workflows-and-actions/workflow-syntax.md',
                    'commit df6faa250dc4'),
 'S5-pin': ('https://github.com/github/docs/blob/df6faa250dc4/content/actions/reference/security/secure-use.md',
            'commit df6faa250dc4'),
 'S5-python-release': ('https://github.com/actions/setup-python/releases/tag/v7.1.0', 'tag v7.1.0'),
 'S5-runner': ('https://github.com/actions/runner-images/blob/e015a08e7601/README.md', 'commit e015a08e7601'),
 'S5-upload-release': ('https://github.com/actions/upload-artifact/releases/tag/v7.0.2', 'tag v7.0.2'),
 'S6-rules': ('https://github.com/gitlabhq/gitlabhq/blob/d7b9a6176ab4/doc/ci/jobs/job_rules.md', 'commit d7b9a6176ab4'),
 'S7-image': ('https://github.com/docker-library/python/blob/3a144d79062a/versions.json', 'commit 3a144d79062a'),
 'S7-pin': ('https://github.com/python/cpython/tree/v3.14.10', 'tag v3.14.10'),
 'S7-stable': ('https://github.com/python/cpython/tree/v3.15.2', 'tag v3.15.2')}
FRAGMENTS = {('A 4px red bar on top of the site header', 'D3-wcag'): 'non-text-contrast',
 ('Links are underlined in dark, and the current navigation entry is bold', 'D3-wcag'): 'use-of-color',
 ('Open: the contrast of highlighted code on the new code backgrounds has not been checked', 'D3-wcag'): 'contrast-minimum',
 ('Strict mode with every `links` and `nav` check at `warn`', 'S2-config'): 'validation'}

FIELDS = ('Choice', 'Reason', 'Source (URL)', 'Version or commit', 'Checked', 'Status', 'Specialist')
SPECIALISTS = {'Upstream researcher', 'Documentation and visual design', 'Agent-friendly repository',
               'Kubernetes security and encryption', 'GitOps and naming', 'Istio and mesh',
               'kagent, Substrate and agentgateway'}
DOCUMENT = Path(__file__).resolve().parents[1] / 'docs/DECISIONS.md'


def parse_table(text):
    heading = '## s6: Docs site and build-only CI'
    if text.count(heading) != 1:
        raise ValueError(f'{CHOICES[0]}: Choice: missing or duplicate table heading')
    section = text.split(heading, 1)[1].split('\n## ', 1)[0]
    lines = [line for line in section.splitlines() if line.startswith('|')]
    if len(lines) < 2 or [x.strip() for x in lines[0].strip('|').split('|')] != list(FIELDS):
        raise ValueError(f'{CHOICES[0]}: Choice: invalid table header')
    result = []
    for line in lines[2:]:
        cells = [x.strip() for x in line.strip('|').split('|')]
        if len(cells) != len(FIELDS):
            raise ValueError(f'{cells[0] if cells else CHOICES[0]}: fields: wrong count')
        result.append(cells)
    return result


def citations(value, choice, field):
    result = {}
    for entry in value.split(';'):
        key, sep, item = entry.strip().partition(': ')
        if not sep or not key or not item or key in result:
            raise ValueError(f'{choice}: {field}: malformed or duplicate ID')
        result[key] = item
    return result


def pinned_url(source_id, url):
    parts = urlsplit(url)
    base = urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ''))
    return parts.scheme == 'https' and bool(parts.netloc) and base == SOURCES[source_id][0]


def validate(rows):
    names = [row[0] for row in rows]
    for choice in CHOICES:
        if names.count(choice) != 1:
            raise ValueError(f'{choice}: Choice: missing or duplicate row')
    if names != CHOICES:
        raise ValueError(f'{next((n for n in names if n not in CHOICES), CHOICES[0])}: Choice: unexpected row or order')
    for index, row in enumerate(rows):
        choice = row[0]
        for field, value in zip(FIELDS, row):
            if not value:
                raise ValueError(f'{choice}: {field}: empty')
        urls = citations(row[2], choice, FIELDS[2])
        pins = citations(row[3], choice, FIELDS[3])
        expected = set(ASSIGNED[index])
        if set(urls) != expected:
            raise ValueError(f'{choice}: {FIELDS[2]}: required IDs differ')
        if set(pins) != expected:
            raise ValueError(f'{choice}: {FIELDS[3]}: required IDs differ')
        for key in expected:
            if not pinned_url(key, urls[key]):
                raise ValueError(f'{choice}: {FIELDS[2]}: invalid pinned URL for {key}')
            if pins[key] != SOURCES[key][1]:
                raise ValueError(f'{choice}: {FIELDS[3]}: invalid pin for {key}')
            fragment = FRAGMENTS.get((choice, key))
            if fragment and urlsplit(urls[key]).fragment != fragment:
                raise ValueError(f'{choice}: {FIELDS[2]}: invalid fragment for {key}')
        try:
            date = datetime.date.fromisoformat(row[4])
            if date.isoformat() != row[4]:
                raise ValueError('not canonical')
        except ValueError:
            raise ValueError(f'{choice}: {FIELDS[4]}: invalid date') from None
        if row[5] != 'work-unverified':
            raise ValueError(f'{choice}: {FIELDS[5]}: invalid status')
        names = [name.strip() for name in row[6].split(';')]
        if not names or any(name not in SPECIALISTS for name in names) or len(names) != len(set(names)):
            raise ValueError(f'{choice}: {FIELDS[6]}: invalid specialist')


class ProvenanceTests(unittest.TestCase):
    def test_committed(self):
        validate(parse_table(DOCUMENT.read_text(encoding='utf-8')))

    def test_provenance_cases(self):
        valid = parse_table(DOCUMENT.read_text(encoding='utf-8'))
        validate(valid)

        def rejected(index, field, value):
            rows = [r[:] for r in valid]
            rows[index][field] = value
            with self.subTest(choice=CHOICES[index], field=FIELDS[field], value=value):
                with self.assertRaises(ValueError) as error:
                    validate(rows)
                self.assertIn(CHOICES[index], str(error.exception))
                self.assertIn(FIELDS[field], str(error.exception))

        rejected(0, 0, '')
        for i, row in enumerate(valid):
            for field in range(1, 7):
                rejected(i, field, '')
            for key in ASSIGNED[i]:
                for field in (2, 3):
                    entries = row[field].split('; ')
                    rejected(i, field, '; '.join(e for e in entries if not e.startswith(key + ': ')))
                    rejected(i, field, row[field].replace(key + ': ', key + ': ', 1) + '; ' + next(e for e in entries if e.startswith(key + ': ')))
                    rejected(i, field, row[field].replace(key + ': ' + (SOURCES[key][0] if field == 2 else SOURCES[key][1]), key + ': ', 1))
                rejected(i, 3, row[3].replace(key + ': ' + SOURCES[key][1], key + ': tag wrong'))
        for (choice, key), fragment in FRAGMENTS.items():
            i = CHOICES.index(choice)
            for replacement in ('', '#wrong'):
                rejected(i, 2, valid[i][2].replace('#' + fragment, replacement))
        for status in ('upstream-recommended', 'work-unverified, upstream-recommended', 'lab-proven', 'unknown'):
            rejected(0, 5, status)
        rejected(0, 4, '2026-02-30')
        rejected(0, 6, 'Unknown specialist')
        rejected(0, 2, valid[0][2].replace('S1-release:', 'unmatched:'))
        rejected(0, 3, valid[0][3].replace('S1-release:', 'unmatched:'))
        rejected(0, 2, valid[0][2].replace(SOURCES['S1-release'][0], '/relative'))
        rejected(0, 2, valid[0][2].replace('https://', 'http://', 1))
        for ref in ('', '/tree/main', '/tree/latest', '/tree/v0.0.0'):
            for fragment in ('', '#section'):
                rejected(24, 2, valid[24][2].replace(SOURCES['S7-pin'][0], 'https://github.com/python/cpython' + ref + fragment))
        for key in ('S2-config', 'D3-wcag', 'S7-pin', 'S7-stable'):
            for fragment in ('', '#section'):
                self.assertTrue(pinned_url(key, SOURCES[key][0] + fragment))
        for rows in (valid[1:], valid + [valid[0]]):
            with self.assertRaises(ValueError) as error:
                validate(rows)
            self.assertIn(CHOICES[0], str(error.exception))
            self.assertIn('Choice', str(error.exception))
