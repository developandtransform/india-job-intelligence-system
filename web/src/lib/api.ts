import { NextResponse, type NextRequest } from "next/server";
import { ZodError, type ZodTypeAny, type z } from "zod";
import { ConfigError, isProd, sessionSecret } from "./env";
import { COOKIE_NAME, safeEqual, verifySession, type Session } from "./session";
import { SheetError } from "./sheets/errors";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public extra?: Record<string, unknown>) {
    super(message);
  }
}

export function json(data: unknown, status = 200, headers?: Record<string, string>): NextResponse {
  return NextResponse.json(data, { status, headers: { "Cache-Control": "no-store", ...headers } });
}

export function errorResponse(err: unknown): NextResponse {
  if (err instanceof ApiError) return json({ error: { code: err.code, message: err.message, ...err.extra } }, err.status);
  if (err instanceof ConfigError) return json({ error: { code: "not_configured", message: err.message } }, 503);
  if (err instanceof SheetError) return json({ error: { code: err.code, message: err.message } }, err.status);
  if (err instanceof ZodError) return json({ error: { code: "invalid_request", message: "Invalid request parameters.", issues: err.issues.map((i) => `${i.path.join(".")}: ${i.message}`) } }, 400);
  console.error("Unhandled API error:", err instanceof Error ? err.name : "unknown"); // never log secrets / payloads
  return json({ error: { code: "internal_error", message: "Unexpected server error." } }, 500);
}

export function clientIp(req: NextRequest): string {
  return (req.headers.get("x-forwarded-for")?.split(",")[0] ?? req.headers.get("x-real-ip") ?? "unknown").trim();
}

/** Same-origin check for state-changing requests (Origin must match the request's own origin / Host). */
export function sameOrigin(req: NextRequest): boolean {
  const origin = req.headers.get("origin");
  if (!origin) return false;
  try {
    const o = new URL(origin);
    const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host") ?? req.nextUrl.host;
    return o.host === host;
  } catch {
    return false;
  }
}

export async function getSession(req: NextRequest): Promise<Session | null> {
  const token = req.cookies.get(COOKIE_NAME)?.value;
  return verifySession(sessionSecret(), token);
}

type Handler<C> = (req: NextRequest, ctx: C, session: Session) => Promise<NextResponse> | NextResponse;

/** Wrap a protected handler: valid session (401) and, for state-changing requests, CSRF header + same origin (403). */
export function protectedRoute<C = unknown>(handler: Handler<C>, opts: { csrf?: boolean } = {}) {
  return async (req: NextRequest, ctx: C): Promise<NextResponse> => {
    try {
      const session = await getSession(req);
      if (!session) throw new ApiError(401, "unauthorized", "Sign in required.");
      if (opts.csrf) {
        if (!sameOrigin(req)) throw new ApiError(403, "bad_origin", "Cross-origin request refused.");
        const header = req.headers.get("x-csrf-token") ?? "";
        if (!header || !safeEqual(header, session.csrf)) throw new ApiError(403, "csrf", "Missing or invalid CSRF token.");
      }
      return await handler(req, ctx, session);
    } catch (e) {
      return errorResponse(e);
    }
  };
}

export function parseQuery<S extends ZodTypeAny>(req: NextRequest, schema: S): z.infer<S> {
  const obj: Record<string, string> = {};
  req.nextUrl.searchParams.forEach((v, k) => {
    obj[k] = v;
  });
  return schema.parse(obj);
}

export const secureCookie = () => isProd();
