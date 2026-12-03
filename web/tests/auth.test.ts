import { beforeEach, describe, expect, it, vi } from "vitest";
import { makeScryptHash, verifyScrypt, checkCredentials } from "@/lib/password";
import { signSession, verifySession, SESSION_TTL_SECONDS, cookieOptions } from "@/lib/session";
import { LOGIN_MAX_FAILURES, loginBlockedFor, recordLoginFailure, recordLoginSuccess, resetLimiters, cooldown } from "@/lib/ratelimit";
import { isPublicPath, isStaticAsset } from "@/lib/paths";
import { middleware } from "@/middleware";
import { NextRequest } from "next/server";
import { anon, authed, ORIGIN, SECRET, setEnv } from "./helpers";
import { POST as login } from "@/app/api/auth/login/route";
import { GET as sessionGet } from "@/app/api/auth/session/route";
import { POST as logout } from "@/app/api/auth/logout/route";

beforeEach(() => { setEnv(); resetLimiters(); });

describe("password", () => {
  it("hashes and verifies with scrypt", () => {
    const h = makeScryptHash("s3cret!");
    expect(verifyScrypt("s3cret!", h)).toBe(true);
    expect(verifyScrypt("wrong", h)).toBe(false);
    expect(verifyScrypt("x", "garbage")).toBe(false);
  });
  it("checks username and password", () => {
    const cfg = { username: "admin", hash: "", plain: "pw" };
    expect(checkCredentials(cfg, "admin", "pw")).toBe(true);
    expect(checkCredentials(cfg, "admin", "no")).toBe(false);
    expect(checkCredentials(cfg, "root", "pw")).toBe(false);
  });
});

describe("session token", () => {
  it("round-trips", async () => {
    const { token } = await signSession(SECRET, "admin");
    expect((await verifySession(SECRET, token))?.sub).toBe("admin");
  });
  it("rejects tampering, wrong secret, missing and expired", async () => {
    const { token } = await signSession(SECRET, "admin");
    const [p, s] = token.split(".");
    expect(await verifySession(SECRET, `${p}x.${s}`)).toBeNull();
    expect(await verifySession(SECRET, `${p}.${s}x`)).toBeNull();
    expect(await verifySession("other-secret-other-secret-other-secret!", token)).toBeNull();
    expect(await verifySession(SECRET, undefined)).toBeNull();
    expect(await verifySession(SECRET, "nodots")).toBeNull();
    expect(await verifySession(SECRET, token, Date.now() + (SESSION_TTL_SECONDS + 5) * 1000)).toBeNull();
  });
  it("cookie is HttpOnly, SameSite, and Secure in production", () => {
    expect(cookieOptions(true)).toMatchObject({ httpOnly: true, secure: true, path: "/" });
    expect(cookieOptions(true).sameSite).toMatch(/lax|strict/i);
    expect(cookieOptions(false).secure).toBe(false);
  });
});

describe("rate limit", () => {
  it("blocks after repeated failures and clears on success", () => {
    for (let i = 0; i < LOGIN_MAX_FAILURES; i++) recordLoginFailure("k");
    expect(loginBlockedFor("k")).toBeGreaterThan(0);
    recordLoginSuccess("k");
    expect(loginBlockedFor("k")).toBe(0);
  });
  it("cooldown returns remaining seconds", () => {
    expect(cooldown("c", 30, 1000)).toBe(0);
    expect(cooldown("c", 30, 2000)).toBeGreaterThan(0);
  });
});

describe("paths + middleware", () => {
  it("public paths are only login/health/auth", () => {
    expect(isPublicPath("/login")).toBe(true);
    expect(isPublicPath("/api/health")).toBe(true);
    expect(isPublicPath("/api/jobs")).toBe(false);
    expect(isPublicPath("/")).toBe(false);
    expect(isStaticAsset("/_next/static/x.js")).toBe(true);
  });
  it("redirects pages to /login and 401s the API without a session", async () => {
    const page = await middleware(new NextRequest(`${ORIGIN}/jobs`));
    expect(page.status).toBe(307);
    expect(page.headers.get("location")).toContain("/login?next=%2Fjobs");
    const api = await middleware(new NextRequest(`${ORIGIN}/api/jobs`));
    expect(api.status).toBe(401);
  });
  it("lets a signed-in request through", async () => {
    const res = await middleware(await authed("/jobs"));
    expect(res.headers.get("x-middleware-next")).toBe("1");
  });
  it("rejects a forged cookie", async () => {
    const res = await middleware(new NextRequest(`${ORIGIN}/jobs`, { headers: { cookie: "ijis_session=a.b" } }));
    expect(res.status).toBe(307);
  });
});

const post = (body: unknown, origin: string | null = ORIGIN) =>
  new NextRequest(`${ORIGIN}/api/auth/login`, { method: "POST", headers: { host: "dash.example.com", "content-type": "application/json", ...(origin ? { origin } : {}) }, body: JSON.stringify(body) });

describe("login route", () => {
  beforeEach(() => { vi.spyOn(globalThis, "setTimeout").mockImplementation(((fn: () => void) => { fn(); return 0; }) as never); });
  it("signs in with correct credentials and sets a hardened cookie", async () => {
    const res = await login(post({ username: "admin", password: "correct horse" }));
    expect(res.status).toBe(200);
    const c = res.headers.get("set-cookie") ?? "";
    expect(c).toMatch(/ijis_session=/); expect(c).toMatch(/HttpOnly/i); expect(c).toMatch(/SameSite=/i);
    expect((await res.json()).csrf).toBeTruthy();
  });
  it("rejects wrong password with a generic 401 and no cookie", async () => {
    const res = await login(post({ username: "admin", password: "nope" }));
    expect(res.status).toBe(401);
    expect(res.headers.get("set-cookie")).toBeNull();
  });
  it("locks out after repeated failures", async () => {
    for (let i = 0; i < LOGIN_MAX_FAILURES; i++) await login(post({ username: "admin", password: "bad" }));
    expect((await login(post({ username: "admin", password: "correct horse" }))).status).toBe(429);
  });
  it("refuses cross-origin and malformed bodies", async () => {
    expect((await login(post({ username: "admin", password: "correct horse" }, "https://evil.example"))).status).toBe(403);
    expect((await login(post({ username: "admin", password: "correct horse" }, null))).status).toBe(403);
    expect((await login(post({ username: "" }))).status).toBe(400);
  });
  it("returns 503 when auth is not configured", async () => {
    delete process.env.SESSION_SECRET;
    expect((await login(post({ username: "admin", password: "x" }))).status).toBe(503);
  });
  it("session endpoint and logout", async () => {
    expect((await sessionGet(anon("/api/auth/session") as never, undefined as never)).status).toBe(401);
    const ok = await sessionGet(await authed("/api/auth/session") as never, undefined as never);
    expect(ok.status).toBe(200);
    const out = await logout(await authed("/api/auth/logout", { method: "POST" }) as never, undefined as never);
    expect(out.status).toBe(200);
    expect(out.headers.get("set-cookie") ?? "").toMatch(/ijis_session=;|Max-Age=0|Expires=/i);
  });
});
