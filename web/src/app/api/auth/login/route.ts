import { NextResponse, type NextRequest } from "next/server";
import { z } from "zod";
import { ApiError, clientIp, errorResponse, json, sameOrigin, secureCookie } from "@/lib/api";
import { authConfig } from "@/lib/env";
import { checkCredentials } from "@/lib/password";
import { loginBlockedFor, recordLoginFailure, recordLoginSuccess } from "@/lib/ratelimit";
import { COOKIE_NAME, cookieOptions, signSession } from "@/lib/session";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";
const body = z.object({ username: z.string().min(1).max(100), password: z.string().min(1).max(500) });

export async function POST(req: NextRequest): Promise<NextResponse> {
  try {
    if (!sameOrigin(req)) throw new ApiError(403, "bad_origin", "Cross-origin request refused.");
    const cfg = authConfig();
    const parsed = body.safeParse(await req.json().catch(() => null));
    if (!parsed.success) throw new ApiError(400, "invalid_request", "Enter a username and password.");
    const { username, password } = parsed.data;
    const key = `${clientIp(req)}|${username.toLowerCase()}`;
    const wait = loginBlockedFor(key);
    if (wait > 0) throw new ApiError(429, "rate_limited", `Too many failed attempts. Try again in ${Math.ceil(wait / 60)} minute(s).`, { retryAfterSeconds: wait });
    if (!checkCredentials(cfg, username, password)) {
      recordLoginFailure(key);
      await new Promise((r) => setTimeout(r, 400)); // small constant delay slows online guessing
      throw new ApiError(401, "invalid_credentials", "Incorrect username or password.");
    }
    recordLoginSuccess(key);
    const { token, session } = await signSession(cfg.secret, cfg.username);
    const res = json({ ok: true, csrf: session.csrf, expiresAt: session.exp * 1000 });
    res.cookies.set(COOKIE_NAME, token, cookieOptions(secureCookie()));
    return res;
  } catch (e) {
    return errorResponse(e);
  }
}
