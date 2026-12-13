# UDB 0.17.0 Windows release notes

Changes since the published [v0.16.0](https://github.com/hahhjaaap/Universal-Desktop-Bridge/releases/tag/v0.16.0).

- **Orbit Desktop:** A redesigned full Qt workspace opens on launch, with
  Overview, UDB Live, Devices, Permissions and Settings. Quick controls and
  advanced project tools remain available. English/Vietnamese, system/light/dark
  themes, reduced motion and adaptive layouts share one controller. Failed
  settings saves restore the last saved preferences.
- **Windows sign-in:** Fresh packaged profiles enable full-window startup by
  default with a disclosed opt-out. Existing and custom startup entries remain
  preserved; the user can explicitly convert a verified UDB background entry.
  Reconnect remains a separate preference. A running headless manager is
  replaced only after attended confirmation and a verified graceful handoff.
- **One-time setup and Fleet:** The bilingual wizard resumes interrupted
  enrollment, reuses verified account/device routes and guides the owner
  through actual OAuth consent and authenticated MCP verification. Windows
  computer and background permissions remain separate local opt-ins. Fleet
  and self-service onboarding require separately approved relay provisioning;
  source support does not enable the hosted service.
- **Native capture and game controls:** Reuse unchanged screenshot compression
  bands, improve smaller previews and timed input, and support bounded
  simultaneous key/mouse actions with frame/receipt checks and cancellation.
  Rust accelerates hot paths while Python retains permission and lifecycle
  enforcement. Local fixture measurements are not a real-game or end-to-end
  latency guarantee.
- **Shared desktop runtime and MCP catalog:** Consolidate Orbit and advanced
  manager lifecycle, operation guards, setup and settings. Define common
  companion schemas and mutation hints once, preserving all 44 public tools.
- **Execution hot paths:** Compile browser plans once; reduce receipt lookups,
  snapshot copying, idle queue reads, guest encoding and CLI initialization.
  Claim work transactionally and recheck grants before dispatch. Keep distinct
  security and retry boundaries across browser, Windows, Sandbox and projects.
  The Phase 1 and Phase 2 PR benchmarks report local improvements and 799
  fewer nonblank/non-comment Python runtime lines in total; these are
  historical measured changes, not a guaranteed end-to-end speedup.
- **Documentation and maintenance:** Refresh the README, bilingual onboarding
  and documentation index; remove the retired Tailscale listener and redundant
  test-only code while preserving the legacy outbound router and native
  fallbacks.
- **Compatibility:** Preserve the existing public MCP tool families, device
  pairing, explicit grants, managed update/rollback and no-replay boundaries.
  This release does not require a GUI rewrite in Rust or change the existing
  user authorization model.

## Acceptance and publication

Publication requires exact-revision CI, frozen executable and installer
validation, provenance, real paired-device upgrade/rollback, Windows sign-in
and owner-reviewed end-to-end acceptance. The v0.14.0-specific waiver does not apply. Authenticode
signing and independent public-rollout security review remain separate.
See the [release checklist](release-017-acceptance.md) and
[release verification](release-security.md).

## Install and update

After verified publication, use an attended Windows terminal outside active
remote-control sessions:

```powershell
udb update --check
udb update
udb --version
udb doctor --json
udb status --json
```

Verify the installed revision, pairing, a permitted read-only MCP call and
startup preferences. Keep the previous installation for `udb rollback`.
See [automatic setup](automatic-setup.md) and [GUI guide](gui-user-guide.md).
