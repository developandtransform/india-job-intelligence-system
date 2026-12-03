import { protectedRoute, json } from "@/lib/api";
import { buildDashboard } from "@/lib/query";
import { cacheAgeSeconds, getDataset } from "@/lib/data";

export const dynamic = "force-dynamic";
export const GET = protectedRoute(async () => {
  const ds = await getDataset();
  return json({ ...buildDashboard(ds), cacheAgeSeconds: cacheAgeSeconds() });
});
