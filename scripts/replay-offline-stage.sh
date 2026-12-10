#!/usr/bin/bash
# From worktree root, pass a new absolute private evidence directory.
set -euo pipefail
umask 077
[[ $# == 1 && $1 == /* && $1 == "$(realpath -m -- "$1")" ]]
d=$1
root=$PWD
lab=$(realpath ..)
cache=$lab/evidence/closure/deps/npm-cache/_cacache
mkdir -m 700 -- "$d"
mkdir -m 700 -- "$d/poison"
printf '#!/bin/sh\n: > "%s/called"\nexit 99\n' "$d" > "$d/poison/npm"
chmod 700 "$d/poison/npm"
export LC_ALL=C
isolate=(/usr/bin/unshare --user --map-current-user --net /usr/bin/setpriv --no-new-privs)
readlink /proc/self/ns/net > "$d/host-netns.txt"
"${isolate[@]}" /usr/bin/python3 -I -c '
from pathlib import Path
import os
p=Path("/proc/self")
s=dict(line.split(":",1) for line in (p/"status").read_text().splitlines() if ":" in line)
assert os.getuid() == os.geteuid() != 0
for key in ("CapInh","CapPrm","CapEff","CapAmb"):
    assert int(s[key],16) == 0
assert s["NoNewPrivs"].strip() == "1"
for key in ("Uid","Gid","CapInh","CapPrm","CapEff","CapBnd","CapAmb","NoNewPrivs"):
    print(key+":"+s[key])
print((p/"ns/net").readlink())
assert (p/"net/route").read_text().strip() == ""
' > "$d/isolation.txt"
! /usr/bin/grep -Fxq -- "$(<"$d/host-netns.txt")" "$d/isolation.txt"
run() {
    local label=$1 entry=$2
    shift 2
    "${isolate[@]}" /usr/bin/env -i PATH="$d/poison" LC_ALL=C TMPDIR="${TMPDIR:?private TMPDIR required}" \
        /usr/bin/strace -f -qq -e trace=process,network,capset,setuid,setgid,setreuid,setregid,setresuid,setresgid,prctl \
        -o "$d/$label.trace" /usr/bin/python3 -I "$root/scripts/$entry" "$@"
}
run stage offline-stage.py stage "$root/package-lock.json" "$cache" "$d/isolated-stage" > "$d/receipt.json"
anchor=$(/usr/bin/sha256sum "$d/receipt.json")
anchor=${anchor%% *}
run adapter offline-stage.py dry-run "$root/package-lock.json" "$cache" "$d/isolated-stage" "$d/receipt.json" "$anchor" > "$d/dry-run.json"
run inventory offline-inventory.py "$root/package-lock.json" "$cache" "$lab/closure" "$lab/evidence/closure/deps/resolve" > "$d/inventory.json"
run tests test-offline-stage.py -v > "$d/tests.log" 2>&1
if run bad-anchor offline-stage.py dry-run "$root/package-lock.json" "$cache" "$d/isolated-stage" "$d/receipt.json" "${anchor}0" > "$d/bad-anchor.stdout" 2> "$d/bad-anchor.stderr"; then
    exit 1
else
    [[ $? == 2 && ! -s $d/bad-anchor.stdout ]]
    /usr/bin/grep -Fxq 'manifest digest mismatch' "$d/bad-anchor.stderr"
fi
for label in stage adapter inventory bad-anchor; do
    /usr/bin/awk '
      $2 ~ /^execve\(/ {count++; next}
      $2 ~ /^(exit|exit_group)\(/ {next}
      {print "unexpected syscall: " $0 > "/dev/stderr"; bad=1}
      END {exit (count!=1 || bad)}' "$d/$label.trace"
done
[[ ! -e $d/called ]]
/usr/bin/python3 -I "$root/scripts/check-offline-inventory.py" "$d/inventory.json" > "$d/inventory-summary.json"
