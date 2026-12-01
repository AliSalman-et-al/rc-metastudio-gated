interface Env {
  DB: D1Database;
  RATE_LIMIT: RateLimit;
  RCMS_HMAC_SECRET_B64: string;
  RCMS_SIGNING_KEY_PKCS8_B64: string;
  RCMS_SIGNING_KID: string;
  LOCAL_HTTP?: string;
}

const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
const keyPattern = new RegExp("^RCMS[" + alphabet + "]{28}$");
const encoder = new TextEncoder();
const limit = 2048;
const claim = [
  "INSERT INTO activations (key_id, device_hash, activated_at)",
  "SELECT ?1, ?2, ?3 WHERE NOT EXISTS (SELECT 1 FROM revocations WHERE key_id = ?1)",
  "ON CONFLICT (key_id) DO UPDATE SET activated_at = activations.activated_at",
  "WHERE activations.device_hash = excluded.device_hash",
  "RETURNING activated_at",
].join("\n");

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
  if (typeof device_id !== "string" || device_id.length !== 64 || /[^0-9a-f]/.test(device_id)) return null;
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

async function activate(request: Request, env: Env): Promise<Response> {
  const url = new URL(request.url);
  if (url.pathname !== "/v1/activate") return response(404, { error: "not_found" });
  const localHttp = env.LOCAL_HTTP === "1" && ["127.0.0.1", "[::1]"].includes(url.hostname);
  if ((!localHttp && url.protocol !== "https:") || request.method !== "POST"
      || request.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase() !== "application/json") {
    return response(400, { error: "malformed" });
  }

  const { success } = await env.RATE_LIMIT.limit({ key: request.headers.get("CF-Connecting-IP") ?? "local" });
  if (!success) return response(429, { error: "throttled" });

  let input: ReturnType<typeof fields>;
  try {
    input = fields(await readBody(request));
  } catch {
    return response(400, { error: "malformed" });
  }
  if (!input) return response(400, { error: "malformed" });
  const { key, device } = input;
  const keyId = key.slice(4, 16);
  if (!await validTag(key, keyId, env.RCMS_HMAC_SECRET_B64)) return response(403, { error: "denied" });

  const kid = env.RCMS_SIGNING_KID;
  const signer = await crypto.subtle.importKey(
    "pkcs8", fromBase64(env.RCMS_SIGNING_KEY_PKCS8_B64), "Ed25519", false, ["sign"],
  );
  const timestamp = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
  const row = await env.DB.prepare(claim).bind(keyId, device, timestamp).first<{ activated_at: string }>();
  if (!row) return response(403, { error: "denied" });
  const payload = JSON.stringify({
    schema_version: 1, kid, key_id: keyId, product: "rc-metastudio",
    device_id: device, issued_at: row.activated_at, expires_at: null, edition: "full",
  });
  const signature = await crypto.subtle.sign("Ed25519", signer, encoder.encode("RCMS-LICENSE-V1\0" + payload));
  return response(200, { kid, payload: base64url(encoder.encode(payload)), signature: base64url(new Uint8Array(signature)) });
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    try {
      return await activate(request, env);
    } catch {
      return response(503, { error: "unavailable" });
    }
  },
};
