# Connect UDB to ChatGPT

> **0.17 source guide; deployment-dependent.** The private custom MCP route
> is separate from a public App Directory submission. Verify the installed
> client and deployed Access/Worker configuration independently.

## Owner workflow

1. On the intended Windows PC open UDB Connect or run `udb setup`.
2. Complete the separate Cloudflare Access device approval if needed. Compare
   the device fingerprint, then approve. Never copy a pairing credential.
3. Use the exact MCP URL displayed by the setup handoff. A verified Fleet
   link uses `/v1/account/mcp`; otherwise use the device-specific resource.
   `udb mcp-config` follows the saved verified route.
4. In ChatGPT, add a custom MCP server if your account/workspace supports
   this feature, using Streamable HTTP and the configured OAuth flow.
   Complete user sign-in and consent. Reuse an existing matching connection.
5. Verify a read-only `bridge_status` call. In Fleet mode, first call
   `list_devices` and pass the selected device_id.
6. Approve any additional Windows access locally. A read-only scope or
   visible tool schema is not permission to execute an owner operation.

No OpenAI API key is required for the ChatGPT custom MCP connection itself.
There is no supported automatic plugin installation or OAuth-consent bypass.

## Operator configuration

Use a Cloudflare Access Managed OAuth application protecting the exact MCP
resource and a separate Access audience for browser device approval. The
staging OAuth profile uses Dynamic Client Registration and PKCE. The
historically reviewed ChatGPT callback patterns were
`https://chatgpt.com/connector/oauth/*` and
`https://chatgpt.com/connector_platform_oauth_redirect`. Claude custom
connectors additionally require the exact callback
`https://claude.ai/api/mcp/auth_callback`; see
[Connect UDB to Claude](claude-connector-setup.md).
Reconfirm the callback requirements of the actual client before deployment.
Never broaden an Access policy merely to pass discovery.

See [automatic setup](automatic-setup.md) and [Account Fleet](account-fleet-mcp.md)
for the flag, identity and rollout requirements. The package in
[integrations/chatgpt-plugin](../integrations/chatgpt-plugin/README.md)
is a staging example, not a public directory listing or a universal endpoint.

## Verify and troubleshoot

From an approved source checkout, the preflight supports either
`--relay YOUR_REVIEWED_RELAY --device-id YOUR_DEVICE_ID` or
`--relay YOUR_REVIEWED_RELAY --account-fleet` with
`python tools/check_chatgpt_oauth.py`.
The default checks are read-only. The optional --register-client action
registers a disposable OAuth client; use only with separate operator approval.
Public metadata, a 401 challenge and successful DCR are not evidence of
user consent or a live Windows call.

If a connection is shown as Connected but calls fail, verify the actual
catalog and read-only call, the correct target, local Agent and current
permissions. Refresh/reconnect through supported ChatGPT controls when
needed. See [remote diagnostics](remote-device-troubleshooting.md).
