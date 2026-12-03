import { parseQuery, protectedRoute, json } from "@/lib/api";
import { getDataset } from "@/lib/data";
import { jobsQuery, queryJobs } from "@/lib/query";

export const dynamic = "force-dynamic";
export const GET = protectedRoute(async (req) => {
  const q = parseQuery(req, jobsQuery);
  const ds = await getDataset();
  const page = queryJobs(ds, q);
  // list rows omit the long description; the detail endpoint returns it
  return json({ ...page, items: page.items.map(({ description: _d, explanation: _e, ...rest }) => rest), warnings: ds.warnings, dmAvailable: ds.dmAvailable, fetchedAt: ds.fetchedAt });
});
