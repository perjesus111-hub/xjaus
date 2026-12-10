#!/usr/bin/env python3
"""Direct offline build from an immutable Git archive; never runs npm."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--source-sha', required=True)
    p.add_argument('--lock-sha256', required=True)
    p.add_argument('--cache', type=Path, action='append', required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--node', default='node')
    p.add_argument('--cargo-home', type=Path)
    p.add_argument('--stage-only', action='store_true', help='Dependency staging smoke only; not a build or acceptance receipt')
    a = p.parse_args()
    source = a.source.resolve()
    head = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    if head != a.source_sha:
        raise ValueError('source SHA mismatch')
    archive = subprocess.check_output(['git', '-C', str(source), 'archive', head])
    with tarfile.open(fileobj=io.BytesIO(archive)) as t:
        lock = t.extractfile('package-lock.json').read()
        if hashlib.sha256(lock).hexdigest() != a.lock_sha256:
            raise ValueError('lock digest mismatch')
        out = a.output.resolve()
        if out == source or source in out.parents:
            raise ValueError('output must be outside source')
        out.mkdir(mode=0o700)
        src = out / 'source'
        src.mkdir()
        t.extractall(src, filter='data')
    scripts = Path(__file__).resolve().parent
    env = dict(os.environ, NODE_PATH='', LC_ALL='C')
    commands = []

    def run(args, network=False):
        args = [str(x) for x in args]
        command = (['unshare', '-Urn', '--'] if network else []) + args
        commands.append(command)
        with (out / 'commands.json').open('w') as f:
            json.dump(commands, f, indent=2)
        subprocess.run(command, cwd=src, env=env, check=True)

    cache_args = [v for c in a.cache for v in ('--cache', str(c.resolve()))]
    for mode in ('frontend', 'gate'):
        run(['python3', scripts/'direct-stage.py', mode, '--source', src,
             '--output', out, '--lock-sha256', a.lock_sha256, *cache_args])
    receipt = {'schema': 1, 'sourceSha': head, 'sourceArchiveSha256': hashlib.sha256(archive).hexdigest(),
               'lockSha256': a.lock_sha256, 'status': 'staging-only', 'artifacts': {}}
    if not a.stage_only:
        if not a.cargo_home:
            raise ValueError('--cargo-home required for full offline build')
        node = a.node
        run([node, src/'node_modules/typescript/bin/tsc'], True)
        run([node, src/'node_modules/vite/bin/vite.js', 'build'], True)
        (src/'dist/login.html').write_bytes((src/'public/login.html').read_bytes())
        run([node, src/'node_modules/vitest/vitest.mjs', 'run'], True)
        env['NODE_PATH'] = str(out/'gate-tree/node_modules')
        manifest = json.loads((src/'package.json').read_text())
        # Preserve the source's complete Node test gate, without npm or shell evaluation.
        node_gate = manifest['scripts']['test'].split(' && ')
        if len(node_gate) != 2 or not node_gate[1].startswith('node --test '):
            raise ValueError('unrecognized source test gate')
        run([node, *node_gate[1].split()[1:]], True)
        run([node, scripts/'direct-pack.cjs', src, out], True)
        env.update(CARGO_HOME=str(a.cargo_home.resolve()), CARGO_TARGET_DIR=str(out/'rust-target'))
        run(['cargo', 'build', '--offline', '--locked', '--release', '--manifest-path',
             src/'backend-linux/Cargo.toml', '--bin', 'xjaus_backend'], True)
        backend = out/'xjaus_backend'
        backend.write_bytes((out/'rust-target/release/xjaus_backend').read_bytes())
        backend.chmod(0o755)
        receipt['status'] = 'built-and-tests-passed'
        receipt['artifacts'] = {name: sha(out/name) for name in ('app.asar', 'xjaus_backend')}
    receipt['recipeSha256'] = {name: sha(scripts/name) for name in
        ('direct-build.py', 'direct-stage.py', 'direct-pack.cjs', 'offline-stage.py', 'builder-admission.py')}
    (out/'provenance.json').write_text(json.dumps(receipt, indent=2)+'\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
