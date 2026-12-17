# Universal Desktop Bridge (UDB)

**A Windows execution bridge for ChatGPT and other compatible MCP clients.**

Use an AI assistant to work with your own Windows files, applications, browser
and development projects through explicit owner-approved permissions. UDB
combines a Python policy/runtime layer, Rust native acceleration and a local
Qt desktop interface. It is not a hosted computer, a second ChatGPT account
or an unrestricted remote administrator.

[Download Windows release](https://github.com/hahhjaaap/Universal-Desktop-Bridge/releases) ·
[Quick start (Tiếng Việt)](docs/standalone-quickstart-vi.md) ·
[Documentation](docs/README.md) · [Security](SECURITY.md)

> **Release status:** Source on main is **0.17.0**, including Orbit Desktop.
> The published Windows baseline is **v0.17.0** (2026-12-14).
> The unified workspace update described below is unreleased. Source features do not automatically update an installed EXE,
> a Cloudflare Worker or a ChatGPT connection. See the
> [version and acceptance matrix](docs/current-version.md).

**Tiếng Việt:** UDB kết nối ChatGPT với máy Windows của bạn, hỗ trợ xử lý
tệp, Excel, terminal, trình duyệt và thao tác ứng dụng theo quyền do chủ máy
cấp. Không cần API key OpenAI riêng để dùng qua custom MCP trong ChatGPT
nếu tài khoản/workspace hỗ trợ kết nối này. Không tự cấp quyền hoặc đăng nhập
thay người dùng.

## What you can do

| Capability | How it works |
| --- | --- |
| Desktop control | Owner-authorized screenshots, input, window and UI Automation operations |
| Background browser | UDB-owned Chrome/Edge sessions, bounded DOM observation, batch/FastPath and attended login handoff |
| Files and development | Scoped project operations, current-user computer tools, terminals and guarded source edits |
| Office and accounting | Vietnamese invoice XLSX audit, separate review reports, supported document tools |
| Local AI and audio | Optional local model/workflow and audio integrations, separately configured |
| Recovery | Job state, request receipts, explicit unknown outcomes, managed update and rollback |

UDB's native engine accelerates selected capture, input and other hot paths.
FastPath reduces repeated remote round trips through bounded local action
sequences. It does **not** make ChatGPT reason at video frame rate or guarantee
real-time remote control. Background sessions do not consume the physical
mouse for supported owned-browser/workspace operations; arbitrary Windows
applications may still require the foreground desktop.

## Orbit Desktop — unified workspace

All everyday and project tools share one native Qt window in the next source update.

| Page | Purpose |
| --- | --- |
| Overview | Local readiness, connection and access summary |
| UDB Live | Sanitized tool activity and background handoffs |
| Devices | Device connection, setup and authenticated MCP verification |
| Permissions | Inspect and locally approve/revoke Windows access |
| Settings | English/Vietnamese, system/light/dark appearance, motion, startup and reconnect |

| Projects | Registered project access, source browsing and Common Room |
| Approvals | Inspect exact proposed changes before deciding locally |
| Jobs | Search job metadata, inspect logs/scripts and stop owned Sandbox sessions |
| Computer | Private browser handoff, background sessions and resources |

The former Advanced window has been removed. Its functions are pages in Orbit;
Quick Controls remain an optional compact companion. New packaged
profiles default to opening the full window at Windows sign-in with a
disclosed opt-out. Existing choices and custom startup entries are preserved.
See the [GUI guide](docs/gui-user-guide.md).

## Install on Windows x64

The managed Windows package bundles Python and the required runtime workers.
No Python, Node.js, Git or administrator access is required to run it.

1. Select a **published** tag on [GitHub Releases](https://github.com/hahhjaaap/Universal-Desktop-Bridge/releases).
2. Download and verify the exact tag's ZIP, SHA256SUMS and installer using the
   [release verification procedure](docs/release.md). Review the installer
   before executing it. The current unsigned Windows channel is not an
   Authenticode-signed consumer distribution.
3. Run the verified installer in your own Windows terminal. Use its
   -FeedUrl parameter to select the same verified release tag rather than
   silently switching to latest. Alternatively use the verified portable ZIP.
4. Open UDB from Start or double-click the portable executable.

The managed installer keeps application files under
`%LOCALAPPDATA%\Programs\UDB` and owner data under
`%LOCALAPPDATA%\UniversalDesktopBridge` by default. A portable ZIP does not
automatically register Start Menu shortcuts.

## Connect to ChatGPT

The following describes the 0.17 setup source and requires an already
provisioned, approved Cloudflare relay. Hosted public self-service enrollment
and App Directory publication are not established by this source.

1. Open **Connect** (or **ChatGPT setup** to resume), or run `udb setup`
   on the Windows machine.
2. Sign in to the Cloudflare Access protected approval page. Compare the
   device fingerprint and approve that specific device.
3. UDB stores its device credential in Windows Credential Manager and starts
   or reuses the Cloud Agent.
4. Choose **Copy MCP address** and **Open ChatGPT**. For the first connection,
   add the exact custom MCP resource in ChatGPT and personally approve OAuth.
5. Invoke `bridge_status` in that ChatGPT connection. If using Account Fleet,
   call `list_devices` first and include the intended `device_id`.
6. Approve additional computer or background permissions locally only as needed.

Existing pairings are reused. An Agent heartbeat, an OAuth sign-in and actual
MCP tool access are different checks. If the relay has not enabled enrollment,
contact its operator; do not bypass Access or reuse another PC's credential.

### One connection, multiple computers

```mermaid
flowchart TD
    C["ChatGPT / MCP client"] -->|HTTPS + OAuth| W["Cloudflare Worker + owner index"]
    A["Windows A · UDB Agent"] -->|Outbound WebSocket| W
    B["Windows B · UDB Agent"] -->|Outbound WebSocket| W
    W -.-> P["Account, device and tool authorization"]
```

When Account Fleet is explicitly provisioned and verified, one
`/v1/account/mcp` resource serves the owner's linked devices. Every
machine operation requires an explicit device ID. Otherwise use the
individual device endpoint. The authoritative URL is the one shown in the
verified setup handoff or `udb mcp-config`; never invent a new URL.

[Automatic setup and recovery](docs/automatic-setup.md) ·
[Account Fleet](docs/account-fleet-mcp.md) ·
[Pairing checklist](docs/pairing-checklist-vi.md) ·
[ChatGPT connection](docs/chatgpt-plugin-setup.md) ·
[Claude connection](docs/claude-connector-setup.md)

## Everyday commands

| Command | Purpose |
| --- | --- |
| `udb gui` | Open the local desktop workspace |
| `udb setup` | Run or resume attended device setup |
| `udb setup --status` | Read-only setup diagnostics |
| `udb start` / `udb stop` | Start / stop headless UDB |
| `udb status --json` | Inspect local runtime status |
| `udb doctor --cloud --json` | Diagnose Windows and Cloudflare readiness |
| `udb live` / `udb live --gui` | Observe metadata-only activity |
| `udb version --json` | Inspect build identity |
| `udb tools` | Inspect the installed catalog |
| `udb update --check` | Check the published release without installing |
| `udb help vi` / `udb help advanced` | Vietnamese help / full command reference |

Run managed updates and rollback from an attended local terminal outside
UDB's own active tool jobs. Keep backups of owner data; rolling back binaries
does not restore all application state. See [CLI migration](docs/cli-migration.md)
and [troubleshooting](docs/remote-device-troubleshooting.md).

## Choose the right execution mode

| Use case | Recommended path |
| --- | --- |
| Web pages and form workflows | [Owned browser and FastPath](docs/windows-workflows.md) |
| Visible Windows applications or games | [Windows control](docs/windows-control-tools.md), [desktop FastPath](docs/host-desktop-fastpath.md) |
| Invoice XLSX review | [Accounting Work Tools](docs/accounting-worktools.md) |
| Local models and audio | [Local AI](docs/local-ai.md), [Local Audio](docs/local-audio.md) |
| Shared discussions and tasks | [Common Room example](examples/chatgpt-workspace/README.md) |
| Tool schemas and migration | [Tool families](docs/tool-families.md) |

The default private browser is separate from personal Chrome. It does not
silently attach to the user's signed-in browser. Use the attended browser
handoff to sign in. Opening a visible Chrome tab or opening ChatGPT is not
proof of login or consent. No browser extension is required by the current
owned-browser workflow.

## Security and control

- Cloudflare Access/OAuth, per-device credentials, per-operation grants and
  Windows permission checks are independent. Catalog visibility is not permission.
- Current-user computer access is unsandboxed, not elevated by UDB, and requires
  attended local approval. Background and source-edit scopes are separate.
- Use local pause, disconnect and revoke controls. A pause of physical input
  does not cancel every background job.
- Inspect unknown outcomes before retrying. UDB must not silently replay
  mutations or route them to another device.
- Relayed requests and responses may be processed by Cloudflare and the AI
  service. UDB is not end-to-end encrypted against those service providers.

Read [SECURITY.md](SECURITY.md) and [PRIVACY.md](PRIVACY.md) before enabling
access. The public hosted rollout, independent security assessment and signed
distribution have separate acceptance gates.

## Build and contribute

Development requires Python 3.11+; Windows is required for native desktop
and frozen EXE acceptance. Pure Python source and wheel builds have a
fallback for native acceleration. The Windows Qt source pin is
`PySide6-Essentials==6.12.1`.

```powershell
python -m pip install -e ".[office,dev]"
python -m ruff check src tools tests
python -m ruff format --check .
python tools/audit_repository.py --strict
python tools/check_import_boundaries.py
python -m pytest
```

For an optional native source build, use `python tools/build_native.py`.
Windows standalone builds require stable Rust 1.88+ and the matching C
toolchain (MSVC for the standard Windows target).

```powershell
python -m pip install ".[office,freeze]"
python tools/fetch_build_assets.py
udb build --exe
python tools/check_frozen.py dist/udb.exe
```

Build helpers are SHA-256 pinned; retain the third-party notices. CI is not
publication approval. See [contributing](CONTRIBUTING.md),
[maintainers](docs/maintainers.md), [release acceptance](docs/release-017-acceptance.md)
and [architecture](ARCHITECTURE.md).

| Path | Role |
| --- | --- |
| src/udb/ | Canonical Python runtime, policy, UI and MCP tools |
| native/ | Rust acceleration |
| cloudflare/ | Relay, Access integration and staging controls |
| tools/ | Build, verification and developer utilities |
| tests/ | Regression suites |
| docs/ | Current guides, operator references and historical evidence |

**License:** [MIT](LICENSE). Third-party components retain their own licenses.
