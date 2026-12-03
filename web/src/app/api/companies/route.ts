import { parseQuery, protectedRoute, json } from "@/lib/api";
import { getDataset } from "@/lib/data";
import { companiesQuery, queryCompanies } from "@/lib/query";

export const dynamic = "force-dynamic";
export const GET = protectedRoute(async (req) => {
  const ds = await getDataset();
  return json({ ...queryCompanies(ds, parseQuery(req, companiesQuery)), warnings: ds.warnings, fetchedAt: ds.fetchedAt });
});
