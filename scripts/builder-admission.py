"""Builder lab only: data-only admission for exact lock-pinned exceptions."""
import io
import json
from pathlib import Path
import re
import runpy
import tarfile
import zlib

S = runpy.run_path(str(Path(__file__).with_name('offline-stage.py')))
require, read, digest, blob = (S[k] for k in ('require', 'read', 'digest', 'blob'))
PINS = {
    'node_modules/agent-base': ('7.1.4', 'sha512-MnA+YT8fwfJPgBx3m60MNqakm30XOkyIoH1y6huTQvC0PwZG7ki8NacLBcrPbNoo8vEZy7Jpuk7+jMO+CUovTQ=='),
    'node_modules/http-proxy-agent': ('7.0.2', 'sha512-T1gkAiYYDWYx3V5Bmyu7HcfcvL7mUrTWiM6yOfa3PIphViJ/gFPbvidQ+veqSOHci/PxBcDabeUNCzpOODJZig=='),
    'node_modules/https-proxy-agent': ('7.0.6', 'sha512-vK9P5/iUfdl95AI+JVyUuIcVtd4ofvtrOr3HNtM2yxC9bnMbEdp3x01OhQNnjb8IJYi38VlTE3mBXwcfvywuSw=='),
}
PROJECTIONS = {
    'node_modules/@types/cacheable-request': ('6.0.3',
        'sha512-IQ3EbTzGxIigb1I3qPZc1rWJnH0BmSKv5QYTalEwweFvyBDLSAe24zP0le/hyi7ecGfZVlIVAg4BZqb8WBwKqw==', 'cacheable-request'),
    'node_modules/@types/debug': ('4.1.13',
        'sha512-KSVgmQmzMwPlmtljOomayoR89W4FynCAi3E8PPs7vmDVPe84hT+vGPKkJfThkmXs0x0jAaa9U8uW8bbfyS2fWw==', 'debug'),
    'node_modules/@types/fs-extra': ('9.0.13',
        'sha512-nEnwB++1u5lVDM2UI4c1+5R+FYaKfaAzS4OococimjVm3nQw3TuzH5UNsocrcTBbhnerblyHj4A49qXbIiZdpA==', 'fs-extra'),
    'node_modules/@types/http-cache-semantics': ('4.2.0',
        'sha512-L3LgimLHXtGkWikKnsPg0/VFx9OGZaC+eN1u4r+OB1XRqH3meBIAVC2zr1WdMH+RHmnRkqliQAOHNJ/E0j/e0Q==', 'http-cache-semantics'),
    'node_modules/@types/keyv': ('3.1.4',
        'sha512-BQ5aZNSCpj7D6K2ksrRCTmKRLEpnPvWDiLPfoGyhZ++8YtiK9d/3DBKPJgry359X/P1PfruyYwvnvwFjuEiEIg==', 'keyv'),
    'node_modules/@types/ms': ('2.1.0',
        'sha512-GsCCIZDE/p3i96vtEqx+7dBUGXrc7zeSK3wwPHIaRThS+9OhWIXRqzs4d6k1SVU8g91DrNRWxWUGhp5KXQb2VA==', 'ms'),
    'node_modules/@types/node': ('24.19.2',
        'sha512-93d49wCWJkCyN87MxLpNN6KXPCwFw7bVUg79mGUV1OS40JGWwVCr8n61DXCSqz7CV6/VfPkb7xec7uP2M+QHWQ==', 'node v24.19'),
    'node_modules/@types/responselike': ('1.0.3',
        'sha512-H/+L+UkTV33uf49PH5pCAUBVPNj2nDBXTN+qS1dOwyyg24l3CcicicCA7ca+HMvJBZcFgl5r8e+RR6elsb4Lyw==', 'responselike'),
    'node_modules/ejs': ('3.1.10',
        'sha512-UeJmFfOrAQS8OJWPZ4qtgHyWExa088/MtK5UEyoJGFH67cDEXkZSviOiKRCZ4Xij0zxI3JECgYs3oKx+AizQBA==', 'ejs-v3.1.10'),
    'node_modules/filelist': ('1.0.6',
        'sha512-5giy2PkLYY1cP39p17Ech+2xlpTRL9HLspOfEgm0L6CwBXBTgsK5ou0JtzYuepxkaQ/tvhCFIJ5uXo0OrM2DxA==', 'FileList-v1.0.6'),
    'node_modules/jake': ('10.9.4',
        'sha512-wpHYzhxiVQL+IV05BLE2Xn34zW1S223hvjtqk0+gsPrwd/8JNLXJgZZM/iPFsYc1xyphF+6M6EvdE5E9MBGkDA==', 'jake-v10.9.4'),
}
DOT = 'package/./dist/index.js'
CANON = 'package/dist/index.js'


def _equivalent_members(raw):
    """Private checker, not a generic normalizer or materialization API."""
    files = {}
    pending = None
    matched = False
    total = 0
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        for index, m in enumerate(archive, 1):
            total += m.size
            require(index <= 20000 and 0 <= m.size <= S['LIMIT'] and total <= 128 << 20, 'archive limits')
            parts = m.name.split('/')
            require(parts[0] == 'package' and len(parts) > 1 and all(
                p and p != '..' and '\\' not in p and all(32 <= ord(c) < 127 for c in p) for p in parts
            ), 'unsafe archive path')
            require('.' not in parts or m.name == DOT, 'noncanonical archive path')
            require(m.type == tarfile.REGTYPE and not m.issparse() and not m.linkname and
                    not m.mode & ~0o777, 'not a plain regular file with safe mode')
            require(not m.pax_headers and m.offset_data == m.offset + 512,
                    'extended archive metadata is not admitted')
            archive.fileobj.seek(m.offset)
            header = archive.fileobj.read(512)
            require(len(header) == 512 and header[:100] == m.name.encode().ljust(100, b'\0') and
                    not any(header[345:500]), 'ambiguous raw archive name')
            reader = archive.extractfile(m)
            require(reader is not None, 'missing archive file body')
            assert reader is not None
            with reader:
                body = reader.read()
            require(len(body) == m.size, 'truncated archive record')
            rel = '/'.join(parts[1:])
            # Compare *all* raw header bytes except for the separately verified
            # path spelling and its necessarily different validated checksum.
            metadata = header[100:148] + header[156:]
            if pending is not None:
                require(m.name == CANON and not matched and (metadata, body) == pending,
                        'legacy records are not an adjacent equivalent pair')
                pending = None
                matched = True
            elif m.name == DOT:
                require(not matched, 'extra dotted archive record')
                pending = metadata, body
                continue
            elif m.name == CANON:
                require(False, 'canonical record without exactly one preceding dotted record')
            require(rel not in files, f'duplicate archive path: {rel}')
            files[rel] = (rel, m.mode, body)
    require(matched and pending is None, 'missing equivalent duplicate pair')
    require(not any(parent.as_posix() in files for rel in files for parent in Path(rel).parents),
            'file/parent archive collision')
    return list(files.values())


def admit(lock, cache, location):
    """Return data records only after verifying the frozen lock and exact SRI."""
    require(location in PINS, 'not an exception location')
    raw_lock = read(lock)
    require(digest(raw_lock) == S['LOCK'], 'lock digest mismatch')
    row = json.loads(raw_lock)['packages'][location]
    version, sri = PINS[location]
    require((row['version'], row['integrity']) == (version, sri), 'builder pin mismatch')
    return _equivalent_members(blob(cache, sri))


def _project(raw, root):
    """Strip exactly one pinned root; return bytes, never extract a tar."""
    limit = 16 << 20
    stream = zlib.decompressobj(wbits=31)
    try:
        data = stream.decompress(raw, limit + 1)
    except zlib.error as exc:
        raise ValueError('invalid gzip stream') from exc
    require(len(data) <= limit and stream.eof and not stream.unused_data, 'incomplete or extra gzip data')
    require(len(data) % 512 == 0, 'unaligned tar stream')
    records = {}
    pos = 0
    zero = bytes(512)
    while pos + 512 <= len(data) and data[pos:pos + 512] != zero:
        require(len(records) < 20000, 'archive entry limit')
        header = data[pos:pos + 512]
        # No PAX/GNU extensions, path prefixes or links. Some npm tar writers
        # place two inert octal timestamps at the end of the prefix field.
        require(header[257:265] in (b'ustar\00000', b'ustar  \0') and
                not any(header[157:257]) and not any(header[345:476]) and
                (not any(header[476:]) or (header[257:265] == b'ustar\00000' and
                 re.fullmatch(rb'[0-7]{11}\x00[0-7]{11}\x00\x00{12}', header[476:]))),
                'unsupported raw tar metadata')
        require(header[156:157] in (b'0', b'5'), 'unsupported archive record')
        try:
            m = tarfile.TarInfo.frombuf(header, 'ascii', 'strict')
        except (tarfile.HeaderError, UnicodeError) as exc:
            raise ValueError('invalid tar header') from exc
        name = header[:100].rstrip(b'\0')
        require(name in (m.name.encode(), m.name.encode() + (b'/' if m.isdir() else b'')),
                'ambiguous raw archive path')
        parts = m.name.split('/')
        require(parts[0] == root and (len(parts) > 1 or m.isdir()), 'unexpected archive root')
        require(all(re.fullmatch(r'[ -~]+', p) and p not in ('..', '.', 'node_modules', '.bin')
                    and '\\' not in p for p in parts), 'unsafe archive path')
        require(0 <= m.mode <= 0o777 and 0 <= m.size <= limit, 'invalid archive mode or size')
        require(not m.isdir() or m.size == 0, 'directory with payload')
        rel = '/'.join(parts[1:])
        require(rel not in records, 'duplicate projected path')
        start = pos + 512
        end = start + m.size
        pos = (end + 511) // 512 * 512
        require(pos <= len(data) and not any(data[end:pos]), 'invalid tar body or padding')
        records[rel] = (rel, m.mode, None if m.isdir() else data[start:end])
    require(len(data) - pos >= 1024 and not any(data[pos:]), 'missing or nonzero tar terminator')
    files = {p for p, _, body in records.values() if body is not None}
    require(not any(parent.as_posix() in files for rel in records for parent in Path(rel).parents),
            'file/parent archive collision')
    return list(records.values())


def admit_projection(lock, cache, location):
    """Return projected records only for the independent builder allowlist."""
    require(location in PROJECTIONS, 'not a projection location')
    raw_lock = read(lock)
    require(digest(raw_lock) == S['LOCK'], 'lock digest mismatch')
    row = json.loads(raw_lock)['packages'][location]
    version, sri, root = PROJECTIONS[location]
    require((row['version'], row['integrity']) == (version, sri), 'builder projection pin mismatch')
    records = _project(blob(cache, sri), root)
    payload = {p: b for p, _, b in records if b is not None}
    require('package.json' in payload, 'missing projected package manifest')
    manifest = json.loads(payload['package.json'])
    require((manifest.get('name'), manifest.get('version')) == (location.removeprefix('node_modules/'), version),
            'projected package identity mismatch')
    return records
