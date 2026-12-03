import { NextResponse, type NextRequest } from "next/server";
import { isPublicPath, isStaticAsset } from "@/lib/paths";
import { COOKIE_NAME, verifySession } from "@/lib/session";

/** Gatekeeper for every page and API route. Handlers re-check the session themselves (defence in depth). */
export async function middleware(req: NextRequest) {
  const { pathname } = req.nextUrl;
  if (isStaticAsset(pathname) || isPublicPath(pathname)) return NextResponse.next();
  const secret = (process.env.SESSION_SECRET ?? "").trim();
  const session = secret.length >= 32 ? await verifySession(secret, req.cookies.get(COOKIE_NAME)?.value) : null;
  if (session) return NextResponse.next();
  if (pathname.startsWith("/api/")) {
    return NextResponse.json({ error: { code: "unauthorized", message: "Sign in required." } }, { status: 401, headers: { "Cache-Control": "no-store" } });
  }
  const url = req.nextUrl.clone();
  url.pathname = "/login";
  url.search = pathname !== "/" ? `?next=${encodeURIComponent(pathname)}` : "";
  return NextResponse.redirect(url);
}

export const config = { matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"] };
