import { parseQuery, protectedRoute, json } from "@/lib/api";
import { getDataset } from "@/lib/data";
import { queryRuns, runsQuery } from "@/lib/query";

export const dynamic = "force-dynamic";
export const GET = protectedRoute(async (req) => {
  const ds = await getDataset();
  return json({ ...queryRuns(ds, parseQuery(req, runsQuery)), warnings: ds.warnings, fetchedAt: ds.fetchedAt });
});
