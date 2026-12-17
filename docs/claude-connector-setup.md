# Connect UDB to Claude (remote MCP custom connector)

> **0.17 source guide; deployment-dependent.** Uses the same relay, Access
> application, OAuth flow and Windows permissions as the ChatGPT connection.
> No Windows rebuild and no Worker code change is required.

Claude custom connectors (claude.ai, Claude Desktop, Cowork and the mobile
apps) connect from Anthropic's cloud, not from your PC. They use the same
standards as ChatGPT:

| Step | Standard | UDB component |
| --- | --- | --- |
| 401 + `WWW-Authenticate` with `resource_metadata` | RFC 9728 | Cloudflare Access edge |
| Protected resource metadata (exact resource, one issuer) | RFC 9728 | Worker + Access |
| Authorization server metadata | RFC 8414 | Access team domain |
| Dynamic Client Registration | RFC 7591 | Access `/cdn-cgi/access/oauth/registration` |
| Authorization code + PKCE S256 + `resource` | OAuth 2.1, RFC 8707 | Access |
| Opaque token → signed `Cf-Access-Jwt-Assertion` | Access Managed OAuth | Worker verifies RS256, issuer, audience, expiry, identity |
| Streamable HTTP MCP `2025-03-26` … `2025-11-25`, `2026-07-28` | MCP | Worker + Windows agent |

The relay root intentionally has **no** `/.well-known/oauth-authorization-server`
(HTTP 404). The relay is a resource server only; the authorization server
is the Access team domain named in the resource metadata.

## One-time operator change: allow Claude's callback

Access only registers DCR clients whose redirect URI is in the protecting
application's **Managed OAuth → Allowed redirect URIs**. Claude's official
callback is exactly:

```
https://claude.ai/api/mcp/auth_callback
```

Without it, registration fails with
`400 invalid_redirect_uri: redirect_uri is not allowed by the account configuration`
and Claude shows "couldn't register with the login service".

Add that exact URI (no wildcard) to **each** Access application protecting a
UDB MCP resource you will connect (`/v1/account/mcp` and/or
`/v1/devices/DEVICE_ID/mcp`). Keep the existing ChatGPT entries. Do not turn
on *Allow localhost/loopback clients* for this: Claude's web connectors do
not need it.

**Dashboard:** Zero Trust → Access controls → Applications → *UDB MCP app* →
Edit → Advanced settings → Managed OAuth → Allowed redirect URIs → add the
URI → Save.

**API (with backup and rollback):** use a token limited to
*Access: Apps and Policies Write* on the UDB account.

```powershell
$env:CLOUDFLARE_API_TOKEN = "<token>"   # never commit or paste into chat
python tools/access_oauth_redirects.py show --account-id ACCOUNT_ID --host RELAY_HOST
python tools/access_oauth_redirects.py add --account-id ACCOUNT_ID --app-id APP_ID --client claude --backup access-app-APP_ID.json
python tools/access_oauth_redirects.py add --account-id ACCOUNT_ID --app-id APP_ID --client claude --backup access-app-APP_ID.json --apply
```

The first `add` is a dry run. `--apply` writes the full original application
to the backup file first and then changes only `allowed_uris`.

Rollback:

```powershell
python tools/access_oauth_redirects.py restore --backup access-app-APP_ID.json --apply
```

or remove the Claude URI in the dashboard. Existing ChatGPT clients, tokens,
pairings and device identity are unaffected either way.

## Verify before connecting Claude

```powershell
python tools/check_chatgpt_oauth.py --relay RELAY --account-fleet --client claude --register-client
```

(or `--device-id DEVICE_ID`). Expected: `"dcr": "registered_callback_validated"`,
`"oauth_authorization": "redirects_to_login"`, `"wrong_resource": "denied"`.
It registers one disposable public client and never requests a token.

## Owner workflow in Claude

1. Get the exact MCP URL from `udb mcp-config` (or `mcp.json` next to the
   installed application). Use the same URL ChatGPT uses.
2. Claude → Settings → Connectors → **Add custom connector**. Paste the URL.
3. Sign-in method: **OAuth**, client: **Automatic registration (DCR)**.
   Leave client ID/secret empty.
4. Click **Connect**; sign in on the Cloudflare Access page with the owner
   identity allowed by the Access policy and approve.
5. In a chat, call `bridge_status` (Fleet: `list_devices` first, then pass
   `device_id`). Approve any further Windows access locally only if needed.

Claude Code (CLI) uses a localhost callback instead and is not covered by
this change; it would need *Allow localhost clients*, which is deliberately
left off.

## Tiếng Việt — tóm tắt

- Lỗi "Không thể đăng ký với dịch vụ đăng nhập" là do Cloudflare Access từ
  chối DCR vì callback `https://claude.ai/api/mcp/auth_callback` chưa có
  trong *Allowed redirect URIs* của ứng dụng Access bảo vệ MCP.
- Thêm đúng URI đó (không wildcard) vào ứng dụng Access, giữ nguyên các URI
  ChatGPT. Không cần build lại EXE hay deploy lại Worker.
- Trong Claude: Thêm custom connector → dán URL từ `udb mcp-config` →
  OAuth / Automatic registration (DCR) → Connect → đăng nhập Access →
  gọi `bridge_status`.
