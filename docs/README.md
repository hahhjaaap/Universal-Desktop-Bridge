# UDB documentation — source 0.17.0

The user-facing guides below describe the candidate source. Published Windows
builds, installed executables, relay deployment, ChatGPT OAuth and local
permissions must be checked separately. Start with the version matrix.

The historical engineering records preserve their original evidence and
are not current setup instructions. Operator references require an explicitly
approved environment; no document authorizes a production deployment.

## Start here

- [Attended device setup and ChatGPT authorization](automatic-setup.md)
- [Connect UDB to ChatGPT](chatgpt-plugin-setup.md)
- [Connect UDB to Claude](claude-connector-setup.md)
- [Compact local controls](compact-controls.md)
- [Current UDB source and Windows release](current-version.md)
- [Orbit Desktop — local Windows GUI](gui-user-guide.md)
- [Checklist thiết lập UDB ↔ Cloudflare ↔ ChatGPT](pairing-checklist-vi.md)
- [Troubleshoot UDB connections](remote-device-troubleshooting.md)
- [Hướng dẫn cài đặt và kết nối UDB](standalone-quickstart-vi.md)

## Tools and user workflows

- [Accounting-first Work Tools (UDB spreadsheet)](accounting-worktools.md)
- [Identify the running UDB build](build-identity.md)
- [UDB command-line simplification and safe migration](cli-migration.md)
- [UDB: multi-window desktop workflows with verified identity](desktop-multiwindow-workflows.md)
- [Host Desktop FastPath — owner-controlled Windows workflow (experimental)](host-desktop-fastpath.md)
- [Local AI (PolyStrata)](local-ai.md)
- [Local Stable Audio API](local-audio.md)
- [Compact tool families and compatibility](tool-families.md)
- [Windows control tools](windows-control-tools.md)
- [Browser and Windows workflows](windows-workflows.md)
- [ChatGPT Common Room](../examples/chatgpt-workspace/README.md)

## Release, security and maintenance

- [UDB architecture and module ownership](../ARCHITECTURE.md)
- [Contributing to Universal Desktop Bridge](../CONTRIBUTING.md)
- [UDB data-flow and privacy disclosure](../PRIVACY.md)
- [Security policy and private vulnerability reporting](../SECURITY.md)
- [FastPath end-to-end acceptance](fastpath-e2e-acceptance.md)
- [Owner maintenance checklist](maintainers.md)
- [UDB 0.17.0 release acceptance checklist](release-017-acceptance.md)
- [UDB 0.17.0 Windows release notes](release-notes.md)
- [Windows release trust and signing](release-security.md)
- [Verify a Windows release](release.md)
- [Repository security enforcement](repository-security.md)

## Operator-only Cloudflare and integration references

- [Staging gateway: source and deployment](../cloudflare/STAGING-OPERATIONS.md)
- [UDB account fleet MCP (opt-in)](account-fleet-mcp.md)
- [Cloudflare Access Managed OAuth (UDB read-only experimental MCP)](cloudflare-access-managed-oauth.md)
- [Cloudflare Access issuer-qualified principals (optional staging pilot)](cloudflare-access-stable-principal.md)
- [Staging-only authenticated MCP discovery while Windows is offline](cloudflare-edge-offline-discovery.md)
- [UDB Cloudflare OAuth MCP gateway (read-only P0 foundation)](cloudflare-oauth-mcp.md)
- [Cloudflare owner-gated tool catalog (opt-in)](cloudflare-owner-tools.md)
- [Project reads through Cloudflare: deployment and acceptance](cloudflare-project-read-acceptance.md)
- [Optional strict validation of legacy read grants](legacy-read-grants-strict-mode.md)
- [Owner → tenant → device → read capability: security boundary (P0-A)](owner-device-isolation.md)
- [P0-B owner-attended staging acceptance checklist](p0b-staging-acceptance-evidence.md)
- [Đăng ký UDB máy mới không cần mã mời (Private Enrollment)](private-device-enrollment-vi.md)
- [Render: optional independent read-only UDB observer](render-observer.md)
- [Opt-in shared worker for read-only bridge status](shared-status-proxy.md)
- [Offline synthetic fixture for Cloudflare scoped-read acceptance](staging-fixture.md)
- [UDB Desktop Bridge — custom MCP integration](../integrations/chatgpt-plugin/README.md)

## Security design / threat models

- [Batch-scoped UIA helper (PR #228)](threat-models/batch-uia-helper.md)
- [Owned browser FastPath DAG (PR #209)](threat-models/browser-fastpath-dag.md)
- [ChatGPT desktop UI text](threat-models/desktop-chatgpt-ui.md)
- [Verified desktop window references (PR #229)](threat-models/desktop-window-references.md)
- [Device task scheduler (PR #227)](threat-models/device-task-scheduler.md)
- [Fused browser action and post-observation (PR #230)](threat-models/fused-browser-observation.md)
- [Scheduler-capable relay lanes (PR #231)](threat-models/relay-resource-lanes.md)
- [Short and terminal click observation (PRs #233 and #243)](threat-models/short-click-observation.md)
- [Visual frame verification (PR #232)](threat-models/visual-frame-verification.md)

## Historical engineering evidence and design proposals

Do not run old deployment or migration instructions directly. Retain the original benchmark scope, version and date.

- [WS14 execution feature audit](audits/execution-features.md)
- [WS13 relay and enrollment audit](audits/relay-and-enrollment.md)
- [Branch inventory](audits/stale-branches.md)
- [Browser batch: inspected terminal fast click](browser-batch-terminal-click.md)
- [Click hot path: fuse origin observation into locator probe](browser-click-origin-fusion.md)
- [Browser click latency: bounded navigation observation](browser-fast-click-observation.md)
- [Browser form and link regressions](browser-form-regressions.md)
- [Faster owned-browser command admission on Windows](browser-host-inbox-wake.md)
- [Reply-side notification for owned browser RPCs](browser-reply-wake.md)
- [Chrome read observation: bounded visibility scan](chrome-bounded-dom-observation.md)
- [Chrome performance: reuse the first owned tab](chrome-initial-target-reuse.md)
- [UDB Cloud optimization audit (2026-11-02)](cloud-optimization-audit.md)
- [Bounded Cloud RPC workers (Windows Auto candidate)](cloud-worker-budget.md)
- [UDB staging – ChatGPT / Cloudflare Managed OAuth interoperability](cloudflare-managed-oauth-chatgpt-resource.md)
- [UDB Cloudflare relay — historical P0 prototype notes](cloudflare-relay-prototype.md)
- [Dedicated Cloudflare staging deployment for TD-02 (#94)](cloudflare-staging-deployment.md)
- [Graceful Cloud LocalProxy shutdown (onefile extraction hygiene)](graceful-cloud-stdio-shutdown.md)
- [UDB Enterprise Desktop UI — historical design and delivery roadmap](gui-enterprise-roadmap.md)
- [UDB host mailbox performance and safety (separate change)](host-mailbox-optimization.md)
- [HyperSpeed browser: fuse action + observation in one MCP request](hyperspeed-browser-inline-observation.md)
- [HyperSpeed 2.0: guarded desktop batch (experimental)](hyperspeed-desktop-guarded-batch.md)
- [UDB HyperSpeed 2.0 — foundation steps 01–10](hyperspeed-steps-01-10.md)
- [UDB HyperSpeed 2.0 — FastPath steps 11–20](hyperspeed-steps-11-20.md)
- [HyperSpeed 2.0: Windows UI Automation worker (21–30)](hyperspeed-steps-21-30.md)
- [HyperSpeed 2.0 — experimental UIA snapshot cache (steps 31–32)](hyperspeed-steps-31-32.md)
- [UDB end-to-end stage trace analysis](hyperspeed-trace-analysis.md)
- [HyperSpeed — UI Automation reuse inside a desktop batch](hyperspeed-uia-batch.md)
- [UDB Connect — legacy one-time setup design](managed-one-click-connect.md)
- [UDB whole-system optimization audit — 2026-11-14](optimization-audit-2026-11-14.md)
- [Runtime costs and maintenance](performance.md)
- [UDB public-release readiness plan (proposal)](public-release-plan.md)
- [Project simulation and fault injection](simulation-report.md)
- [System-level simulation and Windows browser fixture reliability](system-simulation.md)
- [Kiểm kê và đề xuất hoàn tất 100 tối ưu từng công cụ UDB](udb-100-tool-optimization-inventory.md)
- [UDB 100-step roadmap: implementation group 51–60](udb-optimization-steps-51-60.md)
- [UDB optimization program — implementation proposal 61–70](udb-optimization-steps-61-70.md)
- [UDB per-tool optimization group 71–80](udb-optimization-steps-71-80.md)
- [UDB 100-step optimization roadmap — implementation group 81–90](udb-optimization-steps-81-90.md)
- [UDB 100-step roadmap — proposed optimizations 91–100](udb-optimization-steps-91-100.md)
- [Read-only UIA snapshot payload-size canary](uia-payload-size-canary.md)
- [Windows pytest shutdown investigation](windows-pytest-shutdown.md)
- [Windows startup layout candidate](windows-startup-candidate.md)
