"""Exercise the builder-only tar exception without running any archived data."""
import gzip
import io
import json
import base64
from pathlib import Path
import runpy
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT.parent / 'evidence/closure/deps/npm-cache/_cacache'
S = runpy.run_path(str(ROOT / 'scripts/offline-stage.py'))
ADMISSION = ROOT / 'scripts/builder-admission.py'
DOT = 'package/./dist/index.js'
CANON = 'package/dist/index.js'


def tar_rows(*rows):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode='w:gz') as archive:
        for name, body, props in rows:
            item = tarfile.TarInfo(name)
            item.size = len(body)
            for key, value in props.items():
                setattr(item, key, value)
            archive.addfile(item, io.BytesIO(body))
    data = bytearray(gzip.decompress(out.getvalue()))
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for member, (_, _, props) in zip(archive, rows, strict=True):
            for key, field in (('devmajor', 329), ('devminor', 337)):
                if key in props:
                    at = member.offset + field
                    data[at:at + 8] = f'{props[key]:07o}\0'.encode()
            if {'devmajor', 'devminor'} & props.keys():
                at = member.offset + 148
                data[at:at + 8] = b' ' * 8
                data[at:at + 8] = f'{sum(data[member.offset:member.offset + 512]):06o}\0 '.encode()
    return gzip.compress(data)


class Admission(unittest.TestCase):
    def test_real_pins_only_and_default_unchanged(self):
        admit = runpy.run_path(str(ADMISSION))['admit']
        for name in ('agent-base', 'http-proxy-agent', 'https-proxy-agent'):
            with self.subTest(name=name):
                loc = 'node_modules/' + name
                lock = ROOT / 'package-lock.json'
                sri = json.loads(lock.read_bytes())['packages'][loc]['integrity']
                raw = S['blob'](CACHE, sri)
                with self.assertRaisesRegex(ValueError, 'noncanonical archive path'):
                    list(S['members'](raw))
                actual = admit(lock, CACHE, loc)
                expected = [(path, mode, body) for _, _, path, mode, body in S['members'](raw, strict=False)]
                self.assertEqual(expected.count(next(r for r in actual if r[0] == 'dist/index.js')), 2)
                self.assertEqual(actual, list(dict.fromkeys(expected)))

    def test_equivalence_and_path_negatives(self):
        parse = runpy.run_path(str(ADMISSION))['_equivalent_members']
        dot, canon = (DOT, b'x', {}), (CANON, b'x', {})
        self.assertEqual(parse(tar_rows(dot, canon)), [('dist/index.js', 0o644, b'x')])
        cases = {
            'body': (dot, (CANON, b'y', {})), 'size': (dot, (CANON, b'xx', {})),
            'reverse order': (canon, dot), 'dot alone': (dot,), 'canonical alone': (canon,),
            'triple': (dot, canon, canon), 'two dotted': (dot, dot), 'two canonical': (canon, canon),
            'nonadjacent': (dot, ('package/other', b'', {}), canon),
            'privileged': ((DOT, b'x', {'mode': 0o4644}), (CANON, b'x', {'mode': 0o4644})),
            'unrelated duplicate': (dot, canon, ('package/other', b'', {}), ('package/other', b'', {})),
            'file is parent': (dot, canon, ('package/dist', b'', {})),
            'pax rewrites name': (dot, ('package/other', b'x', {'pax_headers': {'path': CANON}})),
            'nul-hidden suffix': ((DOT + '\0hidden', b'x', {}), canon),
        }
        for key, value in dict(mode=0o755, uid=12, gid=12, mtime=1, uname='u', gname='g',
                               type=tarfile.AREGTYPE, linkname='x', devmajor=1, devminor=1,
                               pax_headers={'comment': 'test'}).items():
            cases[key] = (dot, (CANON, b'x', {key: value}))
        for kind in (tarfile.DIRTYPE, tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE):
            cases[repr(kind)] = (dot, (CANON, b'', {'type': kind}))
        for path in ('/package/dist/index.js', 'package//dist/index.js', 'package/dist/../dist/index.js',
                     './package/dist/index.js', 'package/dist/./index.js', 'package/././dist/index.js',
                     'package/dist/index.js/', 'package/dist\\index.js', 'other/dist/index.js',
                     'package/./other', 'package/dist/\x01index.js'):
            cases[path] = (dot, (path, b'x', {}))
        for name, rows in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                parse(tar_rows(*rows))

    def test_wrong_lock_and_unscoped_location(self):
        admit = runpy.run_path(str(ADMISSION))['admit']
        with self.assertRaisesRegex(ValueError, 'lock digest mismatch'):
            admit(ROOT / 'package.json', CACHE, 'node_modules/agent-base')
        with self.assertRaisesRegex(ValueError, 'not an exception location'):
            admit(ROOT / 'package-lock.json', CACHE, 'node_modules/other/node_modules/agent-base')

    def test_sri_rejects_substituted_archive_before_parsing(self):
        admission = runpy.run_path(str(ADMISSION))
        loc = 'node_modules/agent-base'
        sri = admission['PINS'][loc][1]
        digest = base64.b64decode(sri[7:], validate=True).hex()
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            blob = cache / 'content-v2/sha512' / digest[:2] / digest[2:4] / digest[4:]
            blob.parent.mkdir(parents=True)
            blob.write_bytes(tar_rows((DOT, b'x', {}), (CANON, b'x', {})))
            with self.assertRaisesRegex(ValueError, 'SRI mismatch'):
                admission['admit'](ROOT / 'package-lock.json', cache, loc)


if __name__ == '__main__':
    unittest.main()
