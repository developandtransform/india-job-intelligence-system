import { ApiError, protectedRoute, json } from "@/lib/api";
import { getDataset } from "@/lib/data";
import { jobDetail } from "@/lib/query";

export const dynamic = "force-dynamic";
export const GET = protectedRoute(async (_req, ctx: { params: Promise<{ id: string }> }) => {
  const { id } = await ctx.params;
  if (!/^[\w.\-:]{1,80}$/.test(id)) throw new ApiError(400, "invalid_request", "Invalid job id.");
  const d = jobDetail(await getDataset(), id);
  if (!d) throw new ApiError(404, "not_found", "Job not found.");
  return json(d);
});
