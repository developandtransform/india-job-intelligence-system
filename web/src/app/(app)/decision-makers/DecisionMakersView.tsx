"use client";
import { useEffect, useState } from "react";
import { Filter, Search, X } from "lucide-react";
import { useApi, useDebounced, useQueryState } from "@/lib/client";
import { dash } from "@/lib/format";
import type { Contact, Page } from "@/lib/types";
import { Badge, Button, Card, ContactValue, EmptyState, ErrorState, Field, inputCls, Notice, PageHeader, Pagination, TableSkeleton, Th, type Tone } from "@/components/ui";
import { ContactDrawer } from "@/components/Details";

const DEFAULTS = { q: "", company: "", designation: "", hasEmail: "", hasPhone: "", verification: "any", researchedFrom: "", researchedTo: "", sort: "researched", dir: "desc", page: "1", id: "" };
type Resp = Page<Contact> & { warnings: { code: string; message: string }[]; dmAvailable: boolean };
const tone = (v: string): Tone => (v === "Verified" ? "ok" : v === "Unverified" ? "warn" : "neutral");

export function DecisionMakersView() {
  const { values: v, set, queryString } = useQueryState(DEFAULTS);
  const [q, setQ] = useState(v.q);
  const dq = useDebounced(q, 350);
  useEffect(() => { if (dq !== v.q) set({ q: dq }); }, [dq]); // eslint-disable-line react-hooks/exhaustive-deps
  const [open, setOpen] = useState(false);
  const { data, error, loading, reload } = useApi<Resp>(`/api/decision-makers?${queryString}&pageSize=25`);
  const sort = (k: string) => set({ sort: k, dir: v.sort === k && v.dir === "desc" ? "asc" : "desc" });
  const thp = { sort: v.sort, dir: v.dir, onSort: sort };
  const active = ["company", "designation", "hasEmail", "hasPhone", "researchedFrom", "researchedTo"].filter((k) => v[k as keyof typeof v]).length + (v.verification !== "any" ? 1 : 0);
  const clear = () => { setQ(""); set({ q: "", company: "", designation: "", hasEmail: "", hasPhone: "", verification: "any", researchedFrom: "", researchedTo: "" }); };
  const tri = (k: "hasEmail" | "hasPhone", label: string) => (
    <Field label={label}><select className={inputCls} value={v[k]} onChange={(e) => set({ [k]: e.target.value })}><option value="">Any</option><option value="true">Available</option><option value="false">Not available</option></select></Field>
  );
  return (
    <>
      <PageHeader title="Decision Makers" subtitle="Hiring contacts found from free, public sources — every value links to its source" />
      <div className="mb-3 space-y-2">{data?.warnings.map((w) => <Notice key={w.code}>{w.message}</Notice>)}</div>
      <Card>
        <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
          <div className="relative min-w-[200px] flex-1"><Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" aria-hidden /><input aria-label="Search by name" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name, email or designation…" className={`${inputCls} pl-9`} /></div>
          <Button onClick={() => setOpen((o) => !o)} aria-expanded={open}><Filter className="h-4 w-4" aria-hidden />Filters{active ? ` (${active})` : ""}</Button>
          {(active > 0 || v.q) && <Button variant="ghost" onClick={clear}><X className="h-4 w-4" aria-hidden />Clear</Button>}
        </div>
        {open && (
          <div className="grid gap-3 border-b border-line bg-slate-50/60 p-3 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="Company"><input className={inputCls} value={v.company} onChange={(e) => set({ company: e.target.value })} /></Field>
            <Field label="Designation"><input className={inputCls} value={v.designation} onChange={(e) => set({ designation: e.target.value })} placeholder="e.g. Talent Acquisition" /></Field>
            {tri("hasEmail", "Email")}{tri("hasPhone", "Phone")}
            <Field label="Verification"><select className={inputCls} value={v.verification} onChange={(e) => set({ verification: e.target.value })}><option value="any">Any</option><option value="verified">Verified</option><option value="unverified">Unverified</option><option value="not-found">Nothing found</option></select></Field>
            <Field label="Researched from"><input type="date" className={inputCls} value={v.researchedFrom} onChange={(e) => set({ researchedFrom: e.target.value })} /></Field>
            <Field label="Researched to"><input type="date" className={inputCls} value={v.researchedTo} onChange={(e) => set({ researchedTo: e.target.value })} /></Field>
          </div>
        )}
        {error && !data ? <ErrorState message={error.message} onRetry={reload} /> : loading && !data ? <TableSkeleton cols={7} /> : data && !data.dmAvailable ? (
          <EmptyState title="Decision Makers worksheet not found" text="Your Google Sheet has not been upgraded to v2.1.0 yet. Run  python main.py upgrade-sheet  (preview first), then the next daily run starts contact research." />
        ) : data && data.items.length === 0 ? (
          <EmptyState title={data.total === 0 && active === 0 && !v.q ? "No decision makers discovered yet" : "No contacts match these filters"} text={data.total === 0 && active === 0 && !v.q ? "Contact research runs after each production run, a few companies at a time, and resumes automatically." : "Try removing a filter."} action={active > 0 || v.q ? <Button onClick={clear}>Clear filters</Button> : undefined} />
        ) : data && (
          <>
            <div className={`overflow-x-auto ${loading ? "opacity-60" : ""}`}>
              <table className="w-full min-w-[1020px] text-[13px]">
                <thead className="border-b border-line bg-slate-50/70"><tr><Th label="Name" sortKey="name" {...thp} /><Th label="Company" sortKey="company" {...thp} /><Th label="Designation" sortKey="designation" {...thp} /><Th label="Department" /><Th label="Email" /><Th label="Phone" /><Th label="LinkedIn" /><Th label="Verification" sortKey="verification" {...thp} /><Th label="Last researched" sortKey="researched" {...thp} /></tr></thead>
                <tbody className="divide-y divide-line">
                  {data.items.map((c) => (
                    <tr key={c.id} tabIndex={0} onClick={() => set({ id: c.id }, true)} onKeyDown={(e) => { if (e.key === "Enter") set({ id: c.id }, true); }} className="cursor-pointer hover:bg-indigo-50/40 focus:bg-indigo-50/60">
                      <td className="px-3 py-2.5 font-medium">{dash(c.name)}</td><td className="max-w-[180px] truncate px-3 py-2.5">{c.companyName}</td>
                      <td className="max-w-[200px] truncate px-3 py-2.5 text-slate-600">{dash(c.designation)}</td><td className="px-3 py-2.5 text-slate-600">{dash(c.department)}</td>
                      <td className="max-w-[210px] px-3 py-2.5" onClick={(e) => e.stopPropagation()}><ContactValue kind="email" value={c.email} /></td>
                      <td className="whitespace-nowrap px-3 py-2.5" onClick={(e) => e.stopPropagation()}><ContactValue kind="phone" value={c.phone} /></td>
                      <td className="px-3 py-2.5" onClick={(e) => e.stopPropagation()}><ContactValue kind="linkedin" value={c.linkedin} /></td>
                      <td className="px-3 py-2.5"><div className="flex flex-wrap gap-1"><Badge tone={tone(c.emailVerification)}>Email: {c.emailVerification}</Badge><Badge tone={tone(c.phoneVerification)}>Phone: {c.phoneVerification}</Badge></div></td>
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
      <ContactDrawer id={v.id || null} onClose={() => set({ id: "" }, true)} />
    </>
  );
}
