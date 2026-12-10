"""Inventory check only: provides no artifact validation or publish permission."""
import hashlib
import json
import pathlib
import re
import sys

NAMES = {
    "XJAUS-1.2.5-AppImage-library-sources.tar.gz",
    "XJAUS-1.2.5-linux-amd64.deb",
    "XJAUS-1.2.5-linux-x86_64.rpm",
    "XJAUS-1.2.5-x86_64.AppImage",
    "XJAUS-1.2.5-AppImage-runtime-source-and-relink.tar.gz",
    "XJAUS-1.2.5-win-x64-setup.exe",
    "XJAUS-1.2.5-win-x64-setup.msi",
}
hex256 = re.compile(r"[0-9a-f]{64}")
hex160 = re.compile(r"[0-9a-f]{40}")

def fail(message):
    raise SystemExit(message)

def main(expected, path):
    data = pathlib.Path(path).read_bytes()
    if not hex256.fullmatch(expected) or hashlib.sha256(data).hexdigest() != expected:
        fail("Candidate inventory SHA-256 mismatch")
    manifest = json.loads(data)
    if manifest.get("version") != "v1.2.5" or manifest.get("status") != "candidate-inventory-only":
        fail("Unexpected version or inventory status")
    assets = manifest["assets"]
    if len(assets) != len(NAMES) or {asset["name"] for asset in assets} != NAMES:
        fail("Unexpected or duplicate candidate filename")
    for asset in assets:
        if type(asset["size"]) is not int or not 0 < asset["size"] < 2_000_000_000:
            fail("Invalid candidate size")
        if not hex256.fullmatch(asset["sha256"]):
            fail("Invalid candidate digest")
        commit = asset["applicationBuildCommit"]
        if asset["name"].endswith(".tar.gz"):
            if commit is not None:
                fail("Runtime source kit must not claim an application build commit")
        elif not isinstance(commit, str) or not hex160.fullmatch(commit):
            fail("Missing application build commit")
    print("Inventory identity verified. No binaries read or published.")

if __name__ == "__main__":
    main(*sys.argv[1:])
