# Verify a Windows release

> **Release verification, not publication authorization.** Select an existing published tag, verify the installer before executing it, and keep that exact version pinned. [current source and release status](current-version.md).

The current publication workflow is **manual-only** and requires owner review of
paired Windows upgrade/rollback and end-to-end acceptance evidence. The owner
can first run the default preparation-only mode on the exact reviewed,
protected main SHA without publishing; see the
[owner release commands](release-017-acceptance.md#owner-release-commands).
Publication requires an explicit separate dispatch. It first
checks the exact `main` revision's required push CI, builds and tests the
Windows package, and stages three validated assets:

- `udb-windows-x64.zip`
- `SHA256SUMS`
- `install.ps1`

A separate, narrowly privileged publication job checks the ZIP checksum and
installer source bytes, **attests all three assets, and verifies all three
attestations against the expected repository, workflow, `main` ref and source
commit before creating the public GitHub release**. This is not Authenticode
code signing. It does not imply that every machine or Cloudflare deployment has
been upgraded.

**After** publication, GitHub Actions verifies the published tag, the HTTPS
asset digests and a disposable Windows installation. If that last step fails,
the release may already be visible: investigate the failed workflow and do
not install or redistribute its assets until the issue is resolved.

## Verify downloaded assets

Select the already published baseline `v0.16.0`. Use PowerShell in an empty
download directory with a current GitHub CLI supporting `gh attestation`:

```powershell
$repo = "hahhjaaap/Universal-Desktop-Bridge"
$tag = "v0.16.0"
$sourceSha = gh api "repos/$repo/git/ref/tags/$tag" --jq '.object.sha'
if ($LASTEXITCODE -ne 0 -or $sourceSha -notmatch '^[a-f0-9]{40}$') {
    throw "Cannot verify the release tag source revision."
}
gh release download $tag --repo $repo --pattern "udb-windows-x64.zip" --pattern "SHA256SUMS" --pattern "install.ps1" --dir .
if ($LASTEXITCODE -ne 0) { throw "Cannot download the exact release assets." }

foreach ($asset in @("udb-windows-x64.zip", "SHA256SUMS", "install.ps1")) {
    gh attestation verify ".\$asset" --repo $repo `
        --signer-workflow "$repo/.github/workflows/one-command-release.yml" `
        --source-ref refs/heads/main --source-digest $sourceSha
    if ($LASTEXITCODE -ne 0) {
        throw "Invalid or missing build provenance for $asset."
    }
}
$shaLine = (Get-Content .\SHA256SUMS -Raw).Trim()
$actual = (Get-FileHash .\udb-windows-x64.zip -Algorithm SHA256).Hash.ToLowerInvariant()
if ($shaLine -cne "$actual  udb-windows-x64.zip") {
    throw "Published ZIP and SHA256SUMS disagree."
}
```

Run these checks on the exact tag you intend to install; do not replace the
tag with `latest` while comparing against a previously recorded SHA. A
successful attestation establishes which GitHub Actions workflow built those
specific bytes from that repository and source commit. An ordinary SHA-256
file, on its own, only checks integrity relative to the downloaded checksum.

**The current UDB Windows EXE remains unsigned by Authenticode.** An
attestation is not a Windows executable publisher signature, and an unsigned
EXE may trigger Windows trust warnings. Obtain and verify a trusted
Authenticode signer separately for a signed distribution. See
[Windows release security](release-security.md) and the
[GitHub CLI verification reference](https://cli.github.com/manual/gh_attestation_verify).

The remaining real-device release requirements and manual review are documented
in [the version/acceptance matrix](current-version.md) and
[FastPath end-to-end acceptance](fastpath-e2e-acceptance.md).

## Install the verified tag

After all checks above pass, review the downloaded installer and use the
verified tag's feed. In the attended owner terminal, run:

```powershell
$feed = "https://github.com/$repo/releases/download/$tag"
.\install.ps1 -FeedUrl $feed
```

Do not pipe an unreviewed network response directly into an interpreter.
The installer verifies archive consistency; it does not substitute for your
prior provenance and publisher checks. Stop if Windows or organizational
policy rejects the package. Do not disable security protections to install.
