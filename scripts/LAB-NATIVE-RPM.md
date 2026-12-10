# Private native RPM inspection target

This lab-only route uses Fedora `rpmbuild` to wrap the exact production-mode ZIP from `LAB-ASSEMBLER.md`. The pin is the previously independently checked ZIP (936549 bytes, SHA-256 `b8fef686a4ed7ea3c82aeed6bec806fb6ad22f2bce52243252616948a2fc0935`), not an approval of a runnable dependency tree. The RPM contains one inert ZIP, no XJAUS executable, no scriptlets/triggers, and no runtime dependencies beyond RPM feature requirements. Do not install, sign, or distribute it. No normal packaging or publication entrypoint calls these scripts.

From the isolated worktree, with the retained inspected ZIP and a fresh private output path:

```sh
/usr/bin/bash scripts/test-lab-rpm.sh \
  ../evidence/assembler-lifecycle-125/builder/run-02/prod-a/lab-inspection.zip \
  ../evidence/final-packages-125/builder/native-rpm-replay
```

The builder checks the input digest and rechecks the private copy. It verifies relevant installed Fedora packages against the local RPM database with verification scriptlets disabled. It passes a fixed spec to `rpmbuild` with system RPM macros only, post-install build policies and automatic dependencies disabled, and a limited executable set in a fresh network/PID/IPC namespace. System libraries remain trusted host inputs; this is not a hermetic environment or protection against concurrent same-user modification. The output directory must have a single trusted writer. A process/network trace records the effective target and helper executions; the test verifies the observed exec set and rejects traced network connections. The bounds and allowlist are for this host's RPM toolchain, not proof of general compatibility or package publisher identity.

The test performs two native builds, checks their RPMs are byte-identical, confirms RPM digests (not signatures), reads the one ZIP member back and compares it to the original, and tests tampered and linked inputs and an occupied output. A passing run does not qualify product packaging, electron-builder's prepackaged target, product runtime, or release.
