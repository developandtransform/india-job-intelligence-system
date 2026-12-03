/**
 * In-memory limiter. On Vercel every serverless instance has its own memory, so this is BEST-EFFORT (it slows guessing a lot but is
 * not a global lock). Combined with scrypt and a long random password it is adequate for a single-admin tool.
 */
type Entry = { failures: number; first: number; blockedUntil: number };
const store = new Map<string, Entry>();

export const LOGIN_MAX_FAILURES = 5;
export const LOGIN_WINDOW_MS = 15 * 60 * 1000;

export function loginBlockedFor(key: string, now = Date.now()): number {
  const e = store.get(key);
  if (!e) return 0;
  if (e.blockedUntil > now) return Math.ceil((e.blockedUntil - now) / 1000);
  if (now - e.first > LOGIN_WINDOW_MS) store.delete(key);
  return 0;
}
export function recordLoginFailure(key: string, now = Date.now()): void {
  let e = store.get(key);
  if (!e || now - e.first > LOGIN_WINDOW_MS) e = { failures: 0, first: now, blockedUntil: 0 };
  e.failures += 1;
  if (e.failures >= LOGIN_MAX_FAILURES) e.blockedUntil = now + LOGIN_WINDOW_MS;
  store.set(key, e);
  if (store.size > 5000) for (const [k, v] of store) if (now - v.first > LOGIN_WINDOW_MS) store.delete(k);
}
export function recordLoginSuccess(key: string): void {
  store.delete(key);
}

/** Simple cooldown per key (dispatch / refresh). Returns seconds to wait, or 0 and arms the cooldown. */
const cool = new Map<string, number>();
export function cooldown(key: string, seconds: number, now = Date.now()): number {
  const until = cool.get(key) ?? 0;
  if (until > now) return Math.ceil((until - now) / 1000);
  cool.set(key, now + seconds * 1000);
  return 0;
}
export function resetLimiters(): void {
  store.clear();
  cool.clear();
}
