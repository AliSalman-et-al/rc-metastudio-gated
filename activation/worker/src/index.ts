interface Env {
  DB: D1Database;
  RATE_LIMIT: RateLimit;
  RCMS_HMAC_SECRET_B64: string;
  RCMS_SIGNING_KEY_PKCS8_B64: string;
  RCMS_SIGNING_PUBLIC_KEYS_JSON: string;
  RCMS_SIGNING_KID: string;
  LOCAL_HTTP?: string;
}

const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
const keyPattern = new RegExp("^RCMS[" + alphabet + "]{28}$");
const encoder = new TextEncoder();
const limit = 2048;
const domain = "RCMS-LICENSE-V2\0";
const validity = 30 * 24 * 60 * 60 * 1000;
const keyIdPattern = new RegExp("^[" + alphabet + "]{12}$");
const claim = [
  "INSERT INTO activations (key_id, device_hash, activated_at, checked_at)",
  "SELECT ?1, ?2, ?3, ?3 WHERE NOT EXISTS (SELECT 1 FROM revocations WHERE key_id = ?1)",
  "ON CONFLICT (key_id) DO UPDATE SET checked_at = MAX(activations.checked_at, excluded.checked_at)",
  "WHERE activations.device_hash = excluded.device_hash",
  "RETURNING activated_at, checked_at",
].join("\n");

const checkIn = [
  "UPDATE activations SET checked_at = MAX(checked_at, ?3)",
  "WHERE key_id = ?1 AND device_hash = ?2",
  "AND NOT EXISTS (SELECT 1 FROM revocations WHERE key_id = ?1)",
  "RETURNING activated_at, checked_at",
].join("\n");

function isDevice(value: unknown): value is string {
  return typeof value === "string" && value.length === 64 && !/[^0-9a-f]/.test(value);
}

function object(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown> : null;
}

function fromBase64url(value: unknown): Uint8Array<ArrayBuffer> {
  if (typeof value !== "string" || !value.length || /[^A-Za-z0-9_-]/.test(value)) {
    throw new Error("Invalid base64url.");
  }
  const raw = fromBase64(value.replaceAll("-", "+").replaceAll("_", "/"));
  if (base64url(raw) !== value) throw new Error("Non-canonical base64url.");
  return raw;
}

async function renewalIdentity(body: unknown, env: Env): Promise<{ keyId: string; device: string } | null> {
  const envelope = object(object(body)?.license);
  if (!envelope || Object.keys(envelope).length !== 3 || typeof envelope.kid !== "string") return null;
  const keys = object(JSON.parse(env.RCMS_SIGNING_PUBLIC_KEYS_JSON));
  if (!keys || !Object.hasOwn(keys, env.RCMS_SIGNING_KID)) throw new Error("Missing active public key.");
  if (!Object.hasOwn(keys, envelope.kid)) return null;
  const hex = keys[envelope.kid];
  if (typeof hex !== "string" || hex.length !== 64 || /[^0-9a-f]/i.test(hex)) throw new Error("Invalid public key configuration.");
  const verifier = await crypto.subtle.importKey(
    "raw", Uint8Array.from(hex.match(/../g) ?? [], (pair) => parseInt(pair, 16)), "Ed25519", false, ["verify"],
  );
  try {
    const signature = fromBase64url(envelope.signature);
    const payload = fromBase64url(envelope.payload);
    const prefix = encoder.encode(domain);
    const message = new Uint8Array(prefix.length + payload.length);
    message.set(prefix);
    message.set(payload, prefix.length);
    if (signature.length !== 64 || !await crypto.subtle.verify("Ed25519", verifier, signature, message)) return null;
    const fields = object(JSON.parse(new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(payload)));
    if (!fields || fields.schema_version !== 2 || fields.kid !== envelope.kid ||
        fields.product !== "rc-metastudio" || fields.edition !== "full") return null;
    const { key_id, device_id } = fields;
    return typeof key_id === "string" && key_id.length === 12 && keyIdPattern.test(key_id) && isDevice(device_id)
      ? { keyId: key_id, device: device_id } : null;
  } catch {
    return null;
  }
}

function response(status: number, body: object): Response {
  return Response.json(body, { status, headers: { "Cache-Control": "no-store" } });
}

function fromBase64(value: string): Uint8Array<ArrayBuffer> {
  return Uint8Array.from(atob(value), (character) => character.charCodeAt(0));
}

function base64url(bytes: Uint8Array): string {
  return btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

async function readBody(request: Request): Promise<unknown> {
  if (!request.body || Number(request.headers.get("Content-Length")) > limit) {
    throw new Error("Invalid body.");
  }
  const reader = request.body.getReader();
  const body = new Uint8Array(limit);
  let size = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (size + value.length > limit) {
        void reader.cancel().catch(() => {});
        throw new Error("Invalid body.");
      }
      body.set(value, size);
      size += value.length;
    }
  } finally {
    reader.releaseLock();
  }
  return JSON.parse(new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(body.subarray(0, size)));
}

function fields(body: unknown): { key: string; device: string } | null {
  if (typeof body !== "object" || body === null) return null;
  const { activation_key, device_id } = body as Record<string, unknown>;
  if (typeof activation_key !== "string" || /[^\x00-\x7f]/.test(activation_key)) return null;
  const key = activation_key.replace(/[- \t\r\n]/g, "").toUpperCase();
  if (key.length !== 32 || !keyPattern.test(key)) return null;
  if (!isDevice(device_id)) return null;
  return { key, device: device_id };
}

async function validTag(key: string, id: string, secret: string): Promise<boolean> {
  const raw = fromBase64(secret);
  if (raw.length !== 32) throw new Error("Invalid HMAC configuration.");
  const signingKey = await crypto.subtle.importKey("raw", raw, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", signingKey, encoder.encode("rcms-key-v1\0" + id)));
  const expected = new Uint8Array(16);
  const actual = encoder.encode(key.slice(16));
  for (let index = 0; index < expected.length; index++) {
    const bit = index * 5;
    const offset = Math.floor(bit / 8);
    const bits = (mac[offset] << 8) | mac[offset + 1];
    expected[index] = alphabet.charCodeAt((bits >> (11 - (bit % 8))) & 31);
  }
  return crypto.subtle.timingSafeEqual(expected, actual);
}

export async function handle(request: Request, env: Env, now: Date): Promise<Response> {
  const url = new URL(request.url);
  const renewing = url.pathname === "/v1/renew";
  if (!renewing && url.pathname !== "/v1/activate") return response(404, { error: "not_found" });
  const localHttp = env.LOCAL_HTTP === "1" && ["127.0.0.1", "[::1]"].includes(url.hostname);
  if ((!localHttp && url.protocol !== "https:") || request.method !== "POST"
      || request.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase() !== "application/json") {
    return response(400, { error: "malformed" });
  }

  const { success } = await env.RATE_LIMIT.limit({ key: request.headers.get("CF-Connecting-IP") ?? "local" });
  if (!success) return response(429, { error: "throttled" });

  let body: unknown;
  try {
    body = await readBody(request);
  } catch {
    return response(400, { error: "malformed" });
  }

  let identity: { keyId: string; device: string } | null;
  if (renewing) {
    identity = await renewalIdentity(body, env);
  } else {
    const input = fields(body);
    if (!input) return response(400, { error: "malformed" });
    const keyId = input.key.slice(4, 16);
    identity = await validTag(input.key, keyId, env.RCMS_HMAC_SECRET_B64)
      ? { keyId, device: input.device } : null;
  }
  if (!identity) return response(403, { error: "denied" });

  const { keyId, device } = identity;
  const kid = env.RCMS_SIGNING_KID;
  const signer = await crypto.subtle.importKey(
    "pkcs8", fromBase64(env.RCMS_SIGNING_KEY_PKCS8_B64), "Ed25519", false, ["sign"],
  );
  const timestamp = seconds(now);
  const row = await env.DB.prepare(renewing ? checkIn : claim).bind(keyId, device, timestamp)
    .first<{ activated_at: string; checked_at: string }>();
  if (!row) return response(403, { error: "denied" });

  const payload = JSON.stringify({
    schema_version: 2, kid, key_id: keyId, product: "rc-metastudio",
    device_id: device, issued_at: row.activated_at, checked_at: row.checked_at,
    valid_until: seconds(new Date(Date.parse(row.checked_at) + validity)), edition: "full",
  });
  const signature = await crypto.subtle.sign("Ed25519", signer, encoder.encode(domain + payload));
  return response(200, { kid, payload: base64url(encoder.encode(payload)), signature: base64url(new Uint8Array(signature)) });
}

function seconds(date: Date): string {
  return date.toISOString().replace(/\.\d{3}Z$/, "Z");
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    try {
      return await handle(request, env, new Date());
    } catch {
      return response(503, { error: "unavailable" });
    }
  },
};
