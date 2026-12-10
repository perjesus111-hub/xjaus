# Private lab inspection assembler (Linux x64/glibc)

The assembler turns the prior sealed byte tree into a deterministic, non-ASAR ZIP. It is **not** an install tree, runnable app, input for `--prepackaged`, or release artifact. Use the readback tool, not an extractor. Do not connect this path to packaging entrypoints.

```sh
# From the assembler worktree, with the retained lab cache and independent receipt:
TMPDIR="$HOME/.hermes/cache/scratch" /usr/bin/bash scripts/replay-lab-assembler.sh \
  "$(realpath ../evidence)/assembler-lifecycle-125/builder/run-new"
```

The destination must not exist. The replay first reruns the prior sealed staging and consumer suite, then invokes the assembler in separate network namespaces with an empty PATH, nonroot UID, zero effective/permitted/inheritable/ambient capabilities and `NoNewPrivs=1`. The assembler uses the consumer's default-deny seccomp filter before reading lock, cache, receipt, stage or fixture. A traced control tries an impossible npm exec path, socket creation and fork, all denied with `EPERM`. These controls test the private worker, not upstream. The boundary is not filesystem confinement or protection against concurrent same-UID modification; use trusted code, private inputs, and a single writer. Writes are exclusive and checked on readback, not crash-atomic.

## Two disjoint contracts

- **Production:** `@tauri-apps/api@2.12.4` and `@tauri-apps/plugin-opener@2.7.2` at their two frozen hoisted locations; three graph edges, 75 files and eight directories. The worker rederives the exact SRI/cache manifest from the pinned lock, checks receipt bytes and anchor, checks the whole tree, then rereads and hashes each consumed buffer. The ZIP includes those buffers and an embedded receipt, not app source, Electron, dev packages, executable members, native rebuild, hooks, or bin links. Missing data never triggers alternate lookup, npm, Node or another installer. Historical `node_modules` is not an input.
- **Fixture only:** one checked-in recipe pinned by SHA-256. The synthetic `postinstall` token maps to one trusted in-process copy of inert text; it is not evaluated or passed to a shell. The resulting bytes and one Unix symlink record under `node_modules/.bin` are in the ZIP. The relative link points to the non-executable seed; no filesystem link is created and npm or OS spawning semantics are not emulated. Unknown hooks, changed bin targets and cross-scope input are rejected. These permissions do not apply to production.

ZIP metadata is fixed: sorted ASCII names, stored bodies, DOS epoch timestamp, explicit Unix type/modes, no comments or extra metadata. The canonical embedded receipt covers payload paths, hashes, sizes, modes, and scope (excludes itself); the separate stdout report adds archive SHA-256/size and isolation. The independent checker imports neither the writer nor staging modules. It reads through the ZIP index, checks local headers and final extent, verifies CRC and SHA-256 without extraction, reconstructs the receipt from the independently anchored staging reference or fixed fixture contract, and checks the sidecar. The replay byte-compares two builds per mode and requires the checker to reject a ZIP with a changed link and valid CRC.

## Results and upstream limit

`../evidence/assembler-lifecycle-125/builder/run-02/` contains the outputs, reports, traces, prior replay and `EVIDENCE.sha256`. The replay exited 0. Both production builds and both fixture builds exited 0 and passed independent readback. Missing sealed tree/cache, re-anchored noncanonical receipt, stage link/byte mutations, unapproved fixture hook, escaping bin declaration, cross-scope input, occupied output, and tampered ZIP readback exited 2.

| Output | Bytes | SHA-256 |
| --- | ---: | --- |
| `prod-a/lab-inspection.zip` (identical to `prod-b`) | 936549 | `b8fef686a4ed7ea3c82aeed6bec806fb6ad22f2bce52243252616948a2fc0935` |
| `fix-a/lab-inspection.zip` (identical to `fix-b`) | 3083 | `327047aa6fcb86d4bef5b374143fb499e819c2dff574ba2455aa9ffe7f0a3556` |

The read-only upstream probe checks code from the exact SRI-verified `electron-builder` and `app-builder-lib` 26.15.3 tarballs. The CLI exposes `--prepackaged` as an app directory; `computeAppOutDir` selects it, while `doPack` and `installAppDependencies` have early returns. `pack()` still dispatches target builds on the supplied directory. This bypass is not an archive ingestion contract, a runtime integration test, or proof of no fallback in target code. No upstream builder, target, hook, app, release packaging, or publication ran. Builder/dev provenance and release eligibility remain unchanged.
