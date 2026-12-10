# Sealed staging consumer (private lab only)

From the consumer worktree, with the existing lab cache and prior independent receipt retained:

```sh
TMPDIR="$HOME/.hermes/cache/scratch" /usr/bin/bash scripts/replay-sealed-consumer.sh \
  "$(realpath ../evidence)/staging-consumer-125/builder/run-fresh"
```

Requires a fresh destination, Linux x86_64/glibc, user/network namespaces, libseccomp 2, Python and strace. No install, registry or package tool is needed. The replay produces an ordinary, private `lab-payload.tree` plus JSON and traces; this is deliberately not an ASAR, install tree, runtime or distributable artifact. Do not wire it into a packaging entrypoint.

| Gate | Requirement |
|---|---|
| Exact scope | Re-derive frozen lock/graph and SRI receipts; byte-match the earlier independent receipt; check exactly 2 physical packages, 3 edges, 75 files and 8 directories under output. No dev tool tree. |
| Byte handoff | Reconcile the exact staged tree, then re-read and hash the actual input bytes, copy only verified memory buffers and verify the new private tree. Independent replay verifier rehashes all output files and checks types and modes. |
| No child / no network | Fresh network namespace, nonroot UID, zero effective/permitted/inheritable/ambient caps, no-new-privileges; consumer loads its default-deny seccomp allowlist before reading inputs. No inherited extra FDs or socket stdio. Successful consumer trace shows no processes spawned or network calls. Actual subprocess/syscall controls show fork and socket creation fail with EPERM under the same worker boundary. |
| Fallback | No runtime package-manager lookup or alternate input path. Missing stage, staged extra link, byte drift, bad anchor and re-anchored noncanonical receipt each exit 2 with no output tree or stdout. Separate kernel positive control deliberately tries an impossible npm-list exec path, which gives ENOTDIR outside the filter and EPERM inside, with exit 2 and no npm binary or sentinel executed. |
| Lifecycle / bin / rebuild | Benign metadata/path fixtures accept an inert install.js with a non-lifecycle script, reject declared hooks (even empty), explicit and directories.bin declarations, .bin paths, native binding.gyp/.node and gypfile. The real input passes the same policy; an actual .bin symlink inserted in a copy of the production stage is rejected. The consumer interprets no payload and runs no rebuild/link operations. |

This is not filesystem confinement; trusted launcher, code, host, and private inputs/outputs are prerequisites. The consumer checks bytes it uses, but does not claim immunity to concurrent same-UID tampering with directories or outputs, crash-atomic publication, or compatibility with a real packager's file matcher, native rebuild path, or entrypoint. The fallback probe tests this boundary, not upstream electron-builder fallback. The next blocker is a separately reviewed real builder integration with explicit sealed input and its native/package-manager paths disabled and independently exercised, plus the outstanding builder/dev and runtime provenance/redistribution checks. This test grants no packaging or release authority.
