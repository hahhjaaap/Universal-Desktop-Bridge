// UDB Cloudflare private relay prototype. NOT a public MCP server.
// The desktop retains all UDB owner-grant and tool policy enforcement.
import { HASH, bearer, adminAuthorized, digest, readJson, validRpc, validRpcId, isTimedRpc, fixedEqual } from "./auth.js";
import { newPairing, PAIRING_TTL_MS } from "./pairing.js";
import { routeEnrollment, handleEnrollmentHub } from "./enrollment.js";
import { handleMcp, protectedResource } from "./mcp.js";
import { routeBrowserEnrollment, handleBrowserEnrollment } from "./browser-enrollment.js";
import { routeDeviceSetup, handleDeviceSetup } from "./setup-service.js";
import { isParallelReadTool } from "./read-tools.js";
import { fleetEnabled, fleetProtectedResource, handleAccountMcp, handleFleetRegistry, routeFleetLinkStatus } from "./account-fleet.js";

const json = (obj, status = 200) => new Response(JSON.stringify(obj), {
  status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store",
    "x-content-type-options": "nosniff" }
});
const failure = (status, code) => json({ error: code }, status);
// Only authenticated agents that advertise the local resource scheduler
// may receive overlapping desktop, owned-browser and read RPCs.
const MAX_PENDING_PER_DEVICE = 10;
const RESOURCE_LANE_TOOLS = new Set([
  "computer_desktop", "computer_utilities", "open_chatgpt",
  "host_browser", "host_screenshot", "host_start_session", "host_close_session",
  "host_workspace", "host_app",
]);

function canOverlap(rpc, connection) {
  if (["initialize", "tools/list", "ping"].includes(rpc.method)) return true;
  if (rpc.method !== "tools/call") return false;
  const name = rpc.params?.name;
  return isParallelReadTool(name) ||
    (connection.deserializeAttachment?.()?.resourceLanes === 1 &&
      RESOURCE_LANE_TOOLS.has(name));
}

const MAX_REPLY_BYTES = 1024 * 1024;
const encoder = new TextEncoder();

// A failed Durable Object invocation is an upstream outage, not a malformed
// client request. Mutations may already have executed: no automatic replay.
async function forward(stub, request) {
  try { return await stub.fetch(request); }
  catch { return failure(503, "relay_unavailable_outcome_unknown"); }
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname === "/health" && request.method === "GET") {
      const response = json({ status: "ok", kind: "private-relay-prototype" });
      // Capability only, not authentication or enabled-mode status.
      // A local operator must not activate Access mode against an older Worker.
      response.headers.set("X-UDB-Access-OAuth-Capable", "1");
      response.headers.set("X-UDB-Project-Read-Capable", "1");
      return response;
    }
    if (url.pathname === "/.well-known/oauth-protected-resource/v1/account/mcp" && request.method === "GET")
      return fleetProtectedResource(request, env);
    if (url.pathname === "/v1/account/mcp")
      return handleAccountMcp(request, env, ctx?.access, fetch, ctx?.waitUntil?.bind(ctx));
    const linkStatus = await routeFleetLinkStatus(request, env);
    if (linkStatus) return linkStatus;
    const browserEnrollment = await routeBrowserEnrollment(request, env, forward, fetch, ctx?.access);
    if (browserEnrollment) return browserEnrollment;
    const setup = await routeDeviceSetup(request, env, forward);
    if (setup) return setup;
    const enrollment = await routeEnrollment(request, env, (stub, req) => forward(stub, req));
    if (enrollment) return enrollment;
    if (url.pathname === "/v1/admin/pairings" && request.method === "POST") {
      if (!adminAuthorized(request, env)) return failure(401, "admin_auth_required");
      const { device_id, pairing_code, pairing_token_sha256 } = await newPairing();
      const expires_at = Date.now() + PAIRING_TTL_MS;
      const stub = env.DEVICES.get(env.DEVICES.idFromName(device_id));
      const issued = await forward(stub, new Request("https://internal/pair/issue", {
        method: "POST", body: JSON.stringify({ pairing_token_sha256, expires_at }),
      }));
      if (!issued.ok) return failure(503, "pairing_unavailable");
      return json({ device_id, pairing_code, expires_in_seconds: PAIRING_TTL_MS / 1000 }, 201);
    }
    const claimMatch = /^\/v1\/devices\/([a-f0-9]{32})\/claim$/.exec(url.pathname);
    if (claimMatch && request.method === "POST") {
      const pairingCode = bearer(request);
      if (!pairingCode || !HASH.test(pairingCode)) return failure(401, "pairing_auth_required");
      try {
        const body = await readJson(request);
        if (!HASH.test(body.device_token_sha256)) return failure(400, "invalid_token_hash");
        const stub = env.DEVICES.get(env.DEVICES.idFromName(claimMatch[1]));
        return forward(stub, new Request("https://internal/pair/claim", {
          method: "POST",
          headers: { Authorization: "Bearer " + pairingCode },
          body: JSON.stringify({ device_token_sha256: body.device_token_sha256 }),
        }));
      } catch {
        return failure(400, "invalid_request");
      }
    }
    const agentMatch = /^\/v1\/devices\/([a-f0-9]{32})\/connect$/.exec(url.pathname);
    if (agentMatch && request.method === "GET") {
      if (request.headers.get("Upgrade")?.toLowerCase() !== "websocket")
        return failure(426, "websocket_required");
      if (!bearer(request)) return failure(401, "device_auth_required");
      const id = env.DEVICES.idFromName(agentMatch[1]);
      return env.DEVICES.get(id).fetch(new Request("https://internal/connect", request));
    }
    const resourceMatch = /^\/\.well-known\/oauth-protected-resource\/v1\/devices\/([a-f0-9]{32})\/mcp$/.exec(url.pathname);
    if (resourceMatch && request.method === "GET")
      return protectedResource(request, env, resourceMatch[1]);
    const mcpMatch = /^\/v1\/devices\/([a-f0-9]{32})\/mcp$/.exec(url.pathname);
    if (mcpMatch) {
      if (!env.DEVICES?.get || !env.DEVICES?.idFromName)
        return failure(503, "relay_not_configured");
      const stub = env.DEVICES.get(env.DEVICES.idFromName(mcpMatch[1]));
      return handleMcp(request, env, mcpMatch[1], stub, fetch, ctx?.access, null, ctx?.waitUntil?.bind(ctx));
    }
    const adminMatch = /^\/v1\/admin\/devices\/([a-f0-9]{32})(\/rpc|\/status)?$/.exec(url.pathname);
    if (!adminMatch) return failure(404, "not_found");
    if (!adminAuthorized(request, env)) return failure(401, "admin_auth_required");
    const id = env.DEVICES.idFromName(adminMatch[1]);
    const stub = env.DEVICES.get(id);
    try {
      if (!adminMatch[2] && request.method === "DELETE") {
        return forward(stub, new Request("https://internal/revoke", { method: "DELETE" }));
      }
      if (!adminMatch[2] && request.method === "PUT") {
        const body = await readJson(request);
        if (!HASH.test(body.device_token_sha256)) return failure(400, "invalid_token_hash");
        return forward(stub, new Request("https://internal/register", {
          method: "PUT", body: JSON.stringify(body),
        }));
      }
      if (adminMatch[2] === "/status" && request.method === "GET")
        return forward(stub, new Request("https://internal/status"));
      if (adminMatch[2] === "/rpc" && request.method === "POST") {
        // The original private prototype admin API can bypass user identity.
        // Keep it disabled when exposing a public, per-user MCP resource.
        if (env.UDB_ENABLE_DEV_ADMIN_RPC !== "true")
          return failure(403, "admin_rpc_disabled");
        const rpc = await readJson(request);
        if (!validRpc(rpc)) return failure(400, "invalid_rpc");
        return forward(stub, new Request("https://internal/rpc", {
          method: "POST", body: JSON.stringify(rpc),
        }));
      }
    } catch (error) {
      return failure(400, error instanceof SyntaxError ? "invalid_json" : "invalid_request");
    }
    return failure(405, "method_not_allowed");
  }
};

export class DeviceRelay {
  constructor(ctx, env) {
    this.ctx = ctx;
    this.env = env;
    this.pending = new Map();
  }

  deviceSocket() {
    return this.ctx.getWebSockets("device").find((ws) => ws.readyState === WebSocket.OPEN);
  }

  async fetch(request) {
    const path = new URL(request.url).pathname;
    if (path.startsWith("/fleet/")) {
      if (path === "/fleet/link-token" && request.method === "POST") {
        const token = bearer(request);
        const hash = await this.ctx.storage.get("device_token_sha256");
        if (!token || !hash || await this.ctx.storage.get("enrollment_revoked") ||
            !fixedEqual(await digest(token), hash))
          return failure(403, "device_auth_failed");
        return json({ valid: true });
      }
      if (path === "/fleet/self" && request.method === "GET") {
        const token = bearer(request);
        const hash = await this.ctx.storage.get("device_token_sha256");
        if (!token || !hash || await this.ctx.storage.get("enrollment_revoked") ||
            !fixedEqual(await digest(token), hash))
          return failure(403, "device_auth_failed");
        return json({ owner: await this.ctx.storage.get("enrollment_owner") || null,
          request_id: await this.ctx.storage.get("enrollment_request") || null });
      }
      if (path === "/fleet/link-owner" && request.method === "POST") {
        const b = await readJson(request);
        if (!/^[a-f0-9]{32}$/.test(b.request_id || "") ||
            typeof b.owner !== "string" || b.owner.length > 500 ||
            !/^https:\/\/[^\s#]+#[0-9a-f-]{36}$/.test(b.owner) ||
            !HASH.test(b.device_token_sha256 || ""))
          return failure(400, "invalid_link");
        return this.ctx.storage.transaction(async txn => {
          const token = await txn.get("device_token_sha256");
          const owner = await txn.get("enrollment_owner");
          const original = await txn.get("enrollment_request");
          if (!token || await txn.get("enrollment_revoked") ||
              !fixedEqual(token, b.device_token_sha256) ||
              (owner && owner !== b.owner))
            return failure(409, "link_denied");
          const requestId = owner && original ? original : b.request_id;
          if (!owner || !original) await txn.put({
            enrollment_owner: b.owner, enrollment_request: requestId,
          });
          return json({ linked: true, request_id: requestId });
        });
      }
      if (path === "/fleet/verify" && request.method === "POST") {
        const body = await readJson(request);
        if (typeof body.owner !== "string" || body.owner.length > 500 ||
            !/^[a-f0-9]{32}$/.test(body.request_id || ""))
          return failure(400, "invalid_fleet_verification");
        const [owner, requestId, token, revoked, seen] = await Promise.all([
          this.ctx.storage.get("enrollment_owner"), this.ctx.storage.get("enrollment_request"),
          this.ctx.storage.get("device_token_sha256"), this.ctx.storage.get("enrollment_revoked"),
          this.ctx.storage.get("fleet_last_seen"),
        ]);
        const verified = Boolean(token && !revoked && owner === body.owner &&
          requestId === body.request_id);
        return json({ verified, online: verified &&
          this.ctx.getWebSockets("device").some(ws => ws.readyState === 1),
          last_seen_at: verified && Number.isSafeInteger(seen) ? seen : null });
      }
      return handleFleetRegistry(request, this.ctx);
    }
    if (path.startsWith("/enroll-v2/"))
      return handleBrowserEnrollment(request, this.ctx, this.env);
    if (path.startsWith("/setup/"))
      return handleDeviceSetup(request, this.ctx, this.env);
    if (path === "/setup-register" && request.method === "POST") {
      const b = await readJson(request);
      if (!/^[a-f0-9]{32}$/.test(b.request_id || "") || !HASH.test(b.device_token_sha256) ||
          typeof b.owner !== "string" || b.owner.length > 500)
        return failure(400, "invalid_registration");
      const registered = await this.ctx.storage.transaction(async txn => {
        if (await txn.get("enrollment_revoked")) return false;
        const existing = await txn.get("device_token_sha256");
        if (existing) return fixedEqual(existing, b.device_token_sha256) &&
          await txn.get("enrollment_request") === b.request_id &&
          await txn.get("enrollment_owner") === b.owner;
        await txn.put({ device_token_sha256: b.device_token_sha256,
          enrollment_request: b.request_id, enrollment_owner: b.owner });
        return true;
      });
      return registered ? json({ registered: true }, 201) : failure(409, "registration_conflict");
    }
    if (path.startsWith("/enroll/") && path !== "/enroll/register")
      return handleEnrollmentHub(request, this.ctx, this.env);
    if (path === "/enroll/register" && request.method === "POST") {
      const body = await readJson(request);
      if (!HASH.test(body.device_token_sha256))
        return failure(400, "invalid_token_hash");
      const success = await this.ctx.storage.transaction(async (txn) => {
        if (await txn.get("device_token_sha256") || await txn.get("enrollment_revoked")) return false;
        await txn.put("device_token_sha256", body.device_token_sha256);
        return true;
      });
      return success ? json({ registered: true }, 201) :
        failure(409, "already_registered");
    }
    if (path === "/pair/issue" && request.method === "POST") {
      const body = await readJson(request);
      if (!HASH.test(body.pairing_token_sha256) ||
          !Number.isSafeInteger(body.expires_at) ||
          body.expires_at <= Date.now() ||
          body.expires_at > Date.now() + PAIRING_TTL_MS + 1000) {
        return failure(400, "invalid_pairing");
      }
      if (await this.ctx.storage.get("device_token_sha256")) {
        return failure(409, "already_registered");
      }
      await this.ctx.storage.put({
        pairing_token_sha256: body.pairing_token_sha256,
        pairing_expires_at: body.expires_at,
        pairing_attempts: 0,
      });
      return json({ issued: true });
    }
    if (path === "/pair/claim" && request.method === "POST") {
      const code = bearer(request);
      if (!code || !HASH.test(code)) return failure(401, "pairing_auth_required");
      const body = await readJson(request);
      if (!HASH.test(body.device_token_sha256)) return failure(400, "invalid_token_hash");
      const codeHash = await digest(code);
      const result = await this.ctx.storage.transaction(async (txn) => {
        if (await txn.get("enrollment_revoked")) return "pairing_revoked";
        if (await txn.get("device_token_sha256")) return "already_registered";
        const expiry = await txn.get("pairing_expires_at");
        const expected = await txn.get("pairing_token_sha256");
        const attempts = await txn.get("pairing_attempts") || 0;
        if (!expected || !expiry || Date.now() >= expiry) return "pairing_expired";
        if (attempts >= 5) return "pairing_locked";
        if (!fixedEqual(expected, codeHash)) {
          await txn.put("pairing_attempts", attempts + 1);
          return "pairing_rejected";
        }
        await txn.put("device_token_sha256", body.device_token_sha256);
        await txn.delete(["pairing_token_sha256", "pairing_expires_at", "pairing_attempts"]);
        return "registered";
      });
      if (result === "registered") return json({ registered: true }, 201);
      if (result === "already_registered") return failure(409, result);
      return failure(403, "pairing_failed");
    }
    if (path === "/revoke" && request.method === "DELETE") {
      await this.ctx.storage.transaction(async txn => {
        await txn.put("enrollment_revoked", true);
        await txn.delete([
          "device_token_sha256", "pairing_token_sha256", "pairing_expires_at",
          "pairing_attempts", "enrollment_owner", "setup_proof", "setup_challenge",
        ]);
      });
      for (const ws of this.ctx.getWebSockets("device")) ws.close(4001, "device revoked");
      return json({ revoked: true });
    }
    if (path === "/register" && request.method === "PUT") {
      const body = await readJson(request);
      if (!HASH.test(body.device_token_sha256)) return failure(400, "invalid_token_hash");
      await this.ctx.storage.transaction(async txn => {
        await txn.put("device_token_sha256", body.device_token_sha256);
        await txn.delete(["enrollment_owner", "enrollment_request", "setup_proof", "setup_challenge"]);
      });
      for (const ws of this.ctx.getWebSockets("device")) ws.close(4001, "device token rotated");
      return json({ registered: true });
    }
    if (path === "/status") {
      return json({ registered: !!(await this.ctx.storage.get("device_token_sha256")),
        online: !!this.deviceSocket() });
    }
    if (path === "/connect") {
      const token = bearer(request);
      const expected = await this.ctx.storage.get("device_token_sha256");
      // Compare hashes; plaintext device secrets are never stored in the DO.
      if (!expected || !token || (await digest(token)) !== expected)
        return failure(403, "device_auth_failed");
      if (request.headers.get("Upgrade")?.toLowerCase() !== "websocket")
        return failure(426, "websocket_required");
      const pair = new WebSocketPair();
      const [client, server] = Object.values(pair);
      this.ctx.acceptWebSocket(server, ["device"]);
      await this.ctx.storage.put("fleet_last_seen", Date.now());
      server.serializeAttachment({
        role: "device",
        resourceLanes: request.headers.get("X-UDB-Resource-Lanes") === "1" ? 1 : 0,
        timedCancel: request.headers.get("X-UDB-Timed-Cancel") === "1" ? 1 : 0,
      });
      for (const ws of this.ctx.getWebSockets("device")) {
        if (ws !== server) ws.close(4002, "superseded by new device connection");
      }
      return new Response(null, { status: 101, webSocket: client });
    }
    if (path === "/rpc/cancel" && request.method === "POST") {
      // Internal DO route only. The authenticated MCP gateway supplies scope.
      const scope = request.headers.get("X-UDB-Cancel-Scope") || "";
      if (!HASH.test(scope)) return failure(400, "invalid_cancellation");
      const body = await readJson(request);
      const byKey = typeof body?.key === "string" && /^[a-f0-9-]{36}$/.test(body.key);
      const byId = validRpcId(body?.rpcId);
      if (byKey === byId) return failure(400, "invalid_cancellation");
      const matches = [...this.pending.entries()].filter(([, entry]) =>
        entry.scope === scope && (byKey ? entry.key === body.key : entry.rpcId === body.rpcId));
      if (matches.length === 1) this.cancelTimed(matches[0][0], matches[0][1]);
      // Unknown/already finished IDs are harmless and disclose no active calls.
      return new Response(null, { status: 202 });
    }
    if (path === "/rpc" && request.method === "POST") {
      const connection = this.deviceSocket();
      if (!connection) return failure(503, "device_offline");
      const rpc = await readJson(request);
      if (!validRpc(rpc)) return failure(400, "invalid_rpc");
      const scope = request.headers.get("X-UDB-Cancel-Scope") || "";
      const key = request.headers.get("X-UDB-Cancel-Key") || "";
      const scoped = isTimedRpc(rpc) && HASH.test(scope) && /^[a-f0-9-]{36}$/.test(key);
      return await this.dispatchRpc(connection, rpc, scoped ? { scope, key, signal: request.signal } : {});
    }
    return failure(404, "not_found");
  }

  cancelTimed(id, entry) {
    if (entry.cancelled || this.pending.get(id) !== entry) return;
    entry.cancelled = true;
    if (entry.ws.deserializeAttachment?.()?.timedCancel !== 1) return;
    try { entry.ws.send(JSON.stringify({ kind: "rpc_cancel", id })); }
    catch { this.webSocketClose(entry.ws, 1011, "device_send_failed"); }
    // Keep the reservation until the worker has drained or the deadline fires.
    // An acknowledged cancel notification is NOT proof of key release.
  }

  dispatchRpc(connection, rpc, { scope, key, signal } = {}) {
    // Reservation and dispatch occur synchronously in this Durable Object.
    // An older client overlaps only reads. An opted-in agent serializes
    // physical desktop and owned-browser work locally in separate lanes.
    const current = this.deviceSocket();
    if (!current) return Promise.resolve(failure(503, "device_offline"));
    if (current !== connection)
      return Promise.resolve(failure(503, "device_connection_changed"));
    const shared = canOverlap(rpc, connection);
    if (signal?.aborted)
      return Promise.resolve(json({ error: "request_cancelled_before_dispatch", dispatched: false }, 409));
    if (scope && [...this.pending.values()].some(entry =>
        entry.scope === scope && (entry.rpcId === rpc.id || entry.key === key)))
      return Promise.resolve(json({ error: "device_busy", dispatched: false }, 429));
    if (this.pending.size >= MAX_PENDING_PER_DEVICE ||
        (this.pending.size && (!shared ||
          [...this.pending.values()].some((entry) => !entry.shared))))
      return Promise.resolve(json({ error: "device_busy", dispatched: false }, 429));
    const requestId = crypto.randomUUID();
    return new Promise((resolve) => {
      const onAbort = () => {
        const entry = this.pending.get(requestId);
        if (entry) this.cancelTimed(requestId, entry);
      };
      const detach = () => signal?.removeEventListener("abort", onAbort);
      const timeout = setTimeout(() => {
        detach();
        this.pending.delete(requestId);
        resolve(failure(504, "outcome_unknown_do_not_retry_mutations"));
        // An expired stdio call might still execute. Close this connection
        // and discard its queue instead of forwarding a second RPC to it.
        this.webSocketClose(connection, 1011, "rpc_deadline_exceeded");
      }, 25000);
      this.pending.set(requestId, { ws: connection, resolve, timeout, rpcId: rpc.id, shared,
        scope, key, detach });
      signal?.addEventListener("abort", onAbort, { once: true });
      try {
        connection.send(JSON.stringify({ kind: "rpc", id: requestId, rpc }));
        if (signal?.aborted) onAbort();
      } catch {
        detach();
        clearTimeout(timeout);
        this.pending.delete(requestId);
        resolve(failure(503, "device_disconnected_outcome_unknown"));
        this.webSocketClose(connection, 1011, "device_send_failed");
      }
    });
  }

  webSocketMessage(ws, message) {
    if (typeof message !== "string" || encoder.encode(message).byteLength > MAX_REPLY_BYTES) {
      this.webSocketClose(ws, 1009, "message_too_large");
      return;
    }
    let item;
    try { item = JSON.parse(message); }
    catch {
      this.webSocketClose(ws, 1007, "invalid_json");
      return;
    }
    if (!item || item.kind !== "rpc_result" || typeof item.id !== "string" ||
        !item.rpc || typeof item.rpc !== "object" || Array.isArray(item.rpc)) {
      this.webSocketClose(ws, 1008, "invalid_rpc_response");
      return;
    }
    const waiting = this.pending.get(item.id);
    if (!waiting || waiting.ws !== ws) return;
    waiting.detach?.();
    clearTimeout(waiting.timeout);
    this.pending.delete(item.id);
    const rpc = item.rpc;
    const hasResult = Object.prototype.hasOwnProperty.call(rpc, "result");
    const hasError = Object.prototype.hasOwnProperty.call(rpc, "error");
    if (rpc.jsonrpc !== "2.0" || rpc.id !== waiting.rpcId || hasResult === hasError) {
      waiting.resolve(failure(502, "invalid_device_rpc_response"));
      this.webSocketClose(ws, 1008, "invalid_rpc_response");
      return;
    }
    waiting.resolve(json(rpc));
  }

  webSocketClose(ws, code, reason) {
    for (const [id, pending] of this.pending) {
      if (pending.ws === ws) {
        pending.detach?.();
        clearTimeout(pending.timeout);
        this.pending.delete(id);
        pending.resolve(failure(503, "device_disconnected_outcome_unknown"));
      }
    }
    try { ws.close(code || 1000, reason || "closed"); } catch { /* already closed */ }
  }
  webSocketError(ws) {
    this.webSocketClose(ws, 1011, "connection_error");
  }
}
