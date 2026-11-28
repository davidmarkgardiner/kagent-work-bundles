#!/usr/bin/env python3
"""Select an offline kagent reference from bounded, untrusted YAML inventory."""
import json
import os
from pathlib import Path
import re
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from naming_yaml import Mapping, Scalar, Sequence, YamlError, parse
from check_bundle import scrub

SKIP = {'.git', '.hg', '.svn', '.worktrees', 'node_modules', 'vendor', 'build',
        '__pycache__', '.cache', '.venv', 'venv'}
MAX_FILES, MAX_BYTES, MAX_TOTAL = 10000, 2_000_000, 20_000_000
MAX_PATH, MAX_DEPTH = 1024, 64
CANONICAL = 'ghcr.io/kagent-dev/kagent/helm'
VERSION = re.compile(r'v?(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\Z')


def node(obj, *keys):
    for key in keys:
        if not isinstance(obj, Mapping) or key not in obj.entries:
            return None
        obj = obj.entries[key][1]
    return obj


def value(obj, *keys):
    obj = node(obj, *keys)
    return obj.text if isinstance(obj, Scalar) else None


def normalized_source(url):
    """Normalize only for detecting unresolved canonical references, never for pins."""
    if not url:
        return ''
    return re.sub(r'^[a-z][a-z0-9+.-]*://', '', url, flags=re.IGNORECASE).split('?', 1)[0].split('#', 1)[0].rstrip('/').lower()


def unresolved_reference(item):
    """Find chart or canonical source references in unsupported structures."""
    if isinstance(item, Mapping):
        for key, (_, child) in item.entries.items():
            if isinstance(child, Scalar):
                if key == 'chart' and child.text in ('kagent', 'kagent-crds'):
                    return True
                if normalized_source(child.text) in (CANONICAL, CANONICAL + '/kagent', CANONICAL + '/kagent-crds'):
                    return True
            if unresolved_reference(child):
                return True
    elif isinstance(item, Sequence):
        return any(unresolved_reference(child) for child in item.items)
    return False


def inventory(root, records=None, skipped=None):
    """Read only bounded regular YAML files, without following directory or file links.

    Return a list of (relative path, line-aware document) and an error flag.  Directory
    descriptors pin each traversed directory so replacement with a symlink cannot
    redirect a subsequent open outside the original tree.
    """
    docs, failed = [], False
    count, total, record_total = 0, 0, 0
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        root_fd = os.dup(root) if isinstance(root, int) else os.open(root, flags)
    except OSError:
        return [], True

    def walk(dir_fd, parts):
        nonlocal count, total, record_total, failed
        try:
            if parts:
                try:
                    os.stat('.git', dir_fd=dir_fd, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    return
            names = []
            with os.scandir(dir_fd) as entries:
                for entry in entries:
                    count += 1
                    if count > MAX_FILES:
                        failed = True
                        return
                    names.append(entry.name)
            for name in sorted(names):
                if len('/'.join(parts + [name])) > MAX_PATH:
                    failed = True
                    return
                if name in SKIP:
                    continue
                try:
                    st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
                except OSError:
                    if records is not None and not name.lower().endswith(('.yaml', '.yml')):
                        if skipped is not None: skipped.append(True)
                        continue
                    failed = True
                    continue
                if stat.S_ISDIR(st.st_mode):
                    if len(parts) + 1 > MAX_DEPTH:
                        failed = True
                        return
                    fd = os.open(name, flags, dir_fd=dir_fd)
                    try:
                        walk(fd, parts + [name])
                    finally:
                        os.close(fd)
                    if failed and records is None:
                        return
                elif stat.S_ISLNK(st.st_mode):
                    failed = True
                elif name.lower().endswith(('.yaml', '.yml')) or (records is not None and stat.S_ISREG(st.st_mode)):
                    is_yaml = name.lower().endswith(('.yaml', '.yml'))
                    def unavailable():
                        nonlocal failed
                        if is_yaml:
                            failed = True
                        elif skipped is not None:
                            skipped.append(True)
                    if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES:
                        unavailable()
                        continue
                    # Non-YAML files have their own bounded optional safety scan; they
                    # never alter YAML selection or consume its budget.
                    if not is_yaml and record_total >= MAX_TOTAL:
                        unavailable()
                        continue
                    fd = -1
                    try:
                        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
                        actual = os.fstat(fd)
                        if not stat.S_ISREG(actual.st_mode) or actual.st_size > MAX_BYTES:
                            unavailable()
                            continue
                        with os.fdopen(fd, 'rb') as stream:
                            fd = -1
                            content = stream.read(MAX_BYTES + 1)
                        if is_yaml:
                            total += len(content)
                            if len(content) > MAX_BYTES or total > MAX_TOTAL:
                                failed = True
                                return
                        else:
                            record_total += len(content)
                            if len(content) > MAX_BYTES or record_total > MAX_TOTAL:
                                unavailable()
                                continue
                        try:
                            text = content.decode('utf-8')
                            if not is_yaml and '\x00' in text:
                                raise UnicodeError
                        except UnicodeError:
                            unavailable()
                            continue
                        if records is not None:
                            records.append(('/'.join(parts + [name]), text))
                        if not is_yaml:
                            continue
                        try:
                            roots = parse(text)
                        except (YamlError, ValueError, RecursionError):
                            failed = True
                            continue
                        if not roots:
                            failed = True
                        for document in roots:
                            if not isinstance(document, Mapping):
                                failed = True
                            else:
                                docs.append(('/'.join(parts + [name]), document))
                    except OSError:
                        unavailable()
                    finally:
                        if fd != -1:
                            os.close(fd)
        except (OSError, UnicodeError, YamlError, ValueError, RecursionError):
            failed = True

    try:
        walk(root_fd, [])
    finally:
        os.close(root_fd)
    return docs, failed


def safe_path(path):
    """Return a bounded, relative, single-line path with public-safety redaction."""
    return scrub(path[:512], None)


def compare(root, inventory_result=None):
    docs, incomplete = inventory_result if inventory_result is not None else inventory(root)
    if not docs:
        incomplete = True
    repos = {}
    for path, doc in docs:
        if value(doc, 'kind') == 'HelmRepository':
            key = (value(doc, 'metadata', 'namespace') or 'default', value(doc, 'metadata', 'name'))
            repos.setdefault(key, []).append(doc)
    pins, agents, sandboxes, runtime = [], [], [], []
    harnesses, pools = {}, {}
    for _, doc in docs:
        if value(doc, 'kind') == 'Harness' and value(doc, 'apiVersion') == 'api.kagent.dev/v1alpha3':
            key = (value(doc, 'metadata', 'namespace') or 'default', value(doc, 'metadata', 'name'))
            harnesses.setdefault(key, []).append(doc)
        if value(doc, 'kind') == 'WorkerPool' and value(doc, 'apiVersion') == 'ate.dev/v1':
            key = (value(doc, 'metadata', 'namespace') or 'default', value(doc, 'metadata', 'name'))
            pools.setdefault(key, []).append(doc)
    def pin(path, chart, version_node):
        nonlocal incomplete
        ver = version_node.text if isinstance(version_node, Scalar) else None
        if not ver or not VERSION.fullmatch(ver):
            incomplete = True; return
        pins.append((chart, ver.removeprefix('v'), path, version_node.line))
    for path, doc in docs:
        api, kind = value(doc, 'apiVersion'), value(doc, 'kind')
        if not api or not kind:
            incomplete = True; continue
        if kind == 'Agent' and api in ('kagent.dev/v1alpha1', 'kagent.dev/v1alpha2', 'api.kagent.dev/v1alpha3'):
            agents.append(api)
            if api == 'kagent.dev/v1alpha2':
                runtime.append('deployment' if value(doc, 'spec', 'type') == 'Declarative' and isinstance(node(doc, 'spec', 'declarative', 'deployment'), Mapping) else 'unknown')
            if api == 'api.kagent.dev/v1alpha3':
                ref = value(doc, 'spec', 'harnessRef', 'name')
                ns = value(doc, 'metadata', 'namespace') or 'default'
                found = harnesses.get((ns, ref), [])
                pool = value(found[0], 'spec', 'substrate', 'workerPoolRef', 'name') if len(found) == 1 else None
                runtime.append('substrate' if pool and len(pools.get((ns, pool), [])) == 1 else 'unknown')
        if kind == 'Agent' and api and (api.startswith('kagent.dev/') or api.startswith('api.kagent.dev/')) and api not in ('kagent.dev/v1alpha1', 'kagent.dev/v1alpha2', 'api.kagent.dev/v1alpha3'):
            agents.append(api)
        if kind == 'SandboxAgent':
            sandboxes.append(api)
        if not ((kind == 'HelmRelease' and api == 'helm.toolkit.fluxcd.io/v2') or
                (kind == 'Application' and api == 'argoproj.io/v1alpha1') or
                kind == 'HelmRepository') and unresolved_reference(doc):
            incomplete = True
        if kind in ('HelmChart', 'OCIRepository'):
            url = value(doc, 'spec', 'url') or ''
            if url.rstrip('/') in ('oci://' + CANONICAL + '/kagent', 'oci://' + CANONICAL + '/kagent-crds'):
                incomplete = True
        if kind == 'Kustomization':
            for chart in (node(doc, 'helmCharts'), node(doc, 'spec', 'helmCharts')):
                for entry in chart.items if isinstance(chart, Sequence) else []:
                    if value(entry, 'name') in ('kagent', 'kagent-crds'):
                        incomplete = True
        if kind == 'HelmRelease' and api == 'helm.toolkit.fluxcd.io/v2':
            release_spec = node(doc, 'spec')
            chart_node = node(doc, 'spec', 'chart')
            chart_ref = node(doc, 'spec', 'chartRef')
            if (not isinstance(release_spec, Mapping) or
                    (chart_node is not None and not isinstance(chart_node, Mapping)) or
                    (chart_ref is not None and not isinstance(chart_ref, Mapping)) or
                    (chart_node is None and chart_ref is None)):
                incomplete = True; continue
            chart_spec = node(doc, 'spec', 'chart', 'spec')
            source_ref = node(doc, 'spec', 'chart', 'spec', 'sourceRef')
            if (chart_spec is not None and not isinstance(chart_spec, Mapping)) or (source_ref is not None and not isinstance(source_ref, Mapping)):
                incomplete = True; continue
            chart = value(doc, 'spec', 'chart', 'spec', 'chart')
            ref = node(doc, 'spec', 'chartRef')
            ref_name = value(ref, 'name')
            if ref_name in ('kagent', 'kagent-crds'):
                incomplete = True
            if ref_name and any(value(other, 'kind') in ('OCIRepository', 'HelmChart') and value(other, 'metadata', 'name') == ref_name and (value(other, 'spec', 'url') or '').rstrip('/') in ('oci://' + CANONICAL + '/kagent', 'oci://' + CANONICAL + '/kagent-crds') for _, other in docs):
                incomplete = True
            if chart and chart.split('/')[-1] in ('kagent', 'kagent-crds') and chart not in ('kagent', 'kagent-crds'):
                incomplete = True
            if chart not in ('kagent', 'kagent-crds'):
                continue
            source = node(doc, 'spec', 'chart', 'spec', 'sourceRef')
            key = (value(source, 'namespace') or value(doc, 'metadata', 'namespace') or 'default', value(source, 'name'))
            matches = repos.get(key, [])
            if len(matches) != 1:
                incomplete = True; continue
            repo = matches[0]; url = value(repo, 'spec', 'url')
            if url and url != 'oci://' + CANONICAL:
                normalized = normalized_source(url)
                if normalized == CANONICAL:
                    incomplete = True
                continue
            if url != 'oci://' + CANONICAL or value(source, 'kind') != 'HelmRepository' or value(repo, 'apiVersion') != 'source.toolkit.fluxcd.io/v1' or value(repo, 'spec', 'type') != 'oci':
                incomplete = True; continue
            pin(path, chart, node(doc, 'spec', 'chart', 'spec', 'version'))
        if kind == 'Application' and api == 'argoproj.io/v1alpha1':
            sources = node(doc, 'spec', 'sources')
            single_source = node(doc, 'spec', 'source')
            if single_source is not None and not isinstance(single_source, Mapping):
                incomplete = True
            if sources is not None and not isinstance(sources, Sequence):
                incomplete = True
            if isinstance(sources, Sequence) and sources.items:
                items = sources.items
            else:
                items = [single_source]
            for source in items:
                if not isinstance(source, Mapping):
                    incomplete = True; continue
                chart, url, pathval = value(source, 'chart'), value(source, 'repoURL'), value(source, 'path')
                if pathval and pathval.rstrip('/').split('/')[-1] in ('kagent', 'kagent-crds'):
                    incomplete = True
                normalized_url = normalized_source(url)
                if normalized_url in (CANONICAL + '/kagent', CANONICAL + '/kagent-crds'):
                    incomplete = True
                if chart in ('kagent', 'kagent-crds') and normalized_url == CANONICAL and url != CANONICAL:
                    incomplete = True
                if chart not in ('kagent', 'kagent-crds'):
                    continue
                if not url:
                    incomplete = True; continue
                if url != CANONICAL:
                    continue
                pin(path, chart, node(source, 'targetRevision'))
    versions = {p[1] for p in pins}
    controller = [p for p in pins if p[0] == 'kagent']
    ver = controller[0][1] if controller else None
    diagnostic = None
    if incomplete: diagnostic = 'input-incomplete'
    elif len(versions) > 1: diagnostic = 'pin-conflict'
    elif not controller: diagnostic = 'missing-pin'
    elif ver not in ('0.9.0', '1.0.1'): diagnostic = 'unsupported-version'
    elif any((ver == '0.9.0' and a not in ('kagent.dev/v1alpha1', 'kagent.dev/v1alpha2')) or (ver == '1.0.1' and a != 'api.kagent.dev/v1alpha3') for a in agents): diagnostic = 'api-conflict'
    elif ver == '0.9.0' and 'kagent.dev/v1alpha1' in agents: diagnostic = 'input-incomplete'
    elif not agents or sandboxes or ('deployment' if ver == '0.9.0' else 'substrate') not in runtime or 'unknown' in runtime: diagnostic = 'runtime-unknown'
    evidence = [{'path': safe_path(p[2]), 'line': p[3]} for p in sorted(pins, key=lambda p: (p[2], p[3]))]
    return {'status': 'incomplete' if diagnostic else 'selected', 'profile': None if diagnostic else ('kagent-0.9' if ver == '0.9.0' else 'kagent-1.0'), 'version': ver if ver in ('0.9.0', '1.0.1') and diagnostic != 'pin-conflict' else None, 'evidence': evidence, 'diagnostics': [diagnostic] if diagnostic else []}


def main():
    if len(sys.argv) != 2:
        print('usage: compare.py TARGET', file=sys.stderr); return 2
    try:
        result = compare(sys.argv[1])
        print(json.dumps(result, sort_keys=True))
        return 0 if result['status'] == 'selected' else 2
    except Exception:
        print(json.dumps({'status': 'incomplete', 'profile': None, 'version': None,
                          'evidence': [], 'diagnostics': ['input-incomplete']}, sort_keys=True))
        return 2


if __name__ == '__main__':
    sys.exit(main())
