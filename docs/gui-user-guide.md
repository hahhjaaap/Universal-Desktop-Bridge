# Orbit Desktop — local Windows GUI

> **Unreleased unified workspace update after v0.17.0.** Check the installed
> version and revision with `udb version --json`; this page describes the new source.
> The published Windows baseline and source version are listed in
> [current-version.md](current-version.md).

## Open the interface

Open UDB from Windows Start, double-click the packaged EXE, or run `udb gui`.
Orbit Desktop is the default full window. Quick Controls are available from
the workspace and system tray when supported. Projects, approvals, jobs and
computer controls are pages in the same window. There is no separate Advanced
manager or second connection owner.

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
| Projects | Dự án | Registered folders, source access, autonomy and Common Room |
| Approvals | Phê duyệt | Review exact proposed changes before local approval |
| Jobs | Công việc | Job search, status, output, approved scripts and owned-session stop |
| Computer | Máy tính | Private browser handoff, sessions and resource state |

Ctrl+1 through Ctrl+9 select the pages in this table. Ctrl+Shift+L opens UDB
Live; Ctrl+Shift+F opens job search. The separate managed Start Menu Live
shortcut uses Ctrl+Alt+U. On short screens, the sidebar scrolls and keeps
Settings accessible. Changing language preserves the selected project, request,
job, search/filter and job tab. A language rebuild waits for an active local
operation to finish so its callbacks retain their controls.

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

Content retains its natural height and scrolls instead of compressing labels.
Toolbars stack when their labels need more room. A shared window header keeps
Windows-access scope and desktop pause visible on every page. The Computer
page also keeps its pause/resume/stop buttons outside the scrolling body.
Source and frozen acceptance checks launch separate Qt processes at 100%,
125%, 150% and 175% scale and verify actual device-pixel ratios. These checks
cover compact layouts, both languages/themes, and exact-change review; they
do not establish accessibility conformance or every user's desktop setup.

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
Use the browser login handoff controls in Quick Controls or the Computer page
to log into UDB's owned browser yourself and return it to AI control. Refresh
session/tab observations after handoff. Do not confuse this with OAuth for
the MCP connection.

## Project tools in the workspace

Use Projects for registration, revocation, scoped autonomy, source browsing and
Common Room; Approvals for pending operation-specific changes; and Jobs for
logs, scripts, search and sanitized activity exports. Project protection and
media autonomy are in Permissions. Devices includes the public Cloudflare
check, safe diagnostic-command copy, invitation pairing and ChatGPT settings.

These pages share the same language, theme, controller and action guard.
A read failure clears stale actionable status. Local Windows-access grants
remain distinct from project protection and background browser permission.
Project approval payloads and untrusted document text are not authorization.
Common Room uses an existing authorized project database; it does not
automatically run project code or authenticate chat identities.

See [Windows workflows](windows-workflows.md), [compact controls](compact-controls.md)
and [security policy](../SECURITY.md). The older enterprise GUI roadmap is
[historical design evidence](gui-enterprise-roadmap.md), not current navigation.
