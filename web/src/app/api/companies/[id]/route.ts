import { ApiError, protectedRoute, json } from "@/lib/api";
import { getDataset } from "@/lib/data";
import { companyDetail } from "@/lib/query";

export const dynamic = "force-dynamic";
export const GET = protectedRoute(async (_req, ctx: { params: Promise<{ id: string }> }) => {
  const { id } = await ctx.params;
  const d = companyDetail(await getDataset(), decodeURIComponent(id));
  if (!d) throw new ApiError(404, "not_found", "Company not found.");
  return json({ ...d, jobs: d.jobs.map(({ description: _d, explanation: _e, ...rest }) => rest) });
});
