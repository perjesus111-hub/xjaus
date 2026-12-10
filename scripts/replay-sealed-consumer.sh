#!/usr/bin/bash
# Run from the staging consumer worktree; pass fresh absolute evidence path.
set -euo pipefail
umask 077
[[ $# == 1 && $1 == /* && $1 == "$(realpath -m -- "$1")" ]]
d=$1
root=$PWD
lab=$(realpath ..)
cache=$lab/evidence/closure/deps/npm-cache/_cacache
reference=$lab/evidence/staging-real-adapter-125/independent-replay/receipt.json
mkdir -m 700 -- "$d" "$d/empty-path" "$d/rejected"
readlink /proc/self/ns/net > "$d/host-netns.txt"
isolate=(/usr/bin/unshare --user --map-current-user --net /usr/bin/setpriv --no-new-privs)
run() {
    local label=$1 entry=$2
    shift 2
    "${isolate[@]}" /usr/bin/env -i PATH="$d/empty-path" LC_ALL=C \
        /usr/bin/strace -f -qq -e trace=process,network,seccomp,prctl \
        -o "$d/$label.trace" /usr/bin/python3 -I "$root/scripts/$entry" "$@" </dev/null
}
run stage offline-stage.py stage "$root/package-lock.json" "$cache" "$d/isolated-stage" > "$d/receipt.json"
cmp -- "$reference" "$d/receipt.json"
read -r anchor _ < <(/usr/bin/sha256sum "$d/receipt.json")
args=("$root/package-lock.json" "$cache" "$d/isolated-stage" "$d/receipt.json")
run consumer sealed-consumer.py consume "${args[@]}" "$anchor" "$d/lab-payload.tree" > "$d/consumer.json"
run probe-isolation sealed-consumer.py probe-isolation > "$d/probe-isolation.stdout"
reject() {
    local label=$1 message=$2
    shift 2
    if run "$label" sealed-consumer.py "$@" > "$d/$label.stdout" 2> "$d/$label.stderr"; then
        return 1
    else
        [[ $? == 2 && ! -s $d/$label.stdout && ! -e $d/rejected/lab-payload.tree ]]
        /usr/bin/grep -Fxq -- "$message" "$d/$label.stderr"
    fi
}
reject probe-npm 'forbidden npm fallback: execve blocked (EPERM)' probe-npm
reject forged-anchor 'receipt does not match SRI-derived manifest and anchor' consume "${args[@]}" "${anchor}0" "$d/rejected/lab-payload.tree"
cp -- "$d/receipt.json" "$d/noncanonical-receipt.json"
printf '\n' >> "$d/noncanonical-receipt.json"
read -r forged _ < <(/usr/bin/sha256sum "$d/noncanonical-receipt.json")
reject forged-receipt 'receipt does not match SRI-derived manifest and anchor' consume "${args[@]:0:3}" "$d/noncanonical-receipt.json" "$forged" "$d/rejected/lab-payload.tree"
# Benign extra metadata/files and links cannot be smuggled into the real closure.
cp -r -- "$d/isolated-stage" "$d/mutated-stage"
mkdir -- "$d/mutated-stage/node_modules/.bin"
ln -s ../@tauri-apps/api/index.js "$d/mutated-stage/node_modules/.bin/fixture"
reject extra-link 'stage path/type set mismatch' consume "${args[0]}" "$cache" "$d/mutated-stage" "$d/receipt.json" "$anchor" "$d/rejected/lab-payload.tree"
reject missing-stage 'stage path/type set mismatch' consume "${args[0]}" "$cache" "$d/no-stage" "$d/receipt.json" "$anchor" "$d/rejected/lab-payload.tree"
rm -- "$d/mutated-stage/node_modules/.bin/fixture"
rmdir -- "$d/mutated-stage/node_modules/.bin"
printf '\n// local inert mutation\n' >> "$d/mutated-stage/node_modules/@tauri-apps/api/index.js"
reject drift 'stage payload mismatch' consume "${args[0]}" "$cache" "$d/mutated-stage" "$d/receipt.json" "$anchor" "$d/rejected/lab-payload.tree"
rm -r -- "$d/mutated-stage"
"${isolate[@]}" /usr/bin/env -i PATH="$d/empty-path" LC_ALL=C \
    /usr/bin/python3 -I "$root/scripts/test-sealed-consumer.py" -v > "$d/tests.log" 2>&1
"${isolate[@]}" /usr/bin/env -i PATH="$d/empty-path" LC_ALL=C TMPDIR="${TMPDIR:?private TMPDIR required}" \
    /usr/bin/python3 -I "$root/scripts/test-offline-stage.py" -v > "$d/prior-tests.log" 2>&1
/usr/bin/python3 -I - "$d" > "$d/verification.log" <<'VERIFY'
import hashlib, json, re, stat, sys
from pathlib import Path
p = Path(sys.argv[1])
consumer = json.loads((p / 'consumer.json').read_bytes())
receipt = json.loads((p / 'receipt.json').read_bytes())
assert all(consumer[k] == receipt[k] for k in ('packages','edges','files','directories'))
assert consumer['isolation']['netns'] != (p / 'host-netns.txt').read_text().strip()
assert set(consumer['packages']) == {'node_modules/@tauri-apps/api', 'node_modules/@tauri-apps/plugin-opener'}
assert len(consumer['edges']) == 3
out = p / 'lab-payload.tree'
assert stat.S_IMODE(out.lstat().st_mode) == 0o700
files, dirs = {}, []
for child in out.rglob('*'):
    mode = child.lstat().st_mode
    path = child.relative_to(out).as_posix()
    if stat.S_ISDIR(mode):
        assert stat.S_IMODE(mode) == 0o700
        dirs.append(path)
    else:
        assert stat.S_ISREG(mode) and stat.S_IMODE(mode) == 0o600
        files[path] = hashlib.sha256(child.read_bytes()).hexdigest()
assert files == consumer['files'] and sorted(dirs) == consumer['directories']
print(f'packages={len(consumer["packages"])} edges={len(consumer["edges"])} files={len(files)} directories={len(dirs)}')
print('receipt=' + consumer['receipt_sha256'])
print('sha256_file_map=' + hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest())
for label in ('stage','consumer','probe-isolation','probe-npm','forged-anchor','forged-receipt','missing-stage','extra-link','drift'):
    calls = [line.split(maxsplit=1) for line in (p / f'{label}.trace').read_text().splitlines()]
    pid, initial = calls[0]
    assert re.match(r'execve\("/usr/bin/python3".*= 0$', initial), initial
    assert all(row[0] == pid for row in calls)
    denied = []
    filter_loads = 0
    for _, line in calls[1:]:
        if line.startswith('seccomp(SECCOMP_SET_MODE_FILTER, 0, ') and line.endswith('= 0'):
            filter_loads += 1
        if line.startswith(('seccomp(', 'prctl(', 'exit_group(')):
            continue
        assert ' = -1 EPERM ' in line, line
        denied.append(re.split(r'\(', line, maxsplit=1)[0])
    assert filter_loads == (label != 'stage'), (label, filter_loads)
    expected = {'probe-isolation': ['clone', 'socket'], 'probe-npm': ['execve']}.get(label, [])
    assert denied == expected, (label, denied)
    if label == 'probe-npm':
        assert any('execve("/dev/null/npm", ["npm", "list"]' in row[1] for row in calls)
    wanted_exit = 0 if label in ('stage', 'consumer','probe-isolation') else 2
    assert calls[-1][1].startswith(f'exit_group({wanted_exit})')
    print(f'{label}: filter_loads={filter_loads}, denied={denied}, exit={wanted_exit}, no child')
VERIFY
(cd "$d" && /usr/bin/find . -type f ! -name EVIDENCE.sha256 -print0 | /usr/bin/sort -z | /usr/bin/xargs -0 /usr/bin/sha256sum > EVIDENCE.sha256 && /usr/bin/sha256sum --quiet -c EVIDENCE.sha256)
