#!/usr/bin/bash
# From assembler worktree: pass a fresh absolute private evidence directory.
set -euo pipefail
umask 077
[[ $# == 1 && $1 == /* && $1 == "$(realpath -m -- "$1")" ]]
d=$1
root=$PWD
lab=$(realpath ..)
cache=$lab/evidence/closure/deps/npm-cache/_cacache
reference=$lab/evidence/staging-real-adapter-125/independent-replay/receipt.json
mkdir -m 700 -- "$d" "$d/empty-path" "$d/prod-a" "$d/prod-b" "$d/fix-a" "$d/fix-b" "$d/rejected"
readlink /proc/self/ns/net > "$d/host-netns.txt"
/usr/bin/bash scripts/replay-sealed-consumer.sh "$d/prior"
cmp -- "$reference" "$d/prior/receipt.json"
read -r anchor _ < <(sha256sum "$reference")
args=("$root/package-lock.json" "$cache" "$d/prior/lab-payload.tree" "$reference" "$anchor")
recipe=$root/scripts/lab-lifecycle-fixture.json
isolate=(/usr/bin/unshare --user --map-current-user --net /usr/bin/setpriv --no-new-privs)
run() {
    local label=$1
    shift
    "${isolate[@]}" /usr/bin/env -i PATH="$d/empty-path" LC_ALL=C \
        /usr/bin/strace -f -qq -e trace=process,network,seccomp,prctl \
        -o "$d/$label.trace" /usr/bin/python3 -I "$root/scripts/lab-assembler.py" "$@" </dev/null
}
check() {
    "${isolate[@]}" /usr/bin/env -i PATH="$d/empty-path" LC_ALL=C \
        /usr/bin/python3 -I "$root/scripts/check-lab-inspection.py" "$@" </dev/null
}
for suffix in a b; do
    run "prod-$suffix" production "${args[@]}" "$d/prod-$suffix/lab-inspection.zip" > "$d/prod-$suffix.json"
    run "fix-$suffix" fixture "$recipe" "$d/fix-$suffix/lab-inspection.zip" > "$d/fix-$suffix.json"
    check production "$d/prod-$suffix/lab-inspection.zip" "$d/prod-$suffix.json" "$d/host-netns.txt" --reference "$reference"
    check fixture "$d/fix-$suffix/lab-inspection.zip" "$d/fix-$suffix.json" "$d/host-netns.txt"
done > "$d/readback.log"
cmp "$d/prod-a/lab-inspection.zip" "$d/prod-b/lab-inspection.zip"
cmp "$d/fix-a/lab-inspection.zip" "$d/fix-b/lab-inspection.zip"
run probe probe-isolation > "$d/probe.stdout"
output=$d/rejected/lab-inspection.zip
reject() {
    local label=$1 expected=$2
    shift 2
    if run "$label" "$@" > "$d/$label.stdout" 2> "$d/$label.stderr"; then
        return 1
    else
        [[ $? == 2 && ! -s $d/$label.stdout && ! -e $output ]]
        grep -Fq -- "$expected" "$d/$label.stderr"
    fi
}
reject missing 'stage path/type set mismatch' production "${args[@]:0:2}" "$d/lab-payload.tree" "${args[@]:3}" "$output"
reject no-cache 'No such file or directory' production "${args[0]}" "$d/nonexistent-cache" "${args[@]:2}" "$output"
cp "$reference" "$d/forged.json"
printf '\n' >> "$d/forged.json"
read -r forged _ < <(sha256sum "$d/forged.json")
reject forged 'receipt does not match SRI-derived manifest and anchor' production "${args[@]:0:3}" "$d/forged.json" "$forged" "$output"
mkdir "$d/mutated"
cp -r -- "${args[2]}" "$d/mutated/lab-payload.tree"
mut=$d/mutated/lab-payload.tree
mkdir "$mut/node_modules/.bin"
ln -s ../@tauri-apps/api/index.js "$mut/node_modules/.bin/local-fixture"
reject extra-link 'stage path/type set mismatch' production "${args[@]:0:2}" "$mut" "${args[@]:3}" "$output"
rm "$mut/node_modules/.bin/local-fixture"
rmdir "$mut/node_modules/.bin"
printf '\n// inert drift\n' >> "$mut/node_modules/@tauri-apps/api/index.js"
reject drift 'stage payload mismatch' production "${args[@]:0:2}" "$mut" "${args[@]:3}" "$output"
rm -r -- "$d/mutated"
sed 's/LAB_COPY_SEED_V1/UNREVIEWED_HOOK/' "$recipe" > "$d/unknown-hook.json"
sed 's|seed\.txt|../../escape.txt|' "$recipe" > "$d/escape-bin.json"
reject unknown-hook 'fixture recipe is not allowlisted' fixture "$d/unknown-hook.json" "$output"
reject escape-bin 'fixture recipe is not allowlisted' fixture "$d/escape-bin.json" "$output"
reject cross-scope 'fixture recipe is not allowlisted' fixture "$reference" "$output"
# A valid ZIP with self-consistent CRC but a different link is independently rejected.
/usr/bin/python3 -I - "$d" <<'PY'
import sys, zipfile
from pathlib import Path
p = Path(sys.argv[1])
with zipfile.ZipFile(p / 'fix-a/lab-inspection.zip') as src, zipfile.ZipFile(p / 'tampered.zip', 'x') as dst:
    for i in src.infolist():
        dst.writestr(i, b'../other-file.txt' if i.filename == 'node_modules/.bin/lab-fixture' else src.read(i))
PY
if check fixture "$d/tampered.zip" "$d/fix-a.json" "$d/host-netns.txt" > "$d/tampered.stdout" 2> "$d/tampered.stderr"; then
    exit 1
else
    [[ $? == 2 && ! -s $d/tampered.stdout ]]
    grep -Fxq 'wrong member payload: node_modules/.bin/lab-fixture' "$d/tampered.stderr"
fi
if run occupied fixture "$recipe" "$d/fix-a/lab-inspection.zip" > "$d/occupied.stdout" 2> "$d/occupied.stderr"; then
    exit 1
else
    [[ $? == 2 && ! -s $d/occupied.stdout ]]
    grep -Fq 'File exists' "$d/occupied.stderr"
    cmp "$d/fix-a/lab-inspection.zip" "$d/fix-b/lab-inspection.zip"
fi
/usr/bin/python3 -I - "$d" > "$d/trace-check.log" <<'PY'
import re, sys
from pathlib import Path
p = Path(sys.argv[1])
for label in ('prod-a', 'prod-b', 'fix-a', 'fix-b', 'probe', 'missing', 'no-cache', 'forged',
              'extra-link', 'drift', 'unknown-hook', 'escape-bin', 'cross-scope', 'occupied'):
    rows = [line.split(maxsplit=1) for line in (p / f'{label}.trace').read_text().splitlines()]
    pid, first = rows[0]
    assert re.match(r'execve\("/usr/bin/python3".*= 0$', first), first
    assert all(row[0] == pid for row in rows), rows
    tail = [row[1] for row in rows[1:]]
    assert sum(call.startswith('seccomp(SECCOMP_SET_MODE_FILTER, 0, ') and call.endswith('= 0') for call in tail) == 1
    denied = [call for call in tail if not call.startswith(('seccomp(', 'prctl(', 'exit_group('))]
    if label == 'probe':
        assert len(denied) == 3 and all(' = -1 EPERM ' in call for call in denied), denied
        assert [call.split('(')[0] for call in denied] == ['execve', 'socket', 'clone']
        assert denied[0].startswith('execve("/dev/null/npm", ["npm", "list"]')
    else:
        assert not denied, denied
    code = 0 if label in ('prod-a', 'prod-b', 'fix-a', 'fix-b', 'probe') else 2
    assert tail[-1].startswith(f'exit_group({code})'), tail[-1]
    print(f'{label}: exit={code}, filter=1, denied={len(denied)}, no child')
print('independent tampered ZIP readback: exit=2')
PY
"${isolate[@]}" /usr/bin/env -i PATH="$d/empty-path" LC_ALL=C \
    /usr/bin/python3 -I - "$root" "$cache" > "$d/prepackaged-static.log" <<'PY'
import hashlib, importlib.util, json, sys
from pathlib import Path
sys.dont_write_bytecode = True
root, cache = map(Path, sys.argv[1:])
s = importlib.util.spec_from_file_location('stage', root / 'scripts/offline-stage.py')
m = importlib.util.module_from_spec(s)
s.loader.exec_module(m)
raw = m.read(root / 'package-lock.json')
assert m.digest(raw) == m.LOCK
lock = json.loads(raw)['packages']
checks = {
    'electron-builder': {'out/builder.js': ['.option("prepackaged", {', 'The path to prepackaged app']},
    'app-builder-lib': {
        'out/platformPackager.js': ['return path.resolve(this.packagerOptions.prepackaged ||',
            'if (this.packagerOptions.prepackaged != null) {\n            return;',
            'this.packageInDistributableFormat(appOutDir, arch, targets, taskManager);',
            'target.build(appOutDir, arch)'],
        'out/packager.js': ['if (this.options.prepackaged != null || !this.framework.isNpmRebuildRequired) {\n            return;']}}
for pkg, paths in checks.items():
    row = lock[f'node_modules/{pkg}']
    blob = m.blob(cache, row['integrity'])
    assert row['version'] == '26.15.3'
    print(f'{pkg}@{row["version"]}: SRI verified, archive SHA-256 {hashlib.sha256(blob).hexdigest()}')
    seen = set()
    for _, _, rel, _, body in m.members(blob, strict=False):
        if rel in paths:
            assert rel not in seen and body is not None
            seen.add(rel)
            text = body.decode('utf-8')
            for needle in paths[rel]:
                assert needle in text, (rel, needle)
                line = text.count('\n', 0, text.index(needle)) + 1
                print(f'  {rel}:{line}: {needle.splitlines()[0]}')
    assert seen == paths.keys()
print('Static only; no upstream imports, CLI, targets, runtime, or XJAUS packaging invoked.')
PY
(cd "$d" && find . -type f ! -name EVIDENCE.sha256 -print0 | sort -z | xargs -0 sha256sum > EVIDENCE.sha256 && sha256sum --quiet -c EVIDENCE.sha256)
