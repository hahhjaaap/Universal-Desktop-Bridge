// Only the prototype owner can call admin endpoints. No account OAuth yet.
export const DEVICE_ID = /^[a-f0-9]{32}$/;
export const HASH = /^[a-f0-9]{64}$/;
export const MAX_BODY = 256 * 1024;
export const MAX_SECRET = 256;

export function fixedEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string") return false;
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

export function bearer(request) {
  const header = request.headers.get("Authorization") || "";
  if (!header.startsWith("Bearer ")) return null;
  const value = header.slice(7);
  return value.length > 0 && value.length <= MAX_SECRET && !/\s/.test(value) ? value : null;
}

export function adminAuthorized(request, env) {
  const token = bearer(request);
  return !!(token && typeof env.UDB_ADMIN_KEY === "string" &&
    env.UDB_ADMIN_KEY.length >= 32 && fixedEqual(token, env.UDB_ADMIN_KEY));
}

export async function digest(value) {
  const bytes = new TextEncoder().encode(value);
  const hash = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(hash), (v) => v.toString(16).padStart(2, "0")).join("");
}

export async function readJson(request) {
  // RFC 9110 Content-Length is 1*DIGIT. Do not accept fractional,
  // exponent, signed or precision-losing values via Number() coercion.
  const rawLength = request.headers.get("Content-Length");
  if (rawLength !== null && !/^[0-9]+$/.test(rawLength))
    throw new Error("invalid_content_length");
  const declared = rawLength === null ? 0 : Number(rawLength);
  if (!Number.isSafeInteger(declared)) throw new Error("invalid_content_length");
  if (declared > MAX_BODY) throw new Error("body_too_large");
  if (!request.body) throw new Error("invalid_json");
  // Consume streams with a hard cap. request.text() would allocate the entire
  // body before checking its size, even with chunked transfers.
  const reader = request.body.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let text = "";
  let bytes = 0;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      bytes += value.byteLength;
      if (bytes > MAX_BODY) {
        await reader.cancel();
        throw new Error("body_too_large");
      }
      text += decoder.decode(value, { stream: true });
    }
    text += decoder.decode();
  } finally {
    reader.releaseLock();
  }
  const body = JSON.parse(text);
  if (body === null || typeof body !== "object" || Array.isArray(body))
    throw new Error("invalid_json");
  return body;
}

export const validRpcId = id =>
  (typeof id === "string" && id.length > 0 && id.length <= 256) || Number.isSafeInteger(id);

export function validCancellation(rpc) {
  return Boolean(rpc && rpc.jsonrpc === "2.0" &&
    rpc.method === "notifications/cancelled" && !Object.hasOwn(rpc, "id") &&
    rpc.params && typeof rpc.params === "object" && !Array.isArray(rpc.params) &&
    validRpcId(rpc.params.requestId) &&
    (rpc.params.reason === undefined ||
      (typeof rpc.params.reason === "string" && rpc.params.reason.length <= 1024)));
}

const timedActions = new Set(["key_down", "key_up", "key_hold", "mouse_down",
  "mouse_up", "mouse_hold", "mouse_move_relative", "wait", "observe"]);

export function isTimedRpc(rpc) {
  const args = rpc?.params?.arguments;
  return rpc?.method === "tools/call" && rpc.params?.name === "computer_desktop" &&
    args?.action === "fastpath" && Array.isArray(args.steps) &&
    args.steps.some(step => step && timedActions.has(step.action));
}

export function validRpc(rpc) {
  if (!rpc || typeof rpc !== "object" || Array.isArray(rpc)) return false;
  if (rpc.jsonrpc !== "2.0" || !["initialize", "ping", "tools/list", "tools/call"].includes(rpc.method))
    return false;
  if (!((typeof rpc.id === "string" && rpc.id.length > 0 &&
          rpc.id.length <= 256) || Number.isSafeInteger(rpc.id))) return false;
  if (rpc.params !== undefined && (rpc.params === null || typeof rpc.params !== "object" ||
      Array.isArray(rpc.params))) return false;
  if (rpc.method === "tools/call" && (!rpc.params || typeof rpc.params.name !== "string" ||
      typeof rpc.params.arguments !== "object" || rpc.params.arguments === null ||
      Array.isArray(rpc.params.arguments))) return false;
  return true;
}
