#!/usr/bin/python3
"""Frozen Linux app-dependency staging and a read-only builder collector dry-run."""
import argparse
import base64
from contextlib import ExitStack
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import sys
import tarfile

LOCK = '0f517b6f7fb76ca2b24d8fefb43659239fbd58874cd2a3f6cb0fde957215c965'
TARGET = 'linux/x64/glibc'
NAMES = {'@tauri-apps/api': '2.12.4', '@tauri-apps/plugin-opener': '2.7.2'}
LIMIT = 16 << 20
LIFECYCLE = {'preinstall', 'install', 'postinstall', 'prepublish', 'preprepare', 'prepare', 'postprepare', 'dependencies', 'prepublishOnly', 'prepack', 'postpack'}
FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path, limit=LIMIT):
    require('..' not in path.parts, 'parent traversal in input path')
    path = path.absolute()
    with ExitStack() as stack:
        def acquire(part, flags, parent=None):
            fd = os.open(part, flags, dir_fd=parent)
            stack.callback(os.close, fd)
            return fd
        fd = acquire('/', FLAGS | os.O_DIRECTORY)
        for part in path.parts[1:-1]:
            fd = acquire(part, FLAGS | os.O_DIRECTORY, fd)
        fd = acquire(path.name, FLAGS | os.O_NONBLOCK, fd)
        s = os.fstat(fd)
        require(stat.S_ISREG(s.st_mode) and s.st_size <= limit, f'not a bounded regular file: {path}')
        with os.fdopen(os.dup(fd), 'rb') as stream:
            raw = stream.read(limit + 1)
        require(len(raw) == s.st_size, f'input size changed: {path}')
        return raw


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def blob(cache, sri):
    require(re.fullmatch(r'sha512-[A-Za-z0-9+/]{86}==', sri), 'unsupported SRI')
    expected = base64.b64decode(sri[7:], validate=True)
    require(base64.b64encode(expected).decode() == sri[7:], 'noncanonical SRI')
    h = expected.hex()
    raw = read(cache / 'content-v2/sha512' / h[:2] / h[2:4] / h[4:])
    require(hashlib.sha512(raw).digest() == expected, f'SRI mismatch: {sri}')
    return raw


def members(raw, strict=True):
    """Read ordered records; strict staging rejects even byte-identical duplicates."""
    seen = set()
    prefix = None
    total = 0
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        for i, member in enumerate(archive, 1):
            size_limit = LIMIT if strict else 128 << 20
            require(i <= 20000 and 0 <= member.size <= size_limit, 'archive entry limit')
            total += member.size
            require(total <= (128 if strict else 512) * (1 << 20), 'archive expansion limit')
            parts = member.name.split('/')
            require(all(p and p != '..' and '\\' not in p and not any(ord(c) < 32 for c in p) for p in parts), 'unsafe archive path')
            require(parts[0] != '.', 'unsafe archive prefix')
            prefix = prefix or parts[0]
            require(parts[0] == prefix and (not strict or prefix == 'package'), 'unexpected archive prefix')
            require(member.type in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE) and not member.issparse(), 'unsupported archive record')
            require(not member.isdir() or member.size == 0, 'directory with payload')
            if strict:
                require('.' not in parts, 'noncanonical archive path')
            rel = '/'.join(x for x in parts[1:] if x != '.')
            require(rel or member.isdir(), 'missing archive relative path')
            if strict:
                require(rel not in seen, f'duplicate archive path: {rel}')
            seen.add(rel)
            data = None
            if member.isfile():
                reader = archive.extractfile(member)
                if reader is None:
                    raise ValueError('missing archive file body')
                with reader:
                    data = reader.read()
            yield i, member.name, rel, member.mode, data


def inputs(lock, cache):
    require(sys.platform == 'linux' and platform.machine() == 'x86_64' and (os.confstr('CS_GNU_LIBC_VERSION') or '').startswith('glibc '), 'unsupported execution host')
    raw = read(lock)
    require(digest(raw) == LOCK, 'lock digest mismatch')
    data = json.loads(raw)
    require(data['lockfileVersion'] == 3, 'lockfile version')
    nodes = data['packages']
    receipts, files, edges = {}, {}, []
    for src in ('', *sorted(NAMES)):
        loc = f'node_modules/{src}' if src else ''
        row = nodes[loc]
        require(not any(row.get(k) for k in ('link', 'inBundle', 'hasInstallScript', 'optionalDependencies', 'peerDependencies', 'os', 'cpu', 'libc', 'bin')), f'unsupported graph semantics: {loc}')
        deps = row.get('dependencies', {})
        for name, spec in sorted(deps.items()):
            require(name in NAMES and (not src or f'{loc}/node_modules/{name}' not in nodes), 'unsupported placement')
            edges.append({'from': loc, 'to': f'node_modules/{name}', 'spec': spec})
        if not src:
            require(deps.keys() == NAMES.keys(), 'unexpected production roots')
            continue
        require(row['version'] == NAMES[src] and not row.get('dev'), f'unexpected identity: {src}')
        compressed = blob(cache, row['integrity'])
        pkg = {}
        declared_dirs = set()
        for _, _, rel, mode, content in members(compressed):
            require(not mode & 0o7000, 'privileged archive mode')
            require(rel.split('/')[0] not in ('node_modules', '.bin') and rel != 'binding.gyp', 'unsupported package path')
            if content is not None:
                pkg[rel] = content
            elif rel:
                declared_dirs.add(rel)
        inferred_dirs = {p.as_posix() for f in pkg for p in Path(f).parents if p != Path('.')}
        require(not inferred_dirs.intersection(pkg) and declared_dirs <= inferred_dirs, 'unsupported file/dir archive layout')
        manifest = json.loads(pkg['package.json'])
        require((manifest['name'], manifest['version']) == (src, row['version']), f'package metadata identity mismatch: {src}')
        require(manifest.get('dependencies', {}) == deps and not any(manifest.get(k) for k in ('optionalDependencies', 'peerDependencies', 'os', 'cpu', 'libc', 'bin', 'gypfile', 'bundledDependencies', 'bundleDependencies')), 'archive dependency metadata mismatch')
        require(not LIFECYCLE.intersection(manifest.get('scripts', {})), f'unexpected lifecycle: {src}')
        files.update({f'{loc}/{p}': b for p, b in pkg.items()})
        receipts[loc] = {'name': src, 'version': row['version'], 'sri': row['integrity'], 'archive_sha256': digest(compressed), 'scripts_not_run': sorted(manifest.get('scripts', {}))}
    require(len(edges) == 3, 'unexpected production edge count')
    dirs = {p.as_posix() for f in files for p in Path(f).parents if p != Path('.')}
    result = {'schema': 'xjaus-offline-app-stage-v1', 'target': TARGET, 'lock_sha256': LOCK, 'edges': edges,
              'packages': receipts, 'directories': sorted(dirs), 'files': {f: digest(b) for f, b in sorted(files.items())}}
    return result, files


def verify(stage, receipt):
    require(stage.is_dir() and not stage.is_symlink(), 'stage path/type set mismatch')
    actual = {}
    for parent, dirs, files in os.walk(stage, followlinks=False, onerror=lambda e: (_ for _ in ()).throw(e)):
        for name in dirs + files:
            path = Path(parent) / name
            actual[path.relative_to(stage).as_posix()] = stat.S_IFMT(path.lstat().st_mode)
    expected = {p: stat.S_IFDIR for p in receipt['directories']} | {p: stat.S_IFREG for p in receipt['files']}
    require(actual == expected, 'stage path/type set mismatch')
    require(all(digest(read(stage / p)) == h and (stage / p).stat().st_mode & 0o7777 == 0o600 for p, h in receipt['files'].items()), 'stage payload mismatch')
    require(all((stage / p).stat().st_mode & 0o7777 == 0o700 for p in ['', *receipt['directories']]), 'stage directory mode mismatch')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=('stage', 'dry-run'))
    for x in ('lock', 'cache', 'stage'):
        p.add_argument(x, type=Path)
    p.add_argument('manifest', nargs='?', type=Path)
    p.add_argument('anchor', nargs='?')
    a = p.parse_args()
    require(os.getuid() == os.geteuid() != 0, 'unprivileged user required')
    require(a.stage.is_absolute() and a.stage.resolve() == a.stage and a.stage.name.startswith('isolated-'), 'expected an isolated absolute stage path')
    parent = a.stage.parent.stat()
    require(parent.st_uid == os.geteuid() and parent.st_mode & 0o7777 == 0o700, 'stage parent must be a private owned directory')
    receipt, payload = inputs(a.lock, a.cache)
    canonical = encode(receipt)
    if a.mode == 'stage':
        require(a.manifest is None and a.anchor is None, 'unexpected stage arguments')
        os.umask(0o077)
        a.stage.mkdir(mode=0o700)
        try:
            for path in receipt['directories']:
                (a.stage / path).mkdir(mode=0o700)
            for path, data in payload.items():
                with (a.stage / path).open('xb') as out:
                    out.write(data)
            verify(a.stage, receipt)
        except BaseException:
            shutil.rmtree(a.stage)
            raise
        sys.stdout.buffer.write(canonical)
    else:
        require(a.manifest is not None and a.anchor is not None, 'manifest and SHA-256 required')
        raw = read(a.manifest)
        require(digest(raw) == a.anchor, 'manifest digest mismatch')
        require(raw == canonical, 'manifest differs from SRI-derived receipt')
        verify(a.stage, receipt)
        plan = [{'name': meta['name'], 'version': meta['version'], 'dir': str(a.stage / path), 'dependencies': []} for path, meta in sorted(receipt['packages'].items())]
        sys.stdout.buffer.write(encode({'mode': 'dry-run-only', 'manifest_sha256': a.anchor, 'nodeModules': plan}))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, tarfile.TarError) as e:
        print(e, file=sys.stderr)
        sys.exit(2)
