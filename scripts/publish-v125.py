#!/usr/bin/env python3
"""Verify and publish one pinned XJAUS inventory via its GitHub environment."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

REPO = "perjesus111-hub/xjaus"
TAG = "v1.2.5"
TARGET = "16268ec33af3b4c470c55f15b112ec5fd307b57d"
MANIFEST = "632f866156efdc026388ee770676e7096360479df466b32dbcd67a866e99ced4"
ROOT = Path(__file__).resolve().parents[1]


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def inventory():
    raw = (ROOT / "docs/release-manifests/v1.2.5-candidates.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == MANIFEST, "Inventory SHA-256 changed")
    manifest = json.loads(raw)
    require(manifest["version"] == TAG, "Inventory version mismatch")
    assets = {a["name"]: (a["size"], a["sha256"]) for a in manifest["assets"]}
    require(len(assets) == len(manifest["assets"]) == 7, "Expected seven distinct artifacts")
    sums = "".join(f"{digest}  {name}\n" for name, (_, digest) in sorted(assets.items())).encode("ascii")
    assets["SHA256SUMS"] = (len(sums), hashlib.sha256(sums).hexdigest())
    return assets, sums


def api(endpoint, *options):
    data = subprocess.check_output(["gh", "api", *options, f"repos/{REPO}/{endpoint}"])
    return json.loads(data)


def snapshot(release, expected, draft_id, *, draft):
    require(release["id"] == draft_id and release["tag_name"] == TAG, "Unexpected release identity")
    require(release["draft"] is draft and not release["prerelease"], "Unexpected release state")
    if draft:
        require(release["target_commitish"] == TARGET, "Unexpected tag target")
    require(release["name"] == "XJAUS v1.2.5", "Unexpected release title")
    notes = (ROOT / "docs/release-notes-1.2.5.md").read_text().strip()
    require((release.get("body") or "").strip() == notes, "Unexpected release notes")
    out = {}
    for a in release["assets"]:
        name = a["name"]
        require(name in expected and name not in out, f"Unexpected or duplicate asset: {name!r}")
        size, digest = expected[name]
        require(a["state"] == "uploaded" and a["size"] == size and a.get("digest") == f"sha256:{digest}",
                f"GitHub asset metadata mismatch: {name}")
        require(type(a["id"]) is int and a["id"] > 0, f"Invalid asset identifier: {name}")
        out[name] = a["id"]
    require(out.keys() == expected.keys() and len(set(out.values())) == len(out), "Incomplete or ambiguous asset inventory")
    return out


def check_bytes(path, expected):
    size, digest = expected
    require(path.stat().st_size == size, f"Downloaded size mismatch: {path.name}")
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == digest, f"Downloaded digest mismatch: {path.name}")


def fetch_bytes(assets, expected, *, public):
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        for name, asset_id in sorted(assets.items()):
            dest = p / name
            if public:
                url = f"https://github.com/{REPO}/releases/download/{TAG}/{name}"
                subprocess.run(["curl", "--proto", "=https", "--proto-redir", "=https", "-fsSL", "--retry",
                                "3", "--max-time", "180", "--output", str(dest), url], check=True)
            else:
                with dest.open("xb") as f:
                    subprocess.run(["gh", "api", "-H", "Accept: application/octet-stream",
                                    f"repos/{REPO}/releases/assets/{asset_id}"], stdout=f, check=True)
            check_bytes(dest, expected[name])
            print(f"Verified {'public' if public else 'draft'} bytes: {name}", flush=True)
            dest.unlink()


def tag_matches():
    obj = api(f"git/ref/tags/{TAG}")["object"]
    if obj["type"] == "tag":
        if not re.fullmatch(r"[a-f0-9]{40}", obj["sha"]):
            return False
        annotated = api(f"git/tags/{obj['sha']}")
        if annotated["tag"] != TAG:
            return False
        obj = annotated["object"]
    return obj["type"] == "commit" and obj["sha"] == TARGET


def check_not_tagged():
    # Absence is explicit: any authentication, transport, or other HTTP failure stops release.
    result = subprocess.run(["gh", "api", "--include", f"repos/{REPO}/git/ref/tags/{TAG}"],
                            capture_output=True, text=True)
    require(result.returncode != 0 and re.match(r"HTTP/\S+ 404\b", result.stdout),
            "Release tag already exists or its absence could not be verified")


def require_workflow():
    for key, value in {
        "GITHUB_ACTIONS": "true",
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_REF_PROTECTED": "true",
        "GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/publish-v125.yml@refs/heads/main",
    }.items():
        require(os.environ.get(key) == value, f"Invalid workflow context: {key}")
    require(api("branches/main")["commit"]["sha"] == os.environ.get("GITHUB_SHA"), "Protected main moved; dispatch again")


def main():
    mode = sys.argv[1]
    expected, sums = inventory()
    if mode == "checksums" and len(sys.argv) == 2:
        sys.stdout.buffer.write(sums)
        return
    require(mode in {"verify-draft", "publish", "verify-public"} and len(sys.argv) == 3, "Invalid invocation")
    require(re.fullmatch(r"[1-9][0-9]{0,17}", sys.argv[2]), "Invalid release ID")
    draft_id = int(sys.argv[2])
    route = f"releases/{draft_id}"
    if mode == "verify-public":
        require(tag_matches(), "Public tag does not identify the pinned release commit")
        fetch_bytes(snapshot(api(route), expected, draft_id, draft=False), expected, public=True)
        return
    if mode == "publish":
        require_workflow()
    check_not_tagged()
    known_assets = snapshot(api(route), expected, draft_id, draft=True)
    fetch_bytes(known_assets, expected, public=False)
    if mode == "verify-draft":
        print("Draft validated; no changes made.")
        return
    require_workflow()
    check_not_tagged()
    require(snapshot(api(route), expected, draft_id, draft=True) == known_assets, "Draft assets changed during verification")
    api(route, "-X", "PATCH", "-F", "draft=false", "-f", "make_latest=true")
    require(tag_matches(), "Publication occurred but the tag needs investigation")
    require(snapshot(api(route), expected, draft_id, draft=False) == known_assets, "Public asset identities differ")
    fetch_bytes(known_assets, expected, public=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, IndexError, subprocess.CalledProcessError) as exc:
        sys.exit(f"XJAUS release check stopped: {exc}")
