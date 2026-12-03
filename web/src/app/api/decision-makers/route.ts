import { parseQuery, protectedRoute, json } from "@/lib/api";
import { getDataset } from "@/lib/data";
import { dmQuery, queryContacts } from "@/lib/query";

export const dynamic = "force-dynamic";
export const GET = protectedRoute(async (req) => {
  const ds = await getDataset();
  return json({ ...queryContacts(ds, parseQuery(req, dmQuery)), warnings: ds.warnings, dmAvailable: ds.dmAvailable, fetchedAt: ds.fetchedAt });
});
