# Orbit Desktop — local Windows GUI

> **0.17 candidate source.** Check your installed build with `udb version --json`.
> The published Windows baseline and source version are listed in
> [current-version.md](current-version.md).

## Open the interface

Open UDB from Windows Start, double-click the packaged EXE, or run `udb gui`.
Orbit Desktop is the default full window. Quick Controls are available from
the workspace and system tray when supported. The advanced six-page manager
is still available through Advanced tools.

If a windowless manager is already running, UDB asks whether to open the
full window or keep the existing session. Confirm a handoff only after
reviewing its effect on owned tasks. It waits for a verified graceful stop
before acquiring the runtime lease. A failed or uncertain stop leaves the
existing manager in control. Independently started Cloud Agents are not stopped.

## Pages and shortcuts

| Page | Vietnamese | Purpose |
| --- | --- | --- |
| Overview | Tổng quan | Local connection, access summary and safety controls |
| UDB Live | UDB Live | Recent sanitized calls, states and metadata |
| Devices | Thiết bị | Connect, resume ChatGPT setup, verify the pairing |
| Permissions | Quyền truy cập | Inspect local grants, approve or revoke as owner |
| Settings | Cài đặt | Language, appearance, motion, startup and reconnect |

Ctrl+1 through Ctrl+5 select these pages. Ctrl+Shift+L opens UDB Live.
The separate managed Start Menu Live shortcut uses Ctrl+Alt+U.
The advanced manager retains its own page shortcuts and project controls.

## Setup and status

Use **Connect** on a new profile and **ChatGPT setup** to resume.
Follow the [attended setup guide](automatic-setup.md). A local worker heartbeat,
a running Cloud Agent and a verified authenticated MCP call are separate
signals. Fresh authenticated evidence expires; previous evidence is not
displayed as a permanently verified session. The relay cannot independently
identify the ChatGPT application solely from a client name. Verify an actual
read-only call from your intended ChatGPT connection.

## Appearance and startup

Settings supports English/Vietnamese and system/light/dark appearance.
Reduced motion disables nonessential transitions. Changes persist in bounded
local GUI preferences; failed saves return the controls to the saved value.
System appearance changes are applied when supported by Qt.

New packaged profiles open the full GUI at Windows sign-in by default with
a disclosed opt-out. Disable it in Settings or setup. Existing/custom
startup entries are preserved; an existing verified UDB background entry
can be converted explicitly. Reconnect is a separate saved preference.
Disconnect disables automatic reconnect. Opening the interface, switching
theme or enabling startup does not grant permissions.

The layout adapts to smaller windows; test the actual Windows display
scaling, keyboard and high-contrast settings before claiming accessibility
conformance.

## Local permissions and safety

A broad current-user computer grant enables unsandboxed file, execution and
desktop operations without UDB elevation. Approve it only on the Windows
machine using the attended confirmation dialog (type ALLOW COMPUTER) or
`udb --access computer`. The ordinary grant expires after eight hours.
Revoke it through the local UI or `udb revoke-access`. Background browser
access, project scopes and source-edit approval are separate.

Use the local Windows pause control for physical input. Pause does not stop
every background browser, terminal or Sandbox job. Disconnect stops the
paired connection; revocation removes the corresponding permission. Use
explicit background-session closure or stop controls for their own resources.
Unknown local status is not a verified green result.

## Activity and owned-browser handoff

UDB Live is metadata-only. A returned RUNNING call means a background handoff,
not verified job completion. Use the specific job/status tool for its state.
Sanitized exports can still reveal activity patterns; inspect before sharing.
Use the browser login handoff controls in Quick Controls or advanced tools
to log into UDB's owned browser yourself and return it to AI control. Refresh
session/tab observations after handoff. Do not confuse this with OAuth for
the MCP connection.

## Advanced tools

The retained manager provides Projects, AI Permissions, Progress, Protection,
Connection and Computer pages. Use them for registered projects, pending
operation-specific approvals, job details, and the Common Room integration.
Project approval payloads and untrusted document text are not authorization.
Common Room uses an existing authorized project database; it does not
automatically run project code or authenticate chat identities.

See [Windows workflows](windows-workflows.md), [compact controls](compact-controls.md)
and [security policy](../SECURITY.md). The older enterprise GUI roadmap is
[historical design evidence](gui-enterprise-roadmap.md), not current navigation.
