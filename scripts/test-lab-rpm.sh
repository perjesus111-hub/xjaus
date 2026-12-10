#!/usr/bin/bash
# Real native target; takes the pinned assembler ZIP and a fresh evidence directory.
set -euxo pipefail
umask 077
[[ $# == 2 ]]
input=$(/usr/bin/realpath -e -- "$1")
/usr/bin/mkdir -m 700 -- "$2"
e=$(/usr/bin/realpath -e -- "$2")
builder=(/usr/bin/bash -x "$(dirname -- "$0")/build-lab-rpm.sh")
run() {
    local label=$1 expected=$2 status=0
    shift 2
    "${builder[@]}" "$@" > "$e/$label.log" 2>&1 || status=$?
    printf '%s\n' "$status" > "$e/$label.exit"
    [[ $status == "$expected" ]]
}
run a 0 "$input" "$e/a"
run b 0 "$input" "$e/b"
package=RPMS/noarch/xjaus-private-lab-inspection-1.2.5-1.noarch.rpm
/usr/bin/cmp "$e/a/$package" "$e/b/$package"
/usr/bin/cmp "$input" "$e/a/readback.zip"
/usr/bin/cmp "$input" "$e/b/readback.zip"
/usr/bin/rpm -qp --requires "$e/a/$package" > "$e/requires.txt"
/usr/bin/cp "$input" "$e/changed.zip"
printf '\0' | /usr/bin/dd of="$e/changed.zip" bs=1 seek=0 conv=notrunc status=none
run changed 65 "$e/changed.zip" "$e/refused"
[[ ! -e $e/refused ]]
/usr/bin/ln -s "$input" "$e/link.zip"
run link 65 "$e/link.zip" "$e/link-refused"
[[ ! -e $e/link-refused ]]
run occupied 1 "$input" "$e/a"
/usr/bin/cmp "$e/a/$package" "$e/b/$package"
/usr/bin/python3 -I - "$e/a/build.trace" "$e/b/build.trace" > "$e/trace-check.log" <<'PY'
import re
import sys
from pathlib import Path

expected = {'/bin/sh', '/usr/bin/bwrap', '/usr/bin/chmod', '/usr/bin/cp',
            '/usr/bin/diff', '/usr/bin/find', '/usr/bin/gzip', '/usr/bin/mkdir',
            '/usr/bin/mktemp', '/usr/bin/rm', '/usr/bin/rpmbuild', '/usr/bin/sed',
            '/usr/bin/sort', '/usr/lib/rpm/check-files'}
for trace in map(Path, sys.argv[1:]):
    text = trace.read_text()
    seen = set(re.findall(r'\bexecve\("([^"\n]+)"', text))
    assert seen == expected, (trace, seen ^ expected)
    assert 'execveat(' not in text and 'connect(' not in text, trace
    assert set(re.findall(r'\bsocket\((AF_\w+)', text)) <= {'AF_UNIX', 'AF_NETLINK'}, trace
    assert not re.search(r'execve.*(?:ENOENT|EACCES|EPERM)', text), trace
    print(trace, *sorted(seen), sep='\n')
PY
/usr/bin/sha256sum "$e/a/$package" "$e/a/readback.zip"
/usr/bin/stat -c '%s %n' "$e/a/$package" "$e/a/readback.zip"
