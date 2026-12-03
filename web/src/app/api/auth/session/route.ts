import { protectedRoute, json } from "@/lib/api";
import { githubConfig } from "@/lib/env";

export const dynamic = "force-dynamic";
/** Current session: the CSRF token the browser must send on state-changing calls, and whether manual runs are configured. */
export const GET = protectedRoute((_req, _ctx, s) => json({ user: s.sub, csrf: s.csrf, expiresAt: s.exp * 1000, dispatchConfigured: githubConfig() !== null }));
