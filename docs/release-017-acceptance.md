# UDB 0.17.0 release acceptance checklist

**Status:** Candidate preparation only. Unchecked items are not evidence of
completion. Record exact source revisions, asset hashes, CI links, timestamps,
redacted outcomes and reviewer sign-off. Never publish credentials, device
identities, raw MCP payloads or private machine data.

## Fixed baseline

The published 0.16.0 tag is
`26de3393bfdc770f2694af7ef3db0fbe9f07d7d1` (2026-12-13).
The installer acceptance test pins its two assets in
`tools/check_installer.py`. ZIP SHA-256:
`57982a76b6e03c1ede325625355ddf09b5dd213e973a75c1a3c08818d50351a4`.
Installer SHA-256:
`cc51e483e1a7704294cd3fe5554bd5af3c8ecee2ae7736a011d6be7cc2b658fa`.
Pinning verifies bytes against recorded hashes, not an Authenticode publisher.
Verify release provenance separately.

## Exact candidate and automated acceptance

- [ ] Review version, plugin metadata, release notes and documentation.
- [ ] Complete all required PR checks; review any workflow changes.
- [ ] Confirm exact current main push CI (package/regressions, CodeQL, runtime
  audit), native/frozen GUI and standalone EXE checks.
- [ ] Exercise actual pinned 0.16.0 → 0.17.0 → 0.16.0 installer acceptance,
  including offline pairing bytes, failed startup recovery, checksum rejection
  and no new access. Retain the generated report.
- [ ] Record exact candidate source SHA, EXE/ZIP SHA-256 and build identity.
  A PR merge-test build is not the final main artifact.

From an isolated Windows source checkout after building the candidate:

```powershell
python tools/check_installer.py install.ps1 dist/udb-0.17.0-windows-standalone.zip --from-v016 --report reports/installer-acceptance.json
```

## Attended real-device checks

Use disposable profiles or separate staging Windows devices; do not reuse
the active owner's pairing, change production relay flags or reboot a machine
supporting an active conversation. Check Windows 10 and 11 x64.

- [ ] Fresh install without Python; launch from Start, complete attended setup,
  verify English/Vietnamese, light/dark, compact window and keyboard access.
- [ ] Opt in/out of sign-in startup, perform actual sign-out/reboot and observe
  the full GUI once, without duplicate managers or repeated setup. Verify
  reconnect preference independently and confirm disabled startup stays off.
- [ ] Existing headless profile: test explicit handoff, cancellation and
  custom startup entry preservation.
- [ ] Staging relay: record Worker revision, OAuth consent, actual authenticated
  ChatGPT bridge_status, correct catalog, and denied ungranted operations.
  Check expiry/revoke, reconnect, two owner identities and multiple devices;
  verify explicit target selection and no cross-owner access.
- [ ] Real paired 0.16.0 upgrade: record redacted device identity and scope,
  update, confirm the same pairing and authorized read, and roll back to the
  exact previous EXE. Confirm saved settings and grants are not widened.
- [ ] Verify foreground input pause, disconnect, revoke and uncertain-operation
  no-replay. Check physical input release in a disposable desktop fixture.
- [ ] Run [FastPath end-to-end acceptance](fastpath-e2e-acceptance.md) with
  at least 50 attempts per build and the release scoring profile (p95 ≤ 6 s),
  including all failures. Report cold startup separately.

## Publication and public rollout

- [ ] Owner reviews external acceptance and exact-main CI; dispatch the
  existing manual release workflow only with valid evidence. No 0.14 waiver.
- [ ] Verify the final tag, all asset attestations and SHA-256 checksums, then
  the public HTTPS installer smoke result. Investigate any failed result
  before redistribution. Retain the verified rollback asset.
- [ ] Before a signed/public consumer rollout, obtain a trusted Authenticode
  signer, sign and verify exact packaged bytes, complete independent security
  review and approve hosted onboarding/tenant isolation. Directory submission
  and publisher verification remain separate external approvals.

See [release security](release-security.md) for the signing and provenance
distinction. No synthetic test, source merge or healthy relay substitutes for
live acceptance. No production deployment is authorized by this checklist.
