# Unified Orbit workspace update

This is an unreleased source update after v0.17.0. It retains PySide6/Qt and
the existing controller, pairing, runtime and permission boundaries.

## Problem and change

The v0.17.0 Advanced button opens a separate six-page manager. It has different
navigation and Vietnamese-only presentation. Several pages use an unscrollable
vertical layout; when available height is small, their labels and controls can
compress and overlap.

The update removes that manager and its separate host/refresh modules. All
functions live inside one Orbit window:

| Previous function | Current location |
| --- | --- |
| Register/revoke projects, source and Sandbox autonomy, Common Room | Projects |
| Proposed file, Sandbox and media operations | Approvals |
| Job search, output, scripts, Sandbox stop and sanitized activity export | Jobs |
| Protected roots, scoped-access posture and media autonomy | Permissions |
| Pairing, public checks, diagnostics and ChatGPT settings | Devices |
| Browser login/return, private sessions, resources and emergency controls | Computer |
| Theme, language, motion, GUI at sign-in and saved reconnect | Settings |

`manager.MainWindow(home, controller)` remains a compatibility constructor for
Orbit. The old Advanced route maps into this same window. Quick Controls,
source/approval dialogs and Common Room are task-specific companion dialogs,
not alternate managers or process owners.

## Layout and behavior

Pages use natural content height inside scroll areas. Action rows adapt to
available width; headers and descriptions wrap. The full window supports a
720 × 390 logical-pixel viewport. The compact controls keep emergency and
Open UDB buttons visible at 440 × 390. Windows access is visible in the shared
header, including its unsandboxed scope when enabled.

English/Vietnamese and system/light/dark appearance apply throughout the
workspace and its review dialogs. Language changes preserve selections,
search/filter and the job tab; they wait for an active local operation before
rebuilding controls. Failed preference writes restore the saved state. Job
refresh still avoids rereading completed, unchanged output files.

All permission mutations remain attended local actions. Viewing pages,
changing language or theme, or selecting GUI startup does not grant access.
Protected project paths do not limit a separately granted full Windows scope.
Unknown status clears stale actionable UI. Invitation failures retain
uncertain-outcome recovery instructions and are never replayed automatically.

## Verification

Run the normal contributing checks and the GUI matrix:

```sh
python tools/check_gui_scaling.py --preview-dir gui-previews
python tools/check_gui_scaling.py --executable dist/udb.exe --preview-dir frozen-previews
```

The tool starts a new process for each `QT_SCALE_FACTOR` (1, 1.25, 1.5, 1.75)
before QApplication creation and asserts the actual pixel ratio. Windows CI
prepares a 1920 × 1080 physical desktop using the built-in ServerCore
display-resolution cmdlet on disposable GitHub-hosted runners only. Both
native and frozen checks still require the exact 720 × 390 logical client
area, with room for Windows decorations. A 1024 × 768 physical desktop at
150% or 175% cannot provide that width; such smaller logical desktops are
outside this full-window acceptance matrix, not silently passed or skipped.
Local validation requires sufficient display area and never changes display
settings automatically. The source and frozen Windows CI gates exercise all
pages, compact/wide layouts, both
languages/themes, sanitized activity, real synthetic proposals, no second
manager, local pause, and absence of new grants or child processes. Tests use
disposable profiles and never modify an installed user's configuration.

The full Windows package/regression gate, managed update/rollback and exact
commit CI remain required. These checks do not establish real sign-in/reboot,
production relay provisioning, or a new release's publication.

## Compatibility and rollback

No data migration, pairing change, grant change, autostart-policy change or MCP
schema change is included. The installed v0.17.0 executable remains unchanged.
Reverting the GUI update restores the prior source UI without a data rollback.
Publish/install a future version through the existing reviewed release and
managed-installer flow; do not replace a live executable with development files.
