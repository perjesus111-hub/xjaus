"""Assert the exact known inventory exceptions; any new one stops replay."""
from collections import Counter
import json
from pathlib import Path
import sys

inventory = json.loads(Path(sys.argv[1]).read_bytes())
rows = inventory['rows']
assert len(rows) == 329 and len(inventory['excluded']) == 35
assert len(set(inventory['hidden_lock_sha256'])) == 1
prefix = 'node_modules/'
known_duplicates = {prefix + x for x in ('agent-base', 'http-proxy-agent', 'https-proxy-agent')}
assert {p for p, r in rows.items() if r['duplicate_members']} == known_duplicates
for p in known_duplicates:
    records = rows[p]['duplicate_members']
    assert set(records) == {'dist/index.js'}
    a, b = records['dist/index.js']
    assert [a['raw'], b['raw']] == ['package/./dist/index.js', 'package/dist/index.js']
    assert a['mode'] == b['mode'] == '0o644' and a['size'] == b['size'] and a['sha256'] == b['sha256']
    assert all(o['duplicate_path_installed_sha256'] == {'dist/index.js': a['sha256']} for o in rows[p]['observations'])
installer = prefix + 'electron-winstaller'
drift = {prefix + p: (expected, observed, count) for p, expected, observed, count in (
    ('electron', '44.12.0', '44.9.1', 3), ('tar', '8.1.0', '8.0.2', 86), ('ws', '8.23.1', '8.23.0', 6))}
counts = [Counter(), Counter()]
for p, row in rows.items():
    assert len(row['observations']) == 2
    for i, o in enumerate(row['observations']):
        assert o['hidden_matches'] and not o['missing']
        if p == installer:
            assert o['identity_matches'] and not o['changed']
            assert o['7z_reference_matches'] == {'vendor/7z.exe': ['vendor/7z-x64.exe'], 'vendor/7z.dll': ['vendor/7z-x64.dll']}
            counts[i]['derived-7z'] += 1
        elif i == 1 and p in drift:
            assert (row['version'], o['version'], len(o['changed'])) == drift[p]
            assert not o['identity_matches'] and not o['added']
            counts[i]['physical-version-drift'] += 1
        else:
            assert o['identity_matches'] and not o['added'] and not o['changed']
            counts[i]['duplicate-byte-equal' if p in known_duplicates else 'exact-regular-file-bytes'] += 1
assert all(sum(c.values()) == 329 for c in counts)
print(json.dumps(dict(zip(inventory['trees'], counts)), indent=2, sort_keys=True))
