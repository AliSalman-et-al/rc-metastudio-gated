const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
const encoder = new TextEncoder();
const keyPattern = new RegExp("^RCMS[" + alphabet + "]{28}$");
const keyIdPattern = new RegExp("^[" + alphabet + "]{12}$");

export function isKeyId(value: string): boolean {
  return value.length === 12 && keyIdPattern.test(value);
}

export function normalizeKey(value: string): string | null {
  const ascii = value.replace(/[\u2010-\u2015\u2212]/g, "-").replaceAll("\u00a0", " ");
  if (/[^\x00-\x7f]/.test(ascii)) return null;
  const key = ascii.replace(/[- \t\r\n]/g, "").toUpperCase();
  return key.length === 32 && keyPattern.test(key) ? key : null;
}

export function newKeyId(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(12)), (byte) => alphabet[byte & 31]).join("");
}

export function fromBase64(value: string): Uint8Array<ArrayBuffer> {
  return Uint8Array.from(atob(value), (character) => character.charCodeAt(0));
}

export function importHmac(secret: string): Promise<CryptoKey> {
  const raw = fromBase64(secret);
  if (raw.length !== 32) throw new Error("Invalid HMAC configuration.");
  return crypto.subtle.importKey("raw", raw, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
}

async function tag(id: string, signer: CryptoKey): Promise<string> {
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", signer, encoder.encode("rcms-key-v1\0" + id)));
  let result = "";
  for (let index = 0; index < 16; index++) {
    const bit = index * 5;
    const offset = Math.floor(bit / 8);
    const bits = (mac[offset] << 8) | mac[offset + 1];
    result += alphabet[(bits >> (11 - (bit % 8))) & 31];
  }
  return result;
}

export async function validTag(key: string, id: string, secret: string): Promise<boolean> {
  const expected = encoder.encode(await tag(id, await importHmac(secret)));
  return crypto.subtle.timingSafeEqual(expected, encoder.encode(key.slice(16)));
}

export async function displayKey(id: string, signer: CryptoKey): Promise<string> {
  const symbols = id + await tag(id, signer);
  return "RCMS-" + symbols.match(/.{4}/g)!.join("-");
}
