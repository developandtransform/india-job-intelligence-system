/** Routes reachable WITHOUT a session. Everything else (pages and /api) is protected by middleware and again by each handler. */
const PUBLIC_EXACT = new Set(["/login", "/api/auth/login", "/api/health"]);

export function isPublicPath(pathname: string): boolean {
  return PUBLIC_EXACT.has(pathname.replace(/\/+$/, "") || "/");
}
export function isStaticAsset(pathname: string): boolean {
  return pathname.startsWith("/_next/") || pathname === "/favicon.ico" || pathname === "/icon.svg" || pathname === "/robots.txt";
}
