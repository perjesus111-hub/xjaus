"""Real-cache integration; uses private scratch and never executes staged data."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT.parent / 'evidence/closure/deps/npm-cache/_cacache'
CLI = ROOT / 'scripts/offline-stage.py'


class Offline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.stage = self.d / 'isolated-stage'
        self.man = self.d / 'receipt.json'
        self.lock = ROOT / 'package-lock.json'
        self.cache = CACHE
        poison = self.d / 'npm'
        poison.write_text('#!/bin/sh\ntouch "' + str(self.d / 'called') + '"\nexit 99\n')
        poison.chmod(0o700)
        self.env = {'PATH': str(self.d), 'LC_ALL': 'C'}

    def cmd(self, mode, *args):
        p = subprocess.run([sys.executable, '-I', CLI, mode, self.lock, self.cache, self.stage, *args], env=self.env, capture_output=True)
        self.assertFalse((self.d / 'called').exists())
        return p

    def produce(self):
        p = self.cmd('stage')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.man.write_bytes(p.stdout)
        return hashlib.sha256(p.stdout).hexdigest()

    def check_reject(self, p, msg):
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn(msg, p.stderr.decode())
        self.assertEqual(p.stdout, b'')

    def test_real_roundtrip_and_drift(self):
        digest = self.produce()
        receipt = json.loads(self.man.read_bytes())
        self.assertEqual(len(receipt['packages']), 2)
        self.assertEqual(len(receipt['edges']), 3)
        p = self.cmd('dry-run', self.man, digest)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(len(json.loads(p.stdout)['nodeModules']), 2)
        (self.stage / 'unexpected').write_text('benign out-of-plan file')
        self.check_reject(self.cmd('dry-run', self.man, digest), 'stage path/type set')

    def test_missing_and_tampered_cache(self):
        self.cache = self.d / 'cache'
        self.cache.mkdir()
        self.check_reject(self.cmd('stage'), 'No such file')
        source = CACHE / 'content-v2/sha512/a5/59'
        dest = self.cache / 'content-v2/sha512/a5/59'
        shutil.copytree(source, dest)
        for p in dest.iterdir():
            p.write_bytes(b'not the cached SRI')
        self.check_reject(self.cmd('stage'), 'SRI mismatch')
        self.assertFalse(self.stage.exists())

    def test_lock_and_manifest_tamper(self):
        digest = self.produce()
        raw = self.man.read_bytes()
        self.man.write_bytes(raw + b'\n')
        self.check_reject(self.cmd('dry-run', self.man, digest), 'manifest digest mismatch')
        self.check_reject(self.cmd('dry-run', self.man, hashlib.sha256(raw+b'\n').hexdigest()), 'manifest differs')
        altered = self.d / 'lock.json'
        altered.write_bytes(self.lock.read_bytes() + b'\n')
        self.lock = altered
        self.check_reject(self.cmd('stage'), 'lock digest mismatch')

    def test_noncanonical_stage_symlink(self):
        digest = self.produce()
        pkg = self.stage / 'node_modules/@tauri-apps/api'
        outside = self.d / 'api'
        pkg.rename(outside)
        pkg.symlink_to(outside, target_is_directory=True)
        self.check_reject(self.cmd('dry-run', self.man, digest), 'stage path/type set')

    def test_legacy_dot_duplicate_never_becomes_staging_policy(self):
        import runpy
        helpers = runpy.run_path(str(CLI))
        lock = json.loads(self.lock.read_bytes())
        for name in ('agent-base', 'http-proxy-agent', 'https-proxy-agent'):
            sri = lock['packages']['node_modules/' + name]['integrity']
            raw = helpers['blob'](CACHE, sri)
            with self.assertRaisesRegex(ValueError, 'noncanonical archive path'):
                list(helpers['members'](raw))

    def test_exact_duplicate_canonical_archive(self):
        import io
        import runpy
        import tarfile
        helpers = runpy.run_path(str(CLI))
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode='w:gz') as archive:
            for _ in range(2):
                data = tarfile.TarInfo('package/ordinary.txt')
                data.size = 1
                archive.addfile(data, io.BytesIO(b'x'))
        with self.assertRaisesRegex(ValueError, 'duplicate archive path'):
            list(helpers['members'](out.getvalue()))

    def test_payload_and_unsupported_mode(self):
        digest = self.produce()
        payload = self.stage / 'node_modules/@tauri-apps/api/package.json'
        payload.write_bytes(payload.read_bytes() + b'\n')
        self.check_reject(self.cmd('dry-run', self.man, digest), 'stage payload mismatch')
        self.check_reject(self.cmd('package'), 'invalid choice')


if __name__ == '__main__':
    unittest.main()
