#!/usr/bin/python3
"""Black-box and inert-byte boundary tests for the sealed staging consumer."""
import errno
import importlib.util
import os
import socket
from pathlib import Path
import subprocess
import sys
import unittest

ENTRY = Path(__file__).with_name('sealed-consumer.py')


class Boundary(unittest.TestCase):
    def test_kernel_refuses_npm_fallback(self):
        with self.assertRaises(OSError) as control:
            os.execve('/dev/null/npm', ['npm', 'list'], {})
        self.assertEqual(control.exception.errno, errno.ENOTDIR)
        run = subprocess.run([sys.executable, '-I', ENTRY, 'probe-npm'], capture_output=True)
        self.assertEqual((run.returncode, run.stdout, run.stderr),
                         (2, b'', b'forbidden npm fallback: execve blocked (EPERM)\n'))

    def test_kernel_refuses_child_and_network(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM):
            pass  # no connection; prove socket creation is normally available
        pid = os.fork()
        if pid == 0:
            os._exit(0)
        self.assertEqual(os.waitpid(pid, 0), (pid, 0))
        run = subprocess.run([sys.executable, '-I', ENTRY, 'probe-isolation'], capture_output=True)
        self.assertEqual((run.returncode, run.stderr), (0, b''))
        self.assertEqual(run.stdout, b'fork=EPERM socket=EPERM\n')

    def test_inert_file_and_hook_boundaries(self):
        spec = importlib.util.spec_from_file_location('consumer', ENTRY)
        consumer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(consumer)
        def policy(metadata, *paths):
            files = {'package.json': consumer.stage.encode(metadata)}
            files.update({p: b'// benign fixture, never interpreted\n' for p in paths})
            consumer.package_policy(files)
        policy({'scripts': {'test': 'true'}}, 'install.js')
        for metadata, paths, message in [
                ({'scripts': {'postinstall': 'true'}}, (), 'lifecycle'),
                ({'scripts': {'prepare': ''}}, (), 'lifecycle'),
                ({'bin': {'fixture': 'install.js'}}, ('install.js',), 'bin'),
                ({'directories': {'bin': 'tools'}}, ('tools/example',), 'bin'),
                ({}, ('node_modules/.bin/fixture',), 'bin link'),
                ({}, ('binding.gyp',), 'rebuild'),
                ({}, ('build/fixture.node',), 'rebuild'),
                ({'gypfile': True}, (), 'rebuild')]:
            with self.subTest(metadata=metadata, paths=paths), self.assertRaisesRegex(ValueError, message):
                policy(metadata, *paths)


if __name__ == '__main__':
    unittest.main()
