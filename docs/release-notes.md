# UDB 0.15.0 Windows release notes

Candidate changes since v0.14.0.

- **Local AI (V1):** Owner-gated inference through an existing loopback PolyStrata Qwen4 server, with bounded jobs, status, cancellation and request receipts.
- **Local AI project workflow:** Propose a Python source change, review the diff, validate the candidate in Windows Sandbox, then request a guarded source write. Existing permissions and no-replay rules remain in force.
- **Desktop and browser:** HyperSpeed/UIA cache and semantic-control work, guarded desktop receipts, browser click postconditions, input activation and scheduler improvements. Performance improvements are not a claim of measured end-to-end latency.
- **Cloud relay and tooling:** Updated owner-tool catalog, grants and worker scheduling; Office dependency updates and regression coverage.

See [Local AI](local-ai.md) for requirements and limitations. Local AI does not install or start a model server. The deployed relay and connector catalog require separate verification.

## Acceptance and publication

This is a release candidate, not evidence of a published binary. Exact-revision CI, frozen executable and installer validation, provenance, real paired-device upgrade/rollback and owner-reviewed end-to-end acceptance remain required. The v0.14.0-specific waiver does not apply to this version. No live acceptance or latency target is claimed here.

## Install and update

After verified publication, use an attended Windows terminal outside active remote-control sessions:

```powershell
udb update --check
udb update
udb --version
udb doctor --json
udb status --json
```

Verify pairing and a permitted read-only MCP call; retain the previous installation for `udb rollback`. See [release verification](release-security.md).
