"use client";
import { useEffect, useState } from "react";
import { Filter, Search, X } from "lucide-react";
import { useApi, useDebounced, useQueryState } from "@/lib/client";
import { dash } from "@/lib/format";
import type { Job, Page } from "@/lib/types";
import { Badge, Button, Card, ContactValue, EmptyState, ErrorState, Field, inputCls, matchTone, Notice, PageHeader, Pagination, TableSkeleton, Th, verifyTone } from "@/components/ui";
import { JobDrawer } from "@/components/Details";

const DEFAULTS = { q: "", match: "eligible", contact: "any", company: "", location: "", salaryMin: "", salaryMax: "", expMax: "", runDateFrom: "", runDateTo: "", sort: "runDate", dir: "desc", page: "1", id: "" };
type Row = Omit<Job, "description" | "explanation">;
type Resp = Page<Row> & { warnings: { code: string; message: string }[]; dmAvailable: boolean };

export function JobsView() {
  const { values: v, set, queryString } = useQueryState(DEFAULTS);
  const [q, setQ] = useState(v.q);
  const dq = useDebounced(q, 350);
  useEffect(() => { if (dq !== v.q) set({ q: dq }); }, [dq]); // eslint-disable-line react-hooks/exhaustive-deps
  const [open, setOpen] = useState(Object.entries(v).some(([k, x]) => ["company", "location", "salaryMin", "salaryMax", "expMax", "runDateFrom", "runDateTo", "contact"].includes(k) && x && x !== DEFAULTS[k as keyof typeof DEFAULTS]));
  const { data, error, loading, reload } = useApi<Resp>(`/api/jobs?${queryString}&pageSize=25`);
  const sort = (k: string) => set({ sort: k, dir: v.sort === k && v.dir === "desc" ? "asc" : "desc" });
  const active = ["company", "location", "salaryMin", "salaryMax", "expMax", "runDateFrom", "runDateTo"].filter((k) => v[k as keyof typeof v]).length + (v.contact !== "any" ? 1 : 0) + (v.match !== "eligible" ? 1 : 0);
  const clear = () => { setQ(""); set({ q: "", match: "eligible", contact: "any", company: "", location: "", salaryMin: "", salaryMax: "", expMax: "", runDateFrom: "", runDateTo: "" }); };
  const thp = { sort: v.sort, dir: v.dir, onSort: sort };

  return (
    <>
      <PageHeader title="Jobs" subtitle="Strictly eligible jobs with their hiring decision-makers" />
      <div className="mb-3 space-y-2">{data?.warnings.map((w) => <Notice key={w.code}>{w.message}</Notice>)}</div>
      <Card>
        <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
          <div className="relative min-w-[200px] flex-1"><Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" aria-hidden /><input aria-label="Search jobs" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search title, company, location, contact…" className={`${inputCls} pl-9`} /></div>
          <select aria-label="Match type" value={v.match} onChange={(e) => set({ match: e.target.value })} className={`${inputCls} w-auto`}>
            <option value="eligible">All eligible</option><option value="strong">Strong Match</option><option value="possible">Possible Match</option><option value="internship">Paid Internships</option><option value="verification">Needs verification</option>
          </select>
          <Button onClick={() => setOpen((o) => !o)} aria-expanded={open}><Filter className="h-4 w-4" aria-hidden />Filters{active ? ` (${active})` : ""}</Button>
          {(active > 0 || v.q) && <Button variant="ghost" onClick={clear}><X className="h-4 w-4" aria-hidden />Clear</Button>}
        </div>
        {open && (
          <div className="grid gap-3 border-b border-line bg-slate-50/60 p-3 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="Company"><input className={inputCls} value={v.company} onChange={(e) => set({ company: e.target.value })} /></Field>
            <Field label="Location"><input className={inputCls} value={v.location} onChange={(e) => set({ location: e.target.value })} /></Field>
            <Field label="Min CTC (LPA)"><input type="number" min={0} className={inputCls} value={v.salaryMin} onChange={(e) => set({ salaryMin: e.target.value })} /></Field>
            <Field label="Max CTC (LPA)"><input type="number" min={0} className={inputCls} value={v.salaryMax} onChange={(e) => set({ salaryMax: e.target.value })} /></Field>
            <Field label="Max experience (years)"><input type="number" min={0} step="0.5" className={inputCls} value={v.expMax} onChange={(e) => set({ expMax: e.target.value })} /></Field>
            <Field label="Run Date from"><input type="date" className={inputCls} value={v.runDateFrom} onChange={(e) => set({ runDateFrom: e.target.value })} /></Field>
            <Field label="Run Date to"><input type="date" className={inputCls} value={v.runDateTo} onChange={(e) => set({ runDateTo: e.target.value })} /></Field>
            <Field label="Contact availability"><select className={inputCls} value={v.contact} onChange={(e) => set({ contact: e.target.value })}><option value="any">Any</option><option value="email">Has email</option><option value="phone">Has phone</option><option value="verified">Verified contact</option><option value="none">No contact found</option></select></Field>
          </div>
        )}
        {error && !data ? <ErrorState message={error.message} onRetry={reload} /> : loading && !data ? <TableSkeleton cols={7} /> : data && data.items.length === 0 ? (
          <EmptyState title="No jobs match these filters" text={data.total === 0 && active === 0 && !v.q ? "The Jobs worksheet has no eligible jobs yet." : "Try removing a filter or widening the date range."} action={active > 0 || v.q ? <Button onClick={clear}>Clear filters</Button> : undefined} />
        ) : data && (
          <>
            <div className={`overflow-x-auto ${loading ? "opacity-60" : ""}`}>
              <table className="w-full min-w-[1180px] text-[13px]">
                <thead className="border-b border-line bg-slate-50/70"><tr>
                  <Th label="Job title" sortKey="title" {...thp} /><Th label="Company" sortKey="company" {...thp} /><Th label="Location" sortKey="location" {...thp} /><Th label="Experience" sortKey="experience" {...thp} />
                  <Th label="Salary" sortKey="ctc" {...thp} /><Th label="Category" /><Th label="Match" sortKey="score" {...thp} /><Th label="Run Date" sortKey="runDate" {...thp} /><Th label="Decision maker" /><Th label="Email" /><Th label="Phone" /><Th label="Contact" sortKey="contact" {...thp} /><Th label="Source" />
                </tr></thead>
                <tbody className="divide-y divide-line">
                  {data.items.map((j) => (
                    <tr key={j.id} tabIndex={0} onClick={() => set({ id: j.id }, true)} onKeyDown={(e) => { if (e.key === "Enter") set({ id: j.id }, true); }} className="cursor-pointer hover:bg-indigo-50/40 focus:bg-indigo-50/60">
                      <td className="max-w-[260px] px-3 py-2.5 font-medium"><span className="line-clamp-2">{j.title}</span></td>
                      <td className="max-w-[180px] truncate px-3 py-2.5">{j.company}</td>
                      <td className="max-w-[150px] truncate px-3 py-2.5 text-slate-600">{dash(j.location)}</td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-slate-600">{dash(j.experience)}</td>
                      <td className="whitespace-nowrap px-3 py-2.5 tabular">{j.matchType === "Paid Internship" ? dash(j.stipend) : dash(j.ctc)}</td>
                      <td className="max-w-[140px] truncate px-3 py-2.5 text-slate-600">{dash(j.function)}</td>
                      <td className="px-3 py-2.5"><Badge tone={matchTone(j.matchType)} title={j.category}>{j.matchType}</Badge></td>
                      <td className="whitespace-nowrap px-3 py-2.5 tabular">{dash(j.runDate || j.firstSeen)}</td>
                      <td className="max-w-[170px] px-3 py-2.5"><div className="truncate font-medium">{dash(j.dm.name)}</div><div className="truncate text-[11px] text-muted">{j.dm.designation}</div></td>
                      <td className="max-w-[200px] px-3 py-2.5" onClick={(e) => e.stopPropagation()}><ContactValue kind="email" value={j.dm.email} /></td>
                      <td className="whitespace-nowrap px-3 py-2.5" onClick={(e) => e.stopPropagation()}><ContactValue kind="phone" value={j.dm.phone} /></td>
                      <td className="px-3 py-2.5">{j.dm.verification ? <Badge tone={verifyTone(j.dm.verification)}>{j.dm.verification}</Badge> : <span className="text-muted">—</span>}</td>
                      <td className="max-w-[120px] truncate px-3 py-2.5 text-slate-600">{dash(j.source)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.pageSize} onPage={(p) => set({ page: String(p) }, true)} />
          </>
        )}
      </Card>
      <JobDrawer id={v.id || null} onClose={() => set({ id: "" }, true)} />
    </>
  );
}
