# UDB Desktop Bridge — custom MCP integration

This package is a reviewed **staging example**, not an installed public
ChatGPT App Directory listing. It does not provision or deploy a relay,
authenticate the Windows owner or install itself into ChatGPT.

Use the exact URL from the verified UDB setup handoff or
`udb mcp-config`: a linked Account Fleet uses the shared account resource;
otherwise use the device-specific MCP resource. Do not reuse a fixed example
device ID for another machine.

- Transport: Streamable HTTP.
- Authentication: configured Cloudflare Access Managed OAuth / DCR.
- Requested example resource scope: udb:read.
- Owner action: approve device pairing, then complete OAuth in ChatGPT.

The package must not contain credentials, tokens or pairing secrets.
Discovery and OAuth do not grant Windows computer access. Verify actual
`bridge_status` on the selected device; Fleet uses explicit device IDs.

[Setup guide](../../docs/chatgpt-plugin-setup.md) ·
[Version/status](../../docs/current-version.md) ·
[Account Fleet](../../docs/account-fleet-mcp.md)
