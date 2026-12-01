import { displayKey, importHmac, isKeyId, newKeyId, normalizeKey, validTag } from "./keys";
import { object, readBody, response } from "./http";

interface AdminEnv {
  DB: D1Database;
  ADMIN_RATE_LIMIT: RateLimit;
  RCMS_HMAC_SECRET_B64: string;
}

interface Admin {
  admin_id: number;
  name: string;
  token_hash: string;
}

interface KeyRow {
  key_id: string;
  name: string;
  email: string;
  workshop: string;
  issued_at: string;
  issued_by: string;
  revoked_at: string | null;
  revoked_by: string | null;
  activated_at: string | null;
  checked_at: string | null;
}

interface Recipient {
  name: string;
  email: string;
  workshop: string;
}

class AdminError extends Error {
  constructor(readonly status: number, readonly code: string) {
    super(code);
  }
}

const encoder = new TextEncoder();
const keyRows = "SELECT k.key_id, k.name, k.email, k.workshop, k.issued_at, issuer.name AS issued_by, " +
  "k.revoked_at, revoker.name AS revoked_by, a.activated_at, a.checked_at " +
  "FROM keys k JOIN admins issuer ON k.issued_by = issuer.admin_id " +
  "LEFT JOIN admins revoker ON k.revoked_by = revoker.admin_id " +
  "LEFT JOIN activations a USING (key_id) ";
const emailPattern = /^[A-Za-z0-9.!#$%&'*+/=?^_{}|~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$/;

function inputText(value: unknown, max: number): string {
  if (typeof value !== "string") throw new AdminError(400, "malformed");
  const trimmed = value.trim();
  if (!trimmed || [...trimmed].length > max || /[\x00-\x1f\x7f-\x9f]/.test(trimmed)) {
    throw new AdminError(400, "malformed");
  }
  return trimmed;
}

function recipient(value: unknown): Recipient {
  const row = object(value);
  if (!row) throw new AdminError(400, "malformed");
  const email = inputText(row.email, 254);
  if (!emailPattern.test(email)) throw new AdminError(400, "malformed");
  return { name: inputText(row.name, 100), email: email.toLowerCase(), workshop: inputText(row.workshop, 80) };
}

function hex(buffer: ArrayBuffer): string {
  return Array.from(new Uint8Array(buffer), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function hashToken(token: string): Promise<string> {
  return hex(await crypto.subtle.digest("SHA-256", encoder.encode(token)));
}

async function authenticate(request: Request, db: D1Database): Promise<Admin | null> {
  const match = /^Bearer ([0-9a-f]{64})$/i.exec(request.headers.get("Authorization") ?? "");
  if (!match) return null;
  const hash = await hashToken(match[1]);
  const admin = await db.prepare("SELECT admin_id, name, token_hash FROM admins WHERE token_hash = ? AND removed_at IS NULL")
    .bind(hash).first<Admin>();
  const matches = crypto.subtle.timingSafeEqual(encoder.encode(hash), encoder.encode(admin?.token_hash ?? "0".repeat(64)));
  return matches ? admin : null;
}

const auditInsert = "INSERT INTO audit (admin_id, action, target, at) ";
const issueInput = "WITH input AS (" +
  "SELECT CAST(key AS INTEGER) AS position, value ->> '$.key_id' AS key_id, " +
  "value ->> '$.name' AS name, value ->> '$.email' AS email, value ->> '$.workshop' AS workshop FROM json_each(?1)) ";
const activeKey = "JOIN keys k ON k.email = i.email AND k.workshop = i.workshop AND k.revoked_at IS NULL ";

async function issue(db: D1Database, actor: number, at: string, body: Record<string, unknown>, secret: string) {
  if (!Array.isArray(body.students) || body.students.length < 1 || body.students.length > 200) {
    throw new AdminError(400, "malformed");
  }
  const rows = JSON.stringify(body.students.map((row: unknown) => ({ ...recipient(row), key_id: newKeyId() })));
  const hmac = await importHmac(secret);
  // All three statements see the same committed set. The partial unique index arbitrates concurrent requests.
  const [, , found] = await db.batch<KeyRow & { status: "new" | "existing" }>([
    db.prepare(issueInput + "INSERT INTO keys (key_id, name, email, workshop, issued_by, issued_at) " +
      "SELECT key_id, name, email, workshop, ?2, ?3 FROM input ORDER BY position " +
      "ON CONFLICT (email, workshop) WHERE revoked_at IS NULL DO NOTHING").bind(rows, actor, at),
    db.prepare(issueInput + auditInsert +
      "SELECT ?2, CASE WHEN k.key_id = i.key_id THEN 'issue' ELSE 'issue_existing' END, k.key_id, ?3 " +
      "FROM input i " + activeKey + "ORDER BY i.position").bind(rows, actor, at),
    db.prepare(issueInput + "SELECT k.key_id, k.name, k.email, k.workshop, k.issued_at, issuer.name AS issued_by, " +
      "CASE WHEN k.key_id = i.key_id THEN 'new' ELSE 'existing' END AS status " +
      "FROM input i " + activeKey + "JOIN admins issuer ON k.issued_by = issuer.admin_id ORDER BY i.position").bind(rows),
  ]);
  return Promise.all(found.results.map(async (row) => ({ ...row, key: await displayKey(row.key_id, hmac) })));
}

async function lookup(db: D1Database, identifier: string, secret: string): Promise<KeyRow[]> {
  const id = identifier.toUpperCase();
  if (isKeyId(id)) return (await db.prepare(keyRows + "WHERE k.key_id = ?").bind(id).all<KeyRow>()).results;
  const key = normalizeKey(identifier);
  if (key) {
    const keyId = key.slice(4, 16);
    if (!await validTag(key, keyId, secret)) return [];
    return (await db.prepare(keyRows + "WHERE k.key_id = ?").bind(keyId).all<KeyRow>()).results;
  }
  if (!emailPattern.test(identifier)) throw new AdminError(400, "invalid_identifier");
  return (await db.prepare(keyRows + "WHERE k.email = ? ORDER BY k.workshop, k.issued_at, k.key_id")
    .bind(identifier.toLowerCase()).all<KeyRow>()).results;
}

async function dispatch(route: string, body: Record<string, unknown>, admin: Admin, env: AdminEnv, at: string) {
  const db = env.DB;
  const actor = admin.admin_id;
  const audit = (action: string, target: string | null = null) =>
    db.prepare(auditInsert + "VALUES (?, ?, ?, ?)").bind(actor, action, target, at);

  switch (route) {
    case "whoami":
      await audit("whoami").run();
      return { name: admin.name };
    case "keys/issue":
      return { rows: await issue(db, actor, at, body, env.RCMS_HMAC_SECRET_B64) };
    case "keys/find":
    case "keys/list": {
      const cursor = body.after === undefined ? "" : inputText(body.after, 12);
      if (cursor && !isKeyId(cursor)) throw new AdminError(400, "malformed");
      const finding = route === "keys/find";
      const start = keyRows + "WHERE k.key_id > ? ";
      const end = " ORDER BY k.key_id LIMIT 101";
      let query = db.prepare(start + end).bind(cursor);
      if (finding) {
        const text = inputText(body.text, 254).toLowerCase();
        query = db.prepare(start + "AND (instr(lower(k.name), ?) OR instr(k.email, ?) " +
          "OR instr(lower(k.workshop), ?) OR instr(lower(k.key_id), ?))" + end).bind(cursor, text, text, text, text);
      } else if (body.workshop !== undefined) {
        query = db.prepare(start + "AND k.workshop = ?" + end).bind(cursor, inputText(body.workshop, 80));
      }
      const [found] = await db.batch<KeyRow>([query, audit(finding ? "find" : "list")]);
      const rows = found.results.slice(0, 100);
      return { rows, next: found.results.length > rows.length ? rows[rows.length - 1].key_id : null };
    }
    case "keys/resolve": {
      const rows = await lookup(db, inputText(body.identifier, 254), env.RCMS_HMAC_SECRET_B64);
      if (!rows.length) throw new AdminError(404, "not_found");
      await audit("resolve", rows.length === 1 ? rows[0].key_id : null).run();
      return { rows };
    }
    case "keys/show":
    case "keys/reset":
    case "keys/revoke": {
      const keyId = inputText(body.key_id, 12);
      if (!isKeyId(keyId)) throw new AdminError(400, "invalid_identifier");
      const row = await db.prepare(keyRows + "WHERE k.key_id = ?").bind(keyId).first<KeyRow>();
      if (!row) throw new AdminError(404, "not_found");
      if (route === "keys/show") {
        const key = await displayKey(keyId, await importHmac(env.RCMS_HMAC_SECRET_B64));
        await audit("show_key", keyId).run();
        return { ...row, key };
      }
      if (route === "keys/reset") {
        const active = "FROM keys WHERE key_id = ?1 AND revoked_at IS NULL";
        const [eligible] = await db.batch([
          db.prepare("SELECT key_id " + active).bind(keyId),
          db.prepare("DELETE FROM activations WHERE key_id = ?1 AND EXISTS (SELECT 1 " + active + ")").bind(keyId),
          db.prepare(auditInsert + "SELECT ?2, 'reset', key_id, ?3 " + active).bind(keyId, actor, at),
        ]);
        if (!eligible.results.length) throw new AdminError(409, "revoked");
      } else {
        await db.batch([
          db.prepare("UPDATE keys SET revoked_by = ?, revoked_at = ? WHERE key_id = ? AND revoked_at IS NULL")
            .bind(actor, at, keyId),
          audit("revoke", keyId),
        ]);
      }
      return { key_id: keyId };
    }
    case "activity": {
      const limit = body.limit ?? 20;
      if (typeof limit !== "number" || !Number.isInteger(limit) || limit < 1 || limit > 200) {
        throw new AdminError(400, "malformed");
      }
      const [recent] = await db.batch([
        db.prepare("SELECT audit_id, COALESCE(admins.name, 'owner') AS actor, action, target, at FROM audit LEFT JOIN admins USING (admin_id) " +
          "ORDER BY audit_id DESC LIMIT ?").bind(limit),
        audit("activity"),
      ]);
      return { rows: recent.results };
    }
    default:
      throw new AdminError(404, "not_found");
  }
}

const routes = new Set([
  "whoami", "keys/issue", "keys/find", "keys/list", "keys/resolve",
  "keys/show", "keys/reset", "keys/revoke", "activity",
]);

export async function handleAdmin(request: Request, route: string, env: AdminEnv, at: string): Promise<Response> {
  if (!routes.has(route)) return response(404, { error: "not_found" });
  const ip = request.headers.get("CF-Connecting-IP") ?? "local";
  const { success } = await env.ADMIN_RATE_LIMIT.limit({ key: "ip:" + ip });
  if (!success) return response(429, { error: "throttled" });
  const admin = await authenticate(request, env.DB);
  if (!admin) return response(401, { error: "unauthorized" });
  const perAdmin = await env.ADMIN_RATE_LIMIT.limit({ key: "admin:" + admin.admin_id });
  if (!perAdmin.success) {
    await env.DB.prepare(auditInsert + "VALUES (?, 'throttled', NULL, ?)").bind(admin.admin_id, at).run();
    return response(429, { error: "throttled" });
  }

  try {
    if (route === "whoami") {
      if (request.method !== "GET") throw new AdminError(405, "method_not_allowed");
      return response(200, await dispatch(route, {}, admin, env, at));
    }
    if (request.method !== "POST" ||
        request.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase() !== "application/json") {
      throw new AdminError(400, "malformed");
    }
    let body: Record<string, unknown> | null;
    try {
      body = object(await readBody(request, 256 * 1024));
    } catch {
      throw new AdminError(400, "malformed");
    }
    if (!body) throw new AdminError(400, "malformed");
    return response(200, await dispatch(route, body, admin, env, at));
  } catch (error) {
    // Fixed text only. Unknown paths and rejected bodies can contain personal data or credentials.
    await env.DB.prepare(auditInsert + "VALUES (?, 'request_failed', NULL, ?)").bind(admin.admin_id, at).run();
    if (error instanceof AdminError) return response(error.status, { error: error.code });
    throw error;
  }
}
