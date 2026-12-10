# Direct reproducible build & native packaging recipe

Maintainable, dependency-pinned build and packaging entrypoints. These reproduce
the clean payload from an immutable Git archive without any network access or
npm lifecycle execution, and package the Linux payload without `electron-builder`
or FPM. They only construct build inputs and unsigned packages — they never
install, sign, upload, or launch the product.

## Why these scripts exist

`package.json` build scripts and the historical `electron-builder`/FPM toolchain
depend on network resolution and lifecycle hooks. This recipe replaces that path
with pinned inputs (commit SHA, lock SHA-256, local SRI caches), staged without
running `install`/`postinstall` scripts, and direct `@electron/asar` + `rpmbuild`
packaging. Provenance receipts are written next to the output.

## Pipeline

```
scripts/direct-build.py  →  staging + frontend build + ASAR + test gates + Cargo sidecar
scripts/direct-native.py →  Electron payload assembly + unsigned DEB/RPM + readback
```

**direct-build.py** (needs `git`, `node`, `python3`, `cargo`; offline for Cargo,
network-isolated `unshare -Urn` for the JS build):

- Pins the source tree to `--source-sha` and `--lock-sha256`; materializes a
  fresh tree via `git archive` into `--output/source`.
- Stages the full production + tool dependency closures from local `--cache`
  (npm `_cacache`, SRI-verified, no lifecycle hooks) into the staged source.
- Runs `tsc`, `vite build`, copies `public/login.html`, then the Vitest suite,
  the Node test gate, and builds `app.asar` with pinned `@electron/asar`.
- Builds the shipping sidecar (`backend-linux/Cargo.toml`) with
  `cargo --offline --locked --release` using a `--cargo-home` cache.
- Writes `provenance.json` (source/lock SHA, recipe SHA-256, artifact hashes).
- `--stage-only` runs only the SRI staging smoke (no build/acceptance claim).

**direct-native.py** (needs `rpmbuild`; DEB requires `dpkg-deb`, skipped with a
warning when absent):

- Requires a `built-and-tests-passed` build receipt and re-verifies payload hashes.
- Pins the Electron zip to `--electron-sha256`, assembles the `/opt/XJAUS` tree,
  embeds the sidecar as `resources/bin/xjaus_backend`, icons, desktop entry.
- Builds unsigned DEB (if available) and RPM; `rpm2cpio`/`dpkg-deb --extract`
  readback is compared (content + mode) against the packaged tree.
- Writes `native-provenance.json` (payload file hashes/modes, package digests).

## Tests

- `python3 scripts/test-direct-build.py` — help surfaces pinned inputs; a wrong
  `--source-sha` fails before any output is created.
- `python3 scripts/test-direct-native.py` — readback comparator rejects an extra
  file and a stray executable bit.

## Provenance scope and limits

Receipts are lock-integrity records (staging + build + readback), not publisher
attestations, a fresh vulnerability audit, or runtime/installer acceptance. The
host Node/Rust toolchains and the cached Electron zip are assumed trusted inputs.
Packages are unsigned and labelled as the private payload they are; launch and
install are intentionally out of scope here.
