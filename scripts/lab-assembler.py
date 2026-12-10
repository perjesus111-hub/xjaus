#!/usr/bin/python3
"""Private inspection ZIP writer, not an npm installer or app packager."""
import argparse
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import stat
import sys
import tarfile
import zipfile

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('sealed', Path(__file__).with_name('sealed-consumer.py'))
if spec is None or spec.loader is None:
    raise RuntimeError('sealed consumer loader unavailable')
sealed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sealed)
read, digest, encode, require = (sealed.stage.read, sealed.stage.digest, sealed.stage.encode, sealed.require)
FIXTURE = 'ae26c512d97617e729f2cc330f0e38bcc65d7461396207bb6cc7d4d4997a2af1'
REG = stat.S_IFREG | 0o600
DIR = stat.S_IFDIR | 0o700
LINK = stat.S_IFLNK | 0o777


def production(a):
    require(a.stage.name == 'lab-payload.tree', 'expected sealed tree name')
    receipt, snapshot = sealed.verified_snapshot(a)
    return {'scope': 'frozen-production', 'lock_sha256': receipt['lock_sha256'],
            'stage_receipt_sha256': a.anchor, 'packages': receipt['packages'], 'edges': receipt['edges'],
            'lifecycle': [], 'bin_links': []}, (
        {p + '/': (DIR, b'') for p in receipt['directories']} |
        {p: (REG, b) for p, b in snapshot.items()})


def fixture(a):
    raw = read(a.recipe)
    require(digest(raw) == FIXTURE, 'fixture recipe is not allowlisted')
    manifest = json.loads(raw)
    # Trusted in-process implementation of the only allowed operation. The
    # postinstall token is not a command line and is never interpreted as one.
    seed = manifest.pop('seed').encode('ascii')
    pkg = 'node_modules/lab-fixture/'
    source, output = pkg + 'seed.txt', pkg + 'generated.txt'
    link, target = 'node_modules/.bin/lab-fixture', '../lab-fixture/seed.txt'
    return {'scope': 'inert-fixture', 'recipe_sha256': FIXTURE,
            'lifecycle': [{'event': 'postinstall', 'operation': 'LAB_COPY_SEED_V1',
                           'source': source, 'output': output, 'sha256': digest(seed)}],
            'bin_links': [{'path': link, 'target': target, 'resolved': source}]}, {
        'node_modules/': (DIR, b''), 'node_modules/.bin/': (DIR, b''), pkg: (DIR, b''),
        pkg + 'package.json': (REG, encode(manifest)), source: (REG, seed),
        output: (REG, seed), link: (LINK, target.encode('ascii'))}


def archive(scope, entries):
    receipt = {'schema': 'private-lab-inspection-zip-v1', **scope,
               'entries': {p: {'mode': mode, 'sha256': digest(body), 'bytes': len(body)}
                           for p, (mode, body) in entries.items()}}
    entries = entries | {'LAB-RECEIPT.json': (REG, encode(receipt))}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', allowZip64=False) as z:
        for path, (mode, body) in sorted(entries.items()):
            info = zipfile.ZipInfo(path, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (mode << 16) | (0x10 if stat.S_ISDIR(mode) else 0)
            z.writestr(info, body)
    return receipt, buf.getvalue()


def publish(dest, blob):
    require(dest.is_absolute() and dest.resolve() == dest and dest.name == 'lab-inspection.zip', 'expected canonical absolute path to lab-inspection.zip')
    parent = dest.parent.stat()
    require(parent.st_uid == os.geteuid() and stat.S_IMODE(parent.st_mode) == 0o700, 'output parent must be private and owned')
    os.umask(0o077)
    with dest.open('xb') as out:
        try:
            out.write(blob)
            out.flush()
            require(read(dest) == blob, 'archive write readback mismatch')
        except BaseException:
            dest.unlink()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    prod = modes.add_parser('production')
    for name in ('lock', 'cache', 'stage', 'receipt'):
        prod.add_argument(name, type=Path)
    prod.add_argument('anchor')
    prod.add_argument('output', type=Path)
    inert = modes.add_parser('fixture')
    inert.add_argument('recipe', type=Path)
    inert.add_argument('output', type=Path)
    modes.add_parser('probe-isolation')
    a = parser.parse_args()
    isolation = sealed.seal()
    if a.mode == 'probe-isolation':
        # Positive controls on the actual worker; impossible exec even unsealed.
        sealed.blocked(lambda: os.execve('/dev/null/npm', ['npm', 'list'], {}), 'exec')
        sealed.blocked(lambda: socket.socket().close(), 'socket')
        def fork():
            pid = os.fork()
            if pid == 0:
                os._exit(0)
            os.waitpid(pid, 0)
        sealed.blocked(fork, 'fork')
        print('exec=EPERM socket=EPERM fork=EPERM')
        return
    receipt, blob = archive(*(production(a) if a.mode == 'production' else fixture(a)))
    publish(a.output, blob)
    sys.stdout.buffer.write(encode({'archive_sha256': digest(blob), 'archive_bytes': len(blob),
                                    'isolation': isolation, 'receipt': receipt}))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, tarfile.TarError, zipfile.LargeZipFile) as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
