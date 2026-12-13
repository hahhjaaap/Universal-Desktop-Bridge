# HyperSpeed 2.0 — experimental UIA snapshot cache (steps 31–32)

> **Historical engineering record — not a current runbook or performance guarantee.** Original dates, experiments and observations are retained. For current behavior and release gates, see [current source and release status](current-version.md) and [documentation index](README.md).

**Status: off-by-default experimental canary; not approved for rollout.** This patch is limited to
the existing allowlisted read-only `snapshot` action. The installed UDB
instance, owner permission, persistent-worker default and Cloudflare deployment
are unchanged.

## Mechanism

`computer_uia.ps1` now supports a private, per-request
`CacheRequest` for the seven fields already included in snapshots:
name, automation ID, control type, enabled, offscreen, password flag, and
bounding rectangle. It uses the .NET `TreeWalker` overloads that explicitly
accept a `CacheRequest` and `TreeScope.Element`. Pattern availability and
pattern-specific fields remain **live** reads; no mutation mode uses the cache.

The cache is enabled only in the UDB process when a trusted local test
environment sets `UDB_UIA_SNAPSHOT_CACHE=1`. It is **off by default**.
Each request re-obtains the HWND root and verifies PID before building a new
cache. No element, selector, password value, owner grant, or cache instance
survives the request. Existing 200-row and queue bounds remain.

## Verification completed

- Windows PowerShell parser accepted the modified helper.
- Both flag values rejected a zero HWND and impossible PID.
- `git diff --check` passed on the disposable worktree.
- Independent Microsoft .NET API references confirm cache-aware
  `TreeWalker.GetFirstChild` and `TreeWalker.GetNextSibling` overloads.

## Release blockers — step 32 not complete

Before activating in any real application, compare cache **on/off** for at
least 30 runs on owned Windows GUI fixtures with 50, 500 and 1,000 controls.
Compare every emitted field and password redaction, including ControlView to
RawView fallback, removed controls, recycled HWND/PID and mutable values.
Measure p50/p95/p99, CPU/RSS, truncation and error rate. Repeat with a
consented standard editor and browser; keep this flag off for users until
results establish correctness and improvement. Synthetic rejected-HWND
microbenchmarks do not count as real GUI acceptance.

## Step 32: isolated native GUI parity gate (partial)

`tests/fixtures/uia_snapshot_form.ps1` creates its **own** Windows Forms
window with 50, 500, or 1,000 controls, including a password textbox.
It does not use a personal browser, personal desktop window, credentials,
clipboard, operating-system input injection, or UDB owner permissions.

`tools/compare_uia_snapshot_cache.py` submits the same bounded read-only
`snapshot` request to a fresh PowerShell helper with
`UDB_UIA_SNAPSHOT_CACHE=0` and `=1`. It compares **all emitted JSON
fields**, checks at least one accessible child exists and confirms that the
private password sentinel is absent. The existing 200-element output limit
still applies to fixtures with 500/1,000 controls; parity does not mean that
all 1,000 elements were returned.

The dedicated Windows GitHub Actions workflow runs a cold comparison and 30
warm comparisons per fixture size. The warm run uses separate test-owned
PowerShell workers for cache on/off, checks complete output parity on each
pair, and reports cold startup, warm p50/p95/p99, and truncation counts.

From an installed development checkout, run the warm fixture directly:

```powershell
python -m tools.compare_uia_snapshot_cache --warm --samples 30 --sizes 50 500 1000 --output reports/uia-snapshot-warm-parity.json
```

These timings describe UIA on isolated, static WinForms controls. Real-app
performance, worker CPU/working set, and dynamic UIA invalidation require
separate measurements.

### Still required before cache activation

- Repeat stable/dynamic field parity across removed controls, recycled
  HWND/PID, mutable values, and ControlView-to-RawView fallback.
- Measure at least 30 **warm** runs, memory/CPU/truncation/error rates, and
  real end-to-end task latency on consented Windows editor and browser fixtures.
- Keep `UDB_UIA_SNAPSHOT_CACHE` and `UDB_UIA_PERSISTENT` **off by default**.
  No permission grant, Cloudflare deployment, or user installation changes
  are part of this work.


## Step 33: dynamic UIA observation on a persistent worker

The Windows-only `--dynamic-warm` canary keeps the same two private UIA
PowerShell workers alive while a test-owned WinForms control changes its
accessible Name from `UDB_DYNAMIC_BEFORE` to `UDB_DYNAMIC_AFTER`. The
fixture signals only after the mutation. Each worker must observe the new
value on its next request; cached and uncached snapshots must remain
field-for-field equal. The harness rejects a stale pre-change value and
verifies that neither worker restarted during the post-change samples.

Run on Windows:

```powershell
python -m tools.compare_uia_snapshot_cache --dynamic-warm --samples 10 --sizes 50 500 1000 --output reports/uia-snapshot-dynamic-parity.json
```

This extends the static parity canary; it does not prove HWND/PID recycling,
real-application performance, or end-to-end Cloudflare latency. The cache
and persistent worker remain opt-in and off by default pending those separate
acceptance gates.
