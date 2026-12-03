import { z } from "zod";
import { ApiError, protectedRoute, json } from "@/lib/api";
import { githubConfig } from "@/lib/env";
import { dispatchWorkflow, PRODUCTION_PHRASE } from "@/lib/github";
import { cooldown } from "@/lib/ratelimit";

export const dynamic = "force-dynamic";
const body = z.object({ mode: z.enum(["dry-run", "production"]).default("dry-run"), confirm: z.boolean().optional(), confirmText: z.string().max(40).optional() });

/** Dispatches the EXISTING workflow (daily_jobs.yml on main). The pipeline itself still runs on GitHub Actions, never here. */
export const POST = protectedRoute(async (req, _ctx, s) => {
  if (!githubConfig()) throw new ApiError(503, "dispatch_not_configured", "Manual runs are not configured. Set GITHUB_OWNER, GITHUB_REPO and GITHUB_DISPATCH_TOKEN in Vercel.");
  const b = body.parse(await req.json().catch(() => ({})));
  if (b.mode === "production" && !(b.confirm === true && b.confirmText === PRODUCTION_PHRASE)) {
    throw new ApiError(400, "confirmation_required", `Production runs need explicit confirmation: send confirm=true and confirmText="${PRODUCTION_PHRASE}".`);
  }
  const wait = cooldown(`dispatch:${s.sid}`, 30);
  if (wait > 0) throw new ApiError(429, "rate_limited", `A run was just requested. Wait ${wait}s before requesting another.`, { retryAfterSeconds: wait });
  return json(await dispatchWorkflow(b.mode), 202);
}, { csrf: true });
