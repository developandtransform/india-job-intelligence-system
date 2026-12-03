import { ApiError, protectedRoute, json } from "@/lib/api";
import { getDataset } from "@/lib/data";

export const dynamic = "force-dynamic";
export const GET = protectedRoute(async (_req, ctx: { params: Promise<{ id: string }> }) => {
  const { id } = await ctx.params;
  const ds = await getDataset();
  const contact = ds.contacts.find((c) => c.id === id);
  if (!contact) throw new ApiError(404, "not_found", "Decision maker not found.");
  const jobs = ds.jobs.filter((j) => contact.jobIds.includes(j.id) || j.dm.recordId === id).map((j) => ({ id: j.id, title: j.title, runDate: j.runDate || j.firstSeen, matchType: j.matchType }));
  const colleagues = ds.contacts.filter((c) => c.companyId === contact.companyId && c.id !== id).map((c) => ({ id: c.id, name: c.name, designation: c.designation }));
  return json({ contact, jobs, colleagues });
});
