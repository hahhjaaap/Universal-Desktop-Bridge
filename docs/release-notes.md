# UDB 0.16.0 Windows release notes

Candidate changes since v0.15.0.

- **Rust native engine:** Native kernels accelerate screenshot encoding, wire serialization, hashing, source search and input preparation. Python retains permission, lifecycle and Windows integration checks.
- **Timed desktop FastPath:** Owner-granted foreground key holds, chords, relative mouse motion and timed sequences, with an optional final observation in the same request. Durable replay protection, bounded execution and best-effort watchdog release remain in place.
- **Capture efficiency:** Reusable GDI capture buffers and optional smaller previews reduce repeated capture allocation and transfer costs. Smaller previews trade detail for payload size. Game compatibility and physical key release require live verification.
- **Cloud cancellation:** Authenticated, scoped cancellation of active timed requests, with backward-compatible negotiation for older agents. Cancellation delivery is not proof of physical input release.
- **Compact execution:** The existing Windows command lane accepts short PowerShell scripts with bundled reporting, file metadata, streaming SHA-256, checked JSON replacement and resumable verified download helpers. No persistent session, new privilege or automatic replay is introduced. File hashing no longer depends on Get-FileHash module availability.
- **Compatibility:** Retains 44 public MCP tools and existing owner permission boundaries. A new EXE and a separately verified relay deployment are required to use the new capabilities.

See [desktop FastPath](host-desktop-fastpath.md) for the timed input and compact execution examples. See [Local AI](local-ai.md) for the retained local inference integration.

## Acceptance and publication

This is a release candidate, not evidence of a published binary. Exact-revision CI, frozen executable and installer validation, provenance, real paired-device upgrade/rollback and owner-reviewed end-to-end acceptance remain required. The v0.14.0-specific waiver does not apply to this version. Local benchmarks are not evidence of ChatGPT-to-device latency or game compatibility. No live acceptance or signing status is claimed here.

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
