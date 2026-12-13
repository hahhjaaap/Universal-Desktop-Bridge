# UDB architecture and module ownership

> **Source baseline:** UDB 0.17.0. Verify the installed Windows build and deployed Worker independently. See [version matrix](docs/current-version.md).

UDB has **one canonical Python implementation** under `src/udb/`.
The source checkout, installed wheel and frozen Windows executable use the
same code. The root-level `bridge.py` and `udb_*.py` files are
**compatibility launchers**, not independent backends. Do not duplicate logic
inside them.

## Request path

```text
ChatGPT / MCP client
       |
       v
Cloudflare HTTPS MCP endpoint (OAuth + subject/device grants)
       |
       v
Cloudflare Worker -> authenticated device WebSocket -> Windows Cloud Agent
                                                      |
                                                      v
                                                  udb.proxy
                                                      |
                    +---------------------------------+--------------+
                    |                                                |
                    v                                                v
          udb.server (Core)                           companion.runtime
                                                                     |
                                                                     v
                                                           companion.dispatch
                                                           files/jobs/browser/
                                                           desktop/documents
```

The local stdio proxy/workers are internal to the Cloud Agent; public local
stdio MCP registration is not the supported remote client transport.
`companion.extensions` is a Python **tool registry**, not a browser extension.
Deployed Cloudflare Worker, OAuth, grants and ChatGPT discovery require
separate verification.

`udb.catalog` translates/consolidates public tool schemas and `udb.registry`
publishes them. `tool_families.json` is shared with the Cloudflare gateway for
action-to-original-operation mapping. Family routing precedes the existing
permission/resource checks. The Fleet catalog is derived from the current Windows public schemas and adds explicit target selection. Check generated schemas and actual authorized discovery rather than a historical tool count.
Legacy backend aliases remain available where explicitly permitted. See [tool families](docs/tool-families.md). The companion's `dispatch.validate_catalog()` rejects schema
names that lack a handler, unexpected handlers and duplicate schemas.
`udb.proxy` owns backend routing, concurrency and response normalization.
Keep this separate from file permissions and owner approvals.

## Connection identity and Multi-PC status

Attended `udb setup` pairs each Windows device with Cloudflare. A Cloud Agent
opens an authenticated outbound WebSocket per device. The account MCP route
requires an explicit `device_id` for each machine operation and validates the
actor and live device permission. Separately, the optional local Fleet router
accepts `fleet_call(computer_id, tool, arguments)` and checks that route's
configured peer identity and tool policy. Neither route silently changes
the target machine after a failure.

The public setup uses Cloudflare. PR #145 removed the Tunnel/public HTTP
listener workflow. The former Tailscale and OpenAI Tunnel setups are historical.
The unused Tailscale listener has been removed from the current source; the
legacy outbound router remains for already-configured older peers. It does not
provision new peers or replace Cloudflare Account Fleet.


## Core policy and approval queues

- `udb.core.Agent`: stable public entry point for project registration, path
  validation, read/write proposals, audit records and diagnostics.
- `udb.core_common`: shared `PolicyError`, canonical JSON and SHA-256 helpers.
  Existing `udb.core` imports are retained for compatibility.
- `udb.core_autonomy.AutonomyMixin`: cohesive owner-only grant management and
  queued source/media/Sandbox work. These methods are inherited by `Agent`;
  they do not become new MCP or HTTP endpoints.
- `requests(status, created)` and `jobs(status)` indexes accelerate queue
  lookup on existing SQLite databases; schema initialization is idempotent.
- The owner monitor checks both queues with one indexed read. Only an immediate
  transaction may claim queued work. After the claim commits, `Agent._run_claimed`
  rechecks the relevant scope, runs once and records the outcome. Automatic
  writes hold the source lock through the audit. Media workers recheck the
  download grant and Sandbox jobs recheck the project, root and token.
- Source write proposals store full bounded new text, but only a bounded diff
  preview. Large/truncated diffs explicitly instruct local full-file review.
  Do not silently truncate approval context or bypass owner authorization.
- File listing filters unsupported binary extensions before expensive per-file
  policy checks. Visible entries pass the same protected-path validation.

## Desktop and isolation

- `udb.workspace_window.Workspace` is the primary Orbit window. `udb.manager`
  starts the application, verifies the GUI lease and provides the advanced window.
- `udb.desktop_window.DesktopWindow` shares navigation, worker signal handling,
  setup, local controls, settings and shutdown between these two views.
- `udb.manager_host`: assistant page composition and local owner-only browser,
  pause and background-session controls.
- `udb.manager_dialogs`: local source browser, connection settings, and
  owner-only approval dialogs; no remote approval API.
- `udb.ui_jobs`: bounded, purely local task metadata filtering and
  fail-closed status grouping. Search excludes scripts, logs and document text;
  filtering never changes stored jobs or permissions.
- `udb.ui_connection`: fail-closed Agent/Cloud Agent/ChatGPT status
  viewmodels. Local process observations cannot prove remote discovery;
  the GUI cannot assert ChatGPT tool discovery without a real invocation.
- `udb.manager_refresh`: status polling, project list refresh, real
  permission count updates and accessibility text for compact navigation.
- `udb.manager_widgets`: reusable Qt components, theme-aware custom-painted
  buttons and status indicators. Previous static dark constants remain as
  compatibility exports; new render paths resolve the active theme.
- `udb.ui_theme`: strict `system`/`light`/`dark` presentation preference,
  frozen light/dark tokens, Qt stylesheet/palette application and contrast
  checks. Invalid settings fall back to `system`, never interpreted as CSS.
- `udb.manager`: sidebar can collapse to 72 px while preserving all six
  routes; appearance selector lives under Connection & Settings. This changes
  only local GUI state, not project access or owner authorization.
- `udb.desktop.DesktopController.save_settings`: atomically persists only
  allow-listed GUI settings (`motion`, `autoconnect`, `theme`, `language`).
  Appearance changes cannot write credentials or issue grants.
- `udb.companion.jobs`: cancellation, task status and checkpoint lifecycle.
- `udb.companion.search`: search controller plus isolated worker entrypoint;
  `background.search_worker` remains a compatibility export.
- `udb.companion.background`: task pool, bounded transfers, uploads, copy/move
  and recovery. Tree inventory uses iterative DFS to avoid Python recursion
  limits without eagerly loading entire directories.
- `udb.desktop`: owner-side controller.
- `udb.desktop_vm` and `udb.sandbox`: Windows Sandbox orchestration.
- `udb.desktop_guest`: intentionally self-contained guest payload copied
  into an isolated Sandbox. Do not split it into imports without changing
  the guest deployment protocol and testing the resulting boundary.

## Execution and recovery

- Both Windows entry points use `desktop_control.DesktopSession` within their
  own serialized lanes. Each engine binds to one grant. A new grant starts
  with fresh window observations. Sandbox mailbox and batch actions use the
  guest dispatcher, which is packaged separately and runs inside the guest.
- Browser and desktop plans share scalar evidence checks and exclusive file
  creation in `fastpath.claim_receipt`. Each keeps its own fields, deadline,
  digest and namespace. Desktop claims and potentially mutating browser plans
  sync to disk before dispatch. Read-only browser claims close before dispatch.
  An incomplete or unreadable claim never authorizes another execution.
- Run `PYTHONPATH=src python tools/benchmark_execution.py` from the checkout
  with the project dependencies installed. To compare revisions, point
  `PYTHONPATH` at each revision's source using the same interpreter, script
  and native build. Alternate runs on the same disk. Times are medians of
  seven groups. Traced bytes are a separate single invocation. Linux RSS
  covers the benchmark process. Browser reads use a stub page with real
  receipt I/O. Desktop status uses no Windows input. Neither measures network
  latency or live ChatGPT performance.

## Browser and host lifecycle

- `udb.host_service` owns admission, session expiry and the serial mailbox. Session
  creation, resolution and browser opening have separate helpers; all remote
  operations still pass the same owner and resource checks in `dispatch`.
- `udb.browser_actions` is the explicit browser action router and shared public
  action catalog. It never dispatches arbitrary caller-supplied method names.
- `udb.host_browser` owns its private Chrome/Edge process, profile, tabs and
  browser-policy boundaries; public Browser methods remain stable.
  `udb.browser_cdp` owns serialized, bounded WebSocket request handling with
  redacted event markers and bounded ID-only main-frame/document lifecycle events;
  URLs, cookies, headers and request bodies are never retained. Uncertain commands
  are never automatically replayed.
  Browser startup keeps Chromium's normal GPU/rendering defaults; a Windows Job
  Object supplies memory/process limits and a conservative CPU hard cap.
  `udb.browser_input` implements CDP-only virtual mouse, keyboard and viewport-aware
  scroll without injecting operating-system input; `udb.browser_observation` holds
  fixed, bounded, redacting DOM read/snapshot programs. `udb.browser_dom` shares
  bounded traversal across open Shadow DOM roots and locator programs; closed
  shadow roots and iframe documents are not traversed. `wait_for` uses a page-local
  MutationObserver, coalesces mutation bursts and performs bounded 500 ms discovery
  checks for shadow roots, avoiding repeated CDP round trips.
  Page identity artwork lives in `udb.browser_identity`. Callers pass validated
  locators and data, not code.
- `udb.owned_process` owns Windows Job Object containment independently of browser
  and workspace code. `host_browser.OwnedProcess` remains a compatibility export.
- `udb.activity.EventReader` skips unchanged idle polls using database/WAL metadata,
  with a two-second forced rescan for deferred filesystem updates. It validates
  paths on every poll and holds no database handle between reads, allowing log
  replacement on Windows. One-shot callers retain `read_events`.
- CLI commands share an exception-safe settings scope. GUI refresh is divided
  into projects, host status, approvals, jobs and connection updates while
  keeping failures isolated between sections. Tree refreshes preserve selection
  and include visible grant/payload changes in their signatures.
- `udb.computer_files`: bounded streaming hashes, range reads and staged copies;
  internal binary writes and public encoded writes share the same atomic commit,
  expected-hash, recovery and path checks. No-replace copy publication precedes
  the final source recheck for moves.
- Idle approval polling takes no SQLite writer lock when there is nothing to
  expire. Job-log tail reads seek within one open file and keep normal offset
  reads compatible.
- The host mailbox backs off to a 250 ms idle polling interval and prunes stale
  replies every five seconds; stop events interrupt the wait immediately.
- Mailbox commands are claimed and handled independently. JSON reads are bounded,
  malformed envelopes are rejected before dispatch, and RPC waits use a monotonic
  deadline while command expiry remains tied to wall time.
- Failed session cleanup retains a closing record for maintenance/retry and
  rejects new actions for that session. Host/controller shutdown attempts all
  owned resources before reporting incomplete cleanup. Browser handoff state is
  reconciled against the surviving owned window after a transition failure.
- `computer_status` can report the local grant without a running host worker;
  process availability is explicitly unknown in that fallback. It issues no grant.

## GUI state versus security state

Orbit, Quick Controls, setup and the advanced window share one
`DesktopController`. Its busy flag prevents a second foreground job from
starting in another view. Preference changes are saved once and mirrored
with Qt signals blocked. Dashboard refresh counts unexpired approval requests
without loading their payloads. Only the local approval flow resolves requests.

Settings persist allow-listed language, appearance, motion and reconnect
preferences; failed writes restore the saved choice. autostart.py manages
a verified per-user startup helper. Fresh packaged profiles default to full
GUI at sign-in with opt-out; existing/custom entries remain preserved.
A headless-to-GUI handoff requires attended confirmation and a verified
graceful stop before claiming the runtime lease.

A Cloud Agent process and recent authenticated MCP proof are separate.
GUI presentation cannot manufacture an OAuth session or grant access.
Permissions invokes the attended local authorization/revocation path;
the broad current-user computer grant is unsandboxed and bounded by
the existing Windows owner policy. The advanced read-only posture views
and operation-specific approval dialogs are retained.

Native Rust acceleration remains behind Python policy, lifecycle and
permission checks. It accelerates bounded operations, not model reasoning
or all remote requests. See [desktop GUI guide](docs/gui-user-guide.md).

## Where new code belongs

1. Define the public schema in the appropriate companion schema/feature/
   extension module or in the native core server. Use `companion.tool_schema`
   for strict legacy definitions. The annotations in `udb.server_results`
   describe mutation behavior to clients. They never authorize a call.
2. Add its handler to `companion.dispatch.NATIVE_HANDLERS`, or to the
   corresponding extension/feature registry. Avoid new dispatch branches in
   `Runtime`.
3. Add regression tests for schema parity, permissions, error responses and
   recovery behavior.
4. Run `python -m pytest`, `python -m ruff check src tools tests`,
   `python tools/audit_repository.py --strict`,
   `python tools/check_import_boundaries.py`, and the Windows wheel/EXE
   smoke tests. CI now gates the entire source/tools/tests tree on Ruff.
   `python -m ruff format --check .` also runs in CI. Use `python -m ruff format .`
   before submitting formatting changes.
   The import check guards all canonical modules against eager import cycles;
   it intentionally does not treat deferred function-local imports as cycles.

## Source and distribution compatibility

Source version 0.17.0 includes the merged Orbit Desktop, first-run setup,
account-route preferences and native game hot-path improvements. Published
Windows releases, deployed Workers, OAuth, client catalogs and installed
builds remain independently versioned. See [current version](docs/current-version.md)
and [release acceptance](docs/release-017-acceptance.md).

The owner-triggered manual publication workflow requires exact-main push
CI and reviewed external acceptance, followed by package/installer checks
and asset provenance verification. Confirm current repository protection
through GitHub; never infer it from an old audit snapshot.

## Compatibility and safety

Do not remove root or `src/` shim modules solely because their text is
identical: direct source invocation and installed wheel imports both use them.
Do not delete third-party license notices, private owner state, backups,
credentials, datasets or checkpoints as part of source cleanup.

Existing security, browser and accounting PRs are separate. Integrate them
only after their CI gates and compatibility checks; no unreviewed replacement
of a running UDB installation.
