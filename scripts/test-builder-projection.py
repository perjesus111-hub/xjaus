import base64
import gzip
import io
import os
from pathlib import Path
import runpy
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
A = runpy.run_path(str(ROOT / 'scripts/builder-admission.py'))


def archive(*entries):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode='w', format=tarfile.USTAR_FORMAT) as tar:
        for path, kind, body in entries:
            m = tarfile.TarInfo(path)
            m.type = kind
            m.size = len(body)
            tar.addfile(m, io.BytesIO(body))
    return out.getvalue()


class Projection(unittest.TestCase):
    def test_single_root(self):
        raw = archive(('some root/', b'5', b''), ('some root/d/f', b'0', b'bytes'))
        self.assertEqual(A['_project'](gzip.compress(raw), 'some root'),
                         [('', 0o644, None), ('d/f', 0o644, b'bytes')])

    def test_reject_layout(self):
        base = ('x/f', b'0', b'1')
        for entry, reason in [
            (('other/f', b'0', b''), 'root'), (('x', b'0', b''), 'root'),
            (('x/f', b'0', b'1'), 'duplicate'), (('x/f/g', b'0', b''), 'collision'),
            (('x/../f', b'0', b''), 'path'), (('x/./g', b'0', b''), 'path'),
            (('x//g', b'0', b''), 'path'), (('x/a\\b', b'0', b''), 'path'),
            (('x/node_modules/f', b'0', b''), 'path'), (('x/z', b'2', b''), 'record'),
            (('x/z', b'1', b''), 'record'), (('x/z', b'x', b''), 'record'),
            (('x/z/', b'5', b'a'), 'directory'),
        ]:
            with self.subTest(entry=entry), self.assertRaisesRegex(ValueError, reason):
                A['_project'](gzip.compress(archive(base, entry)), 'x')

    def test_reject_incomplete_or_hidden_stream(self):
        data = archive(('x/f', b'0', b'1'))
        valid = gzip.compress(data)
        for raw in (valid[:-1], valid + gzip.compress(b''), gzip.compress(data[:1024]),
                    gzip.compress(data + b'1' * 512), gzip.compress(data[:512] + data[513:])):
            with self.subTest(raw=raw[:20]), self.assertRaises(ValueError):
                A['_project'](raw, 'x')

    def test_pin_and_lock(self):
        lock = ROOT / 'package-lock.json'
        project = A['admit_projection']
        loc = 'node_modules/ejs'
        with tempfile.TemporaryDirectory() as name:
            cache = Path(name)
            with self.assertRaisesRegex(ValueError, 'not a projection'):
                project(lock, cache, 'node_modules/electron-builder')
            (cache / 'lock').write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError, 'lock digest'):
                project(cache / 'lock', cache, loc)
            _, sri, _ = A['PROJECTIONS'][loc]
            h = base64.b64decode(sri[7:]).hex()
            path = cache / 'content-v2/sha512' / h[:2] / h[2:4] / h[4:]
            path.parent.mkdir(parents=True)
            path.write_bytes(gzip.compress(archive(('ejs-v3.1.10/package.json', b'0', b'{}'))))
            with self.assertRaisesRegex(ValueError, 'SRI mismatch'):
                project(lock, cache, loc)

    def test_retained_archives(self):
        cache = Path(os.environ['BUILDER_PROJECTION_CACHE'])
        expected = dict(zip(('cacheable-request', 'debug', 'fs-extra', 'http-cache-semantics',
                             'keyv', 'ms', 'node', 'responselike', 'ejs', 'filelist', 'jake'),
                            (4, 4, 4, 4, 4, 4, 75, 4, 10, 5, 41), strict=True))
        self.assertEqual(len(A['PROJECTIONS']), len(expected))
        for loc, (_, sri, _) in A['PROJECTIONS'].items():
            with self.subTest(loc=loc):
                raw = A['blob'](cache, sri)
                with self.assertRaisesRegex(ValueError, 'unexpected archive prefix'):
                    list(A['S']['members'](raw))
                with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as tar:
                    files = []
                    for m in tar:
                        if m.isfile():
                            reader = tar.extractfile(m)
                            assert reader is not None
                            with reader:
                                files.append((m.name.split('/', 1)[1], m.mode, reader.read()))
                actual = [r for r in A['admit_projection'](ROOT / 'package-lock.json', cache, loc)
                          if r[2] is not None]
                self.assertEqual(actual, files)
                self.assertEqual(len(actual), expected[loc.split('/')[-1]])


if __name__ == '__main__':
    unittest.main()
