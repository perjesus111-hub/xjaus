#!/usr/bin/env python3
"""Small, dependency-free contract tests for the direct build entrypoint."""
import pathlib
import subprocess
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).with_name('direct-build.py')

class DirectBuildTests(unittest.TestCase):
    def test_help_documents_pinned_inputs(self):
        result = subprocess.run(['python3', str(SCRIPT), '--help'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for option in ('--source-sha', '--lock-sha256', '--cache', '--output'):
            self.assertIn(option, result.stdout)

    def test_wrong_source_pin_fails_before_output_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / 'output'
            result = subprocess.run(['python3', str(SCRIPT), '--source', str(SCRIPT.parent.parent),
                '--source-sha', '0' * 40, '--lock-sha256', '0' * 64,
                '--cache', tmp, '--output', str(out)], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('source SHA mismatch', result.stderr)
            self.assertFalse(out.exists())

if __name__ == '__main__':
    unittest.main()
