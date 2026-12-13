# Troubleshoot UDB connections

> **0.17 source guide.** Inspect the installed build and deployed relay
> separately; a source merge is not an installed update.

UDB requires an online Windows PC with its approved Cloud Agent running.
Start with read-only commands in the owner terminal:

```powershell
udb version --json
udb status --json
udb setup --status
udb doctor --cloud --json
udb tools
```

These observations do not replace an actual authenticated MCP invocation.
Diagnostic-only setup flags do not create enrollment or grants.

| Symptom | Check | Safe next action |
| --- | --- | --- |
| PC is unpaired | Device setup and enrollment provisioning | Open attended setup; contact operator if disabled |
| Agent is stopped/offline | Windows runtime, power/network and saved connection | Start or reconnect using existing valid pairing |
| OAuth fails | Exact resource, Access app, issuer/audience and session | Reauthenticate using the supported ChatGPT flow |
| Connected but no tools | Client discovery/allowlist and connection selection | Refresh/reconnect; inspect catalog |
| Tool denied | Target, relay grant and local Windows scope/expiry | Owner reviews permissions locally |
| Wrong device or duplicate display names | Explicit device_id and owner binding | Select the intended ID; never fallback |
| Call times out | Receipt, job status and actual target state | Inspect before another mutation |

For a paired device, inspect the URL from the verified setup handoff or
`udb mcp-config`. Fleet mode uses the shared account MCP URL only after
verified linking; per-device mode uses its own URL. Never paste Cloudflare
URLs into the retired Tunnel setup or reuse another machine's token.

A green /health response, a running Cloud Agent, a Connected label and a
successful `bridge_status` invocation are different signals. Confirm the
last one from the actual ChatGPT conversation. Check the version and
readiness fields, then use an independently authorized read-only fixture.
A fixed client tool allowlist cannot be expanded by a catalog refresh alone.

## After update, reboot or a lost connection

Check the exact installed build and saved startup/reconnect preferences.
In the 0.17 GUI, Settings manages sign-in startup separately from reconnect.
Existing user choices are preserved. Reconnect cannot renew an expired
Windows grant. Owner approval is required to repair revoked credentials.

Stop issuing new mutations after an uncertain update; inspect the installed
release and logs first. Rollback only in an attended local terminal outside
the running UDB tool job, after verifying the retained previous artifact.
Never delete pairing or Credential Manager state as a routine troubleshooting
step. See [release verification](release.md) and [setup recovery](automatic-setup.md).

Collect only redacted diagnostics for support. Never publish access tokens,
device credentials, raw document bodies, private paths or personal logs.
