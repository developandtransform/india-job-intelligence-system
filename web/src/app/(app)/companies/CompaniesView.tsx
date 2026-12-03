"use client";
import { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { useApi, useDebounced, useQueryState } from "@/lib/client";
import { dash } from "@/lib/format";
import type { Company, Page } from "@/lib/types";
import { Card, EmptyState, ErrorState, ExtLink, inputCls, PageHeader, Pagination, TableSkeleton, Th } from "@/components/ui";
import { CompanyDrawer } from "@/components/Details";

const DEFAULTS = { q: "", sort: "jobs", dir: "desc", page: "1", id: "" };
const pct = (a: number, b: number) => (b === 0 ? "—" : `${Math.round((a / b) * 100)}%`);

export function CompaniesView() {
  const { values: v, set, queryString } = useQueryState(DEFAULTS);
  const [q, setQ] = useState(v.q);
  const dq = useDebounced(q, 350);
  useEffect(() => { if (dq !== v.q) set({ q: dq }); }, [dq]); // eslint-disable-line react-hooks/exhaustive-deps
  const { data, error, loading, reload } = useApi<Page<Company>>(`/api/companies?${queryString}&pageSize=25`);
  const sort = (k: string) => set({ sort: k, dir: v.sort === k && v.dir === "desc" ? "asc" : "desc" });
  const thp = { sort: v.sort, dir: v.dir, onSort: sort };
  return (
    <>
      <PageHeader title="Companies" subtitle="Employers with at least one eligible job" />
      <Card>
        <div className="border-b border-line p-3"><div className="relative max-w-md"><Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" aria-hidden /><input aria-label="Search companies" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search companies…" className={`${inputCls} pl-9`} /></div></div>
        {error && !data ? <ErrorState message={error.message} onRetry={reload} /> : loading && !data ? <TableSkeleton cols={7} /> : data && data.items.length === 0 ? <EmptyState title="No companies found" text={v.q ? "No company matches this search." : "Companies appear once eligible jobs are stored."} /> : data && (
          <>
            <div className={`overflow-x-auto ${loading ? "opacity-60" : ""}`}>
              <table className="w-full min-w-[900px] text-[13px]">
                <thead className="border-b border-line bg-slate-50/70"><tr><Th label="Company" sortKey="name" {...thp} /><Th label="Website" /><Th label="Type / industry" /><Th label="Eligible jobs" sortKey="jobs" {...thp} /><Th label="Decision makers" sortKey="contacts" {...thp} /><Th label="Verified email" /><Th label="Verified phone" /><Th label="Last researched" sortKey="researched" {...thp} /></tr></thead>
                <tbody className="divide-y divide-line">
                  {data.items.map((c) => (
                    <tr key={c.id} tabIndex={0} onClick={() => set({ id: c.id }, true)} onKeyDown={(e) => { if (e.key === "Enter") set({ id: c.id }, true); }} className="cursor-pointer hover:bg-indigo-50/40 focus:bg-indigo-50/60">
                      <td className="max-w-[240px] truncate px-3 py-2.5 font-medium">{c.name}</td>
                      <td className="px-3 py-2.5" onClick={(e) => e.stopPropagation()}>{c.website ? <ExtLink href={c.website} /> : <span className="text-muted">—</span>}</td>
                      <td className="px-3 py-2.5 text-slate-600">{dash(c.industry || c.type)}</td>
                      <td className="px-3 py-2.5 tabular">{c.eligibleJobs}</td><td className="px-3 py-2.5 tabular">{c.contacts}</td>
                      <td className="px-3 py-2.5 tabular">{c.verifiedEmails}/{c.contacts} <span className="text-muted">({pct(c.verifiedEmails, c.contacts)})</span></td>
                      <td className="px-3 py-2.5 tabular">{c.verifiedPhones}/{c.contacts} <span className="text-muted">({pct(c.verifiedPhones, c.contacts)})</span></td>
                      <td className="whitespace-nowrap px-3 py-2.5 tabular">{dash(c.lastResearched)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.pageSize} onPage={(p) => set({ page: String(p) }, true)} />
          </>
        )}
      </Card>
      <CompanyDrawer id={v.id || null} onClose={() => set({ id: "" }, true)} />
    </>
  );
}
