#!/usr/bin/python3
"""Read-only inventory; duplicate records are evidence, never extraction policy."""
import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import runpy
import stat
import sys

s = runpy.run_path(str(Path(__file__).with_name('offline-stage.py')))
read, digest, require, blob, members, encode, LOCK = (s[k] for k in ('read', 'digest', 'require', 'blob', 'members', 'encode', 'LOCK'))
LIMIT = 128 << 20


def package_dirs(nm):
    require(nm.is_dir() and not nm.is_symlink(), f'unexpected module directory: {nm}')
    for p in sorted(nm.iterdir()):
        if p.name in {'.package-lock.json', '.bin', '.vite', '.vite-temp'}:
            continue
        if p.name.startswith('@'):
            require(p.is_dir() and not p.is_symlink(), f'unexpected scope: {p}')
            yield from sorted(p.iterdir())
        else:
            yield p


def placements(tree):
    def visit(nm):
        for p in package_dirs(nm):
            require(p.is_dir() and not p.is_symlink(), f'unexpected module: {p}')
            yield p.relative_to(tree).as_posix()
            child = p / 'node_modules'
            if child.exists() or child.is_symlink():
                yield from visit(child)
    return set(visit(tree / 'node_modules'))


def installed(pkg):
    records = {}
    for parent, dirs, files in os.walk(pkg, followlinks=False, onerror=lambda e: (_ for _ in ()).throw(e)):
        if Path(parent) == pkg and 'node_modules' in dirs:
            dirs.remove('node_modules')
        for name in dirs + files:
            p = Path(parent) / name
            mode = p.lstat().st_mode
            rel = p.relative_to(pkg).as_posix()
            if stat.S_ISREG(mode):
                records[rel] = digest(read(p, LIMIT))
            elif not stat.S_ISDIR(mode):
                records[rel] = f'unsupported:{stat.S_IFMT(mode)}'
    return records


def host(m):
    for key, item in {'os': 'linux', 'cpu': 'x64', 'libc': 'glibc'}.items():
        rules = m.get(key, [])
        pos = {r for r in rules if not r.startswith('!')}
        if ('!' + item) in rules or '!any' in rules or (pos and item not in pos and 'any' not in pos):
            return False
    return True


def extras(expected, actual):
    return {'added': {p: actual[p] for p in sorted(actual.keys() - expected.keys())},
            'missing': {p: expected[p] for p in sorted(expected.keys() - actual.keys())},
            'changed': {p: {'archive': expected[p], 'installed': actual[p]} for p in sorted(expected.keys() & actual.keys()) if expected[p] != actual[p]}}


def inventory(lock, cache, trees):
    raw = read(lock)
    require(digest(raw) == LOCK, 'lock digest mismatch')
    nodes = json.loads(raw)['packages']
    selected = {p for p, m in nodes.items() if p and host(m)}
    require(len(nodes) == 365 and len(selected) == 329, 'unexpected lock placement counts')
    hiddens = []
    for tree in trees:
        require(placements(tree) == selected, f'placement set mismatch: {tree}')
        hidden = read(tree / 'node_modules/.package-lock.json')
        hidden_rows = json.loads(hidden)['packages']
        require(set(hidden_rows) == selected, f'hidden lock placement set mismatch: {tree}')
        hiddens.append((digest(hidden), hidden_rows))
    result = {'lock_sha256': LOCK, 'trees': [str(x) for x in trees], 'hidden_lock_sha256': [x[0] for x in hiddens],
              'excluded': sorted(nodes.keys() - selected - {''}), 'rows': {}}
    for p in sorted(selected):
        meta = nodes[p]
        raw = blob(cache, meta['integrity'])
        records = defaultdict(list)
        for i, original, rel, mode, data in members(raw, strict=False):
            records[rel].append({'index': i, 'raw': original, 'mode': oct(mode), 'size': len(data) if data is not None else None,
                                 'sha256': digest(data) if data is not None else None})
        duplicates = {k: v for k, v in records.items() if len(v) > 1}
        # Comparison of unique paths stays independent of all ambiguous records.
        expected = {k: v[0]['sha256'] for k, v in records.items() if len(v) == 1 and v[0]['sha256'] is not None}
        row = {'version': meta['version'], 'sri': meta['integrity'], 'archive_sha256': digest(raw), 'resolved': meta['resolved'],
               'install_script_flag': meta.get('hasInstallScript', False), 'duplicate_members': duplicates, 'observations': []}
        for tree, (_, hidden) in zip(trees, hiddens):
            pkg = tree / p
            m = json.loads(read(pkg / 'package.json'))
            all_regular = installed(pkg)
            obs = extras(expected, {k: v for k, v in all_regular.items() if k not in duplicates})
            obs.update({'name': m['name'], 'version': m['version'], 'identity_matches': (m['name'], m['version']) == (p.split('node_modules/')[-1], meta['version']),
                        'hidden_matches': all(hidden[p].get(k) == meta.get(k) for k in ('version', 'integrity', 'resolved')),
                        'installed_count': len(all_regular), 'unique_archive_file_count': len(expected),
                        'duplicate_path_installed_sha256': {k: all_regular.get(k) for k in duplicates}})
            if p == 'node_modules/electron-winstaller':
                obs['7z_reference_matches'] = {k: [ref for ref in sorted(expected) if ref.startswith('vendor/7z-') and expected[ref] == sha] for k, sha in obs['added'].items()}
                obs['observed_install_command'] = m['scripts']['install']
                row['archive_install_script_sha256'] = expected['script/select-7z-arch.js']
            row['observations'].append(obs)
        result['rows'][p] = row
    return result


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('lock', type=Path)
    ap.add_argument('cache', type=Path)
    ap.add_argument('tree', type=Path, nargs='+')
    a = ap.parse_args()
    try:
        sys.stdout.buffer.write(encode(inventory(a.lock, a.cache, a.tree)))
    except (ValueError, KeyError, OSError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
