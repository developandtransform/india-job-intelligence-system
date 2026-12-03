import { ApiError, protectedRoute, json } from "@/lib/api";
import { clearCache, getDataset } from "@/lib/data";
import { cooldown } from "@/lib/ratelimit";

export const dynamic = "force-dynamic";
/** Re-read the spreadsheet now (instead of waiting for the short cache to expire). Rate-limited to protect the Google quota. */
export const POST = protectedRoute(async (_req, _ctx, s) => {
  const wait = cooldown(`refresh:${s.sid}`, 10);
  if (wait > 0) throw new ApiError(429, "rate_limited", `Please wait ${wait}s before refreshing again.`, { retryAfterSeconds: wait });
  clearCache();
  const ds = await getDataset({ force: true });
  return json({ ok: true, fetchedAt: ds.fetchedAt });
}, { csrf: true });
