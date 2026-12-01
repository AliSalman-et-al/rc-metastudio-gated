import { spawnSync } from "node:child_process";
import { generateKeyPairSync, randomBytes } from "node:crypto";
import { chmodSync, mkdirSync, readFileSync, realpathSync, writeFileSync } from "node:fs";
import { basename, dirname, isAbsolute, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const [environment, backupPath, action, requestedKid, ...extra] = process.argv.slice(2);
if (!["staging", "production"].includes(environment) || !backupPath?.endsWith(".secrets.json")
    || !["--generate-only", "--upload"].includes(action) || extra.length
    || (requestedKid !== undefined && (action !== "--generate-only" || !/^rcms-[A-Za-z0-9-]{1,36}$/.test(requestedKid)))) {
  throw new Error("Usage: node activation/scripts/worker_secrets.mjs staging|production PATH.secrets.json --generate-only [kid] | --upload");
}
const root = fileURLToPath(new URL("../../", import.meta.url));
const worker = join(root, "activation", "worker");
const backup = resolve(backupPath);
const parent = dirname(backup);
function requireOutside(path) {
  const fromRoot = relative(root, path);
  if (fromRoot !== ".." && !fromRoot.startsWith(process.platform === "win32" ? "..\\" : "../") && !isAbsolute(fromRoot)) {
    throw new Error("Choose a private backup location outside the repository.");
  }
}
requireOutside(parent);
if (action === "--generate-only") mkdirSync(parent, { recursive: true, mode: 0o700 });
const directory = realpathSync(parent);
requireOutside(directory);
const path = join(directory, basename(backup));

if (action === "--generate-only") {
  const { publicKey, privateKey } = generateKeyPairSync("ed25519");
  writeFileSync(path, JSON.stringify({
    environment,
    kid: requestedKid ?? "rcms-2026-01",
    public_key: Buffer.from(publicKey.export({ format: "jwk" }).x, "base64url").toString("hex"),
    RCMS_HMAC_SECRET_B64: randomBytes(32).toString("base64"),
    RCMS_SIGNING_KEY_PKCS8_B64: privateKey.export({ type: "pkcs8", format: "der" }).toString("base64"),
  }) + "\n", { flag: "wx", mode: 0o600 });
}
const saved = JSON.parse(readFileSync(path, "utf8"));
if (saved.environment !== environment) throw new Error("Backup environment mismatch.");
if (process.platform !== "win32") chmodSync(path, 0o600);

if (action === "--upload") {
  for (const [name, value] of Object.entries({
    RCMS_HMAC_SECRET_B64: saved.RCMS_HMAC_SECRET_B64,
    RCMS_SIGNING_KEY_PKCS8_B64: saved.RCMS_SIGNING_KEY_PKCS8_B64,
    RCMS_SIGNING_PUBLIC_KEYS_JSON: JSON.stringify({ ...saved.previous_public_keys, [saved.kid]: saved.public_key }),
  })) {
    const result = spawnSync(process.execPath, [
      join(worker, "node_modules", "wrangler", "bin", "wrangler.js"),
      "secret", "put", name, "--env", environment,
    ], { cwd: worker, input: value, stdout: "ignore", stderr: "ignore" });
    if (result.status !== 0) throw new Error("Wrangler could not set " + name + ". Check login and Worker configuration.");
  }
}
console.log("Public key (" + saved.kid + "): " + saved.public_key);
