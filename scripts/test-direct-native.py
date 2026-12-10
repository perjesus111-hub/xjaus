#!/usr/bin/env python3
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('native', Path(__file__).with_name('direct-native.py'))
native = importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)

class NativeReadbackTests(unittest.TestCase):
    def test_readback_rejects_extra_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp)/'expected', Path(tmp)/'actual'
            a.mkdir(); b.mkdir()
            (a/'payload').write_bytes(b'payload')
            (b/'payload').write_bytes(b'payload')
            native.verify_tree(a, b)
            (b/'extra').write_bytes(b'extra')
            with self.assertRaisesRegex(ValueError, 'readback mismatch'):
                native.verify_tree(a, b)

    def test_readback_rejects_executable_mode_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp)/'expected', Path(tmp)/'actual'
            a.mkdir(); b.mkdir()
            for tree in (a,b):
                (tree/'payload').write_bytes(b'payload')
                (tree/'payload').chmod(0o644)
            (b/'payload').chmod(0o755)
            with self.assertRaisesRegex(ValueError, 'readback mismatch'):
                native.verify_tree(a, b)

if __name__ == '__main__':
    unittest.main()
