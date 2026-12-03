/** Stateless signed session token (HMAC-SHA256, Web Crypto) - usable from both the Edge middleware and Node route handlers. */
export const SESSION_TTL_SECONDS = 8 * 60 * 60;

export type Session = { sid: string; sub: string; csrf: string; iat: number; exp: number };

const enc = new TextEncoder();
const dec = new TextDecoder();

export function b64urlEncode(bytes: Uint8Array): string {
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
export function b64urlDecode(text: string): Uint8Array {
  const pad = text.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((text.length + 3) % 4);
  const bin = atob(pad);
  return Uint8Array.from(bin, (c) => c.charCodeAt(0));
}

async function hmac(secret: string, data: string): Promise<Uint8Array> {
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", key, enc.encode(data)));
}

/** Constant-time comparison of two byte arrays / strings. */
export function safeEqual(a: Uint8Array | string, b: Uint8Array | string): boolean {
  const x = typeof a === "string" ? enc.encode(a) : a;
  const y = typeof b === "string" ? enc.encode(b) : b;
  let diff = x.length ^ y.length;
  const n = Math.max(x.length, y.length);
  for (let i = 0; i < n; i++) diff |= (x[i % (x.length || 1)] ?? 0) ^ (y[i % (y.length || 1)] ?? 0);
  return diff === 0;
}

export function randomToken(bytes = 24): string {
  return b64urlEncode(crypto.getRandomValues(new Uint8Array(bytes)));
}

export async function signSession(secret: string, sub: string, now = Date.now()): Promise<{ token: string; session: Session }> {
  const iat = Math.floor(now / 1000);
  const session: Session = { sid: randomToken(12), sub, csrf: randomToken(24), iat, exp: iat + SESSION_TTL_SECONDS };
  const body = b64urlEncode(enc.encode(JSON.stringify(session)));
  const sig = b64urlEncode(await hmac(secret, body));
  return { token: `${body}.${sig}`, session };
}

export async function verifySession(secret: string, token: string | undefined | null, now = Date.now()): Promise<Session | null> {
  if (!token || token.length > 2048) return null;
  const [body, sig, extra] = token.split(".");
  if (!body || !sig || extra !== undefined) return null;
  try {
    const expected = b64urlEncode(await hmac(secret, body));
    if (!safeEqual(expected, sig)) return null;
    const s = JSON.parse(dec.decode(b64urlDecode(body))) as Session;
    if (typeof s.exp !== "number" || typeof s.csrf !== "string" || typeof s.sid !== "string") return null;
    if (s.exp * 1000 <= now) return null;
    return s;
  } catch {
    return null;
  }
}

export const COOKIE_NAME = "ijis_session";
export function cookieOptions(secure: boolean) {
  return { httpOnly: true, sameSite: "lax" as const, secure, path: "/", maxAge: SESSION_TTL_SECONDS };
}
