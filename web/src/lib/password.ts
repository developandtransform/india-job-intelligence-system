import { createHash, scryptSync, timingSafeEqual } from "node:crypto";

/** Format: scrypt$N$r$p$saltBase64$hashBase64 (created by `npm run hash-password`). */
export function verifyScrypt(password: string, stored: string): boolean {
  const parts = stored.split("$");
  if (parts.length !== 6 || parts[0] !== "scrypt") return false;
  const [N, r, p] = [Number(parts[1]), Number(parts[2]), Number(parts[3])];
  if (![N, r, p].every((n) => Number.isInteger(n) && n > 0)) return false;
  try {
    const salt = Buffer.from(parts[4], "base64");
    const want = Buffer.from(parts[5], "base64");
    const got = scryptSync(password, salt, want.length, { N, r, p, maxmem: 256 * N * r });
    return got.length === want.length && timingSafeEqual(got, want);
  } catch {
    return false;
  }
}

export function makeScryptHash(password: string, saltBytes = Buffer.from(globalThis.crypto.getRandomValues(new Uint8Array(16)))): string {
  const N = 16384, r = 8, p = 1;
  const hash = scryptSync(password, saltBytes, 64, { N, r, p, maxmem: 256 * N * r });
  return `scrypt$${N}$${r}$${p}$${saltBytes.toString("base64")}$${hash.toString("base64")}`;
}

const digest = (s: string) => createHash("sha256").update(s).digest();

export function checkCredentials(cfg: { username: string; hash: string; plain: string }, username: string, password: string): boolean {
  // always evaluate both parts so timing does not reveal which one was wrong
  const userOk = timingSafeEqual(digest(cfg.username), digest(username));
  const passOk = cfg.hash ? verifyScrypt(password, cfg.hash) : timingSafeEqual(digest(cfg.plain), digest(password));
  return userOk && passOk;
}
