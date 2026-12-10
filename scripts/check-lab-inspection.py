#!/usr/bin/python3
"""Independent, non-extracting readback of the two exact lab ZIP contracts."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import stat
import struct
import sys
import zipfile


ANCHOR = '395f796ed5d45500b55a86c6841f2bed80190b5edab92974c35b1021b021a85e'
LOCK = '0f517b6f7fb76ca2b24d8fefb43659239fbd58874cd2a3f6cb0fde957215c965'


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return (json.dumps(value, indent=2, sort_keys=True) + '\n').encode()


def contract(mode, reference):
    if mode == 'production':
        raw = reference.read_bytes()
        check(sha(raw) == ANCHOR, 'wrong independent stage reference')
        r = json.loads(raw)
        check(r['lock_sha256'] == LOCK and len(r['edges']) == 3 and len(r['files']) == 75 and
              len(r['directories']) == 8 and {p: v['version'] for p, v in r['packages'].items()} == {
                  'node_modules/@tauri-apps/api': '2.12.4', 'node_modules/@tauri-apps/plugin-opener': '2.7.2'},
              'incorrect production scope')
        return ({'scope': 'frozen-production', 'lock_sha256': LOCK, 'stage_receipt_sha256': ANCHOR,
                 'edges': r['edges'], 'packages': r['packages'], 'lifecycle': [], 'bin_links': []},
                {p: (0o100600, h) for p, h in r['files'].items()} |
                {p + '/': (0o40700, sha(b'')) for p in r['directories']})
    seed = b'INERT LAB DATA\n'
    pkg = 'node_modules/lab-fixture/'
    src, out, link = pkg + 'seed.txt', pkg + 'generated.txt', 'node_modules/.bin/lab-fixture'
    target = '../lab-fixture/seed.txt'
    manifest = {'name': 'lab-fixture', 'version': '0.0.0', 'bin': {'lab-fixture': 'seed.txt'},
                'scripts': {'postinstall': 'LAB_COPY_SEED_V1'}}
    return ({'scope': 'inert-fixture', 'recipe_sha256': 'ae26c512d97617e729f2cc330f0e38bcc65d7461396207bb6cc7d4d4997a2af1',
             'lifecycle': [{'operation': 'LAB_COPY_SEED_V1', 'event': 'postinstall', 'source': src,
                            'output': out, 'sha256': sha(seed)}],
             'bin_links': [{'path': link, 'target': target, 'resolved': src}]},
            {pkg + 'package.json': (0o100600, sha(canonical(manifest))), src: (0o100600, sha(seed)),
             out: (0o100600, sha(seed)), link: (0o120777, sha(target.encode())),
             **{p: (0o40700, sha(b'')) for p in ('node_modules/', 'node_modules/.bin/', pkg)}})


def verify(blob, scope, expected):
    embedded = None
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        infos = z.infolist()
        check(not z.comment and [i.filename for i in infos] == sorted([*expected, 'LAB-RECEIPT.json']),
              'wrong entry set/order')
        cursor, index_size, found = 0, 0, {}
        for i in infos:
            mode, want = expected.get(i.filename, (0o100600, None))
            attr = (mode << 16) | (16 if stat.S_ISDIR(mode) else 0)
            check(i.header_offset == cursor and i.external_attr == attr and i.internal_attr == 0 and
                  i.flag_bits == i.compress_type == i.volume == i.reserved == 0 and not i.extra and not i.comment and
                  i.create_system == 3 and i.create_version == i.extract_version == 20 and
                  i.date_time == (1980, 1, 1, 0, 0, 0) and i.compress_size == i.file_size,
                  'wrong ZIP metadata: ' + i.filename)
            name = i.filename.encode('ascii')
            local = struct.pack('<4s5H3I2H', b'PK\x03\x04', 20, 0, 0, 0, 33, i.CRC,
                                i.file_size, i.file_size, len(name), 0) + name
            check(blob[cursor:cursor + len(local)] == local, 'wrong local ZIP header')
            body = z.read(i)  # includes CRC verification
            cursor += len(local) + len(body)
            index_size += 46 + len(name)
            if want is None:
                embedded = body
            else:
                check(sha(body) == want, 'wrong member payload: ' + i.filename)
                found[i.filename] = {'mode': mode, 'sha256': want, 'bytes': len(body)}
        end = struct.pack('<4s4H2IH', b'PK\x05\x06', 0, 0, len(infos), len(infos), index_size, cursor, 0)
        check(len(blob) == cursor + index_size + len(end) and blob.endswith(end), 'wrong ZIP extent or end record')
    receipt = {'schema': 'private-lab-inspection-zip-v1', **scope, 'entries': found}
    check(embedded == canonical(receipt), 'wrong embedded receipt')
    return receipt


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=('production', 'fixture'))
    p.add_argument('archive', type=Path)
    p.add_argument('report', type=Path)
    p.add_argument('host_netns', type=Path)
    p.add_argument('--reference', type=Path)
    a = p.parse_args()
    check((a.reference is not None) == (a.mode == 'production'), 'reference required only for production')
    with a.archive.open('rb') as f:
        check(stat.S_IMODE(a.archive.stat().st_mode) == 0o600, 'unexpected zip permissions')
        blob = f.read((16 << 20) + 1)
    check(len(blob) <= 16 << 20, 'zip exceeds inspection limit')
    receipt = verify(blob, *contract(a.mode, a.reference))
    report = json.loads(a.report.read_bytes())
    check(report['archive_sha256'] == sha(blob) and report['archive_bytes'] == len(blob) and
          report['receipt'] == receipt, 'wrong assembly report')
    isolation = report['isolation']
    check(isolation['uid'] > 0 and isolation['no_new_privs'] == 1 and isolation['capability_masks_zero'] is True and
          isolation['seccomp_filters'] > 0 and isolation['netns'] != a.host_netns.read_text().strip(), 'wrong isolation evidence')
    print(f'{a.mode}: {len(receipt["entries"])} payload entries plus receipt, {len(blob)} bytes, SHA-256 {sha(blob)}')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, zipfile.BadZipFile, struct.error) as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
