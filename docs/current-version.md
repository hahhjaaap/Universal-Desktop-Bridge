# Current UDB source and Windows release

| Surface | Current baseline | How to verify |
| --- | --- | --- |
| Development source | Unreleased unified Orbit changes after 0.17.0; version bump belongs to the next release | `git rev-parse HEAD` and `src/udb/_version.py` |
| Published Windows release | [v0.17.0](https://github.com/hahhjaaap/Universal-Desktop-Bridge/releases/tag/v0.17.0), published 2026-12-14 | [GitHub Releases](https://github.com/hahhjaaap/Universal-Desktop-Bridge/releases) |
| Installed Windows executable | Per device | `udb version --json` and `udb doctor --json` |
| Cloudflare relay and ChatGPT | Per deployment and grant | Worker deployment identity, MCP discovery and an authorized read-only call |

The previous 0.16.0 tag points to `26de3393bfdc770f2694af7ef3db0fbe9f07d7d1`.
The integrated 0.17 candidate includes the native game improvements, attended
setup/Fleet changes and Orbit Desktop from PRs #305–307. The PR #307 head
passed its five CI workflows and 118 focused Windows source tests. These
are historical pre-version-bump results. PR #308 subsequently passed all five
PR workflows and merged as `baa7335aee0ca089fca49bd34ea992de8d76fd9e`.
PRs #309–312 subsequently integrated maintenance cleanup, documentation,
shared desktop and catalog construction, and execution-path simplification.
PR #312 at `d4d95e627860aa633c3220624b18c8a8de768f1a` passed nine PR
workflows and merged as `b28c6cb6d7bc5305106e0043332e607c0cb96d86`.
The Phase 1 and Phase 2 benchmarks are local, historical evidence, not the
end-to-end release gate. No result above proves live sign-in/reboot,
paired-device acceptance or publication of the exact 0.17 artifact.

The published v0.17.0 release points to
`de8350579af539ffdd974f39af46510b4f8660cb`. Its installed GUI still includes the
separate Advanced window. The [unified workspace update](orbit-unified.md)
removes that window in source; it has not been installed or published by this
change. Compare full build revisions, not just the development version string.

## Release approval

The repository owner dispatches `one-command-windows-release` from `main`
with the exact reviewed main SHA. The default preparation-only mode builds
and validates a candidate without publication. Publication requires a separate
explicit dispatch after external acceptance review; see the
[owner release commands](release-017-acceptance.md#owner-release-commands). The workflow requires
successful push runs of package/regression CI, CodeQL and runtime dependency
audit for the exact current main SHA. It rejects an existing release or a
conflicting tag. Frozen and installer checks run before creating and verifying
provenance for the assets. See [release verification](release-security.md).

The installer acceptance test for 0.17.0 pins the published 0.16.0 installer
and ZIP by SHA-256, then exercises an actual binary upgrade and rollback in
disposable directories. Its offline pairing fixtures do not establish live
connectivity. Before dispatch, record Windows 10/11 acceptance including a
fresh packaged profile, actual sign-in/reboot, a real isolated paired device
upgrade 0.16.0 → 0.17.0 → 0.16.0, preserved device identity and authorization,
a permitted ChatGPT MCP read and restoration of the previous executable.

For the latency gate, use the published baseline and exact release candidate
on an isolated Windows x64 staging machine with the same Chrome version,
fixture, staging Worker and network path. Record at least 50 attempts per
build, interleave AB/BA, use unique request IDs, include errors and timeouts,
and report p50/p95/p99 and error rates. Capture cold startup separately.
The release profile requires end-to-end candidate p95 ≤ 6 seconds. A FastPath
improvement claim additionally requires the applicable FastPath profile
(≥40% p95 reduction and safety parity); local engine benchmarks cannot
substitute for actual ChatGPT-to-device evidence. See
[the scoring procedure](fastpath-e2e-acceptance.md).

Use the [0.17 release acceptance checklist](release-017-acceptance.md) and
[release notes](release-notes.md). Authenticode signing, independent security
review and externally available hosted onboarding remain separate public
rollout requirements; an unsigned release must not be presented as a signed
or independently audited consumer product.
