"use client";
import Link from "next/link";
import { useApi } from "@/lib/client";
import { dash, hostOf } from "@/lib/format";
import type { Company, Contact, Job } from "@/lib/types";
import { Badge, ContactValue, DL, Drawer, ErrorState, ExtLink, matchTone, SectionTitle, Skeleton, verifyTone, type Tone } from "@/components/ui";

const confTone = (c: string): Tone => (c === "High" ? "ok" : c === "Medium" ? "brand" : "neutral");
const verTone = (v: string): Tone => (v === "Verified" ? "ok" : v === "Unverified" ? "warn" : "neutral");

export function ContactCard({ c, primary }: { c: Contact; primary?: boolean }) {
  return (
    <div className="rounded-xl border border-line p-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[13px] font-semibold">{c.name || "—"}</span>{primary && <Badge tone="brand">Primary</Badge>}
        {c.type !== "Person" && <Badge>{c.type}</Badge>}<Badge tone={confTone(c.confidence)}>{c.confidence || "—"} confidence</Badge>
      </div>
      <p className="mt-0.5 text-xs text-muted">{dash(c.designation)}{c.department ? ` · ${c.department}` : ""}</p>
      <dl className="mt-3 grid gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2"><dt className="w-14 text-muted">Email</dt><dd className="flex items-center gap-2"><ContactValue kind="email" value={c.email} /><Badge tone={verTone(c.emailVerification)}>{c.emailVerification}</Badge></dd></div>
        <div className="flex flex-wrap items-center gap-2"><dt className="w-14 text-muted">Phone</dt><dd className="flex items-center gap-2"><ContactValue kind="phone" value={c.phone} /><Badge tone={verTone(c.phoneVerification)}>{c.phoneVerification}</Badge></dd></div>
        <div className="flex flex-wrap items-center gap-2"><dt className="w-14 text-muted">LinkedIn</dt><dd><ContactValue kind="linkedin" value={c.linkedin} /></dd></div>
        <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted">
          {c.emailSource && <span>Email source: <ExtLink href={c.emailSource} /></span>}{c.phoneSource && <span>Phone source: <ExtLink href={c.phoneSource} /></span>}{c.linkedinSource && <span>LinkedIn source: <ExtLink href={c.linkedinSource} /></span>}
        </div>
      </dl>
    </div>
  );
}

export function JobDrawer({ id, onClose }: { id: string | null; onClose: () => void }) {
  const { data, error, loading, reload } = useApi<{ job: Job; primary: Contact | null; contacts: Contact[] }>(id ? `/api/jobs/${encodeURIComponent(id)}` : null);
  const j = data?.job;
  return (
    <Drawer open={!!id} onClose={onClose} title={j?.title ?? "Job details"} subtitle={j ? `${j.company} · ${j.location}` : undefined}>
      {loading && !data ? <div className="space-y-3"><Skeleton className="h-8" /><Skeleton className="h-40" /><Skeleton className="h-32" /></div> : error ? <ErrorState message={error.message} onRetry={reload} /> : j && (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2"><Badge tone={matchTone(j.matchType)}>{j.category || j.matchType}</Badge>{j.matchScore > 0 && <Badge>Score {j.matchScore}</Badge>}<Badge tone="neutral">Run Date {j.runDate || j.firstSeen || "—"}</Badge></div>
          <div className="mb-2 flex flex-wrap gap-2">{(j.applyUrl || j.jobUrl) && <a href={j.applyUrl || j.jobUrl} target="_blank" rel="noopener noreferrer nofollow" className="inline-flex h-9 items-center rounded-lg bg-brand px-3.5 text-[13px] font-medium text-white hover:bg-indigo-700">Open application page ↗</a>}</div>
          <SectionTitle>Salary & experience</SectionTitle>
          <DL rows={[["Experience", j.experience], ["CTC (LPA)", j.ctc], ["Monthly stipend", j.stipend], ["Employment type", j.employmentType], ["Function", j.function], ["Source", j.source]]} />
          <SectionTitle>Eligibility</SectionTitle>
          <DL rows={[["Category", j.category], ["Verification flags", j.flags], ["Open verification items", j.verificationTags], ["Exclusion reason", j.exclusionReason], ["Job status", j.jobStatus], ["Application status", j.applicationStatus]]} />
          {j.explanation && <p className="mt-3 rounded-lg bg-slate-50 p-3 text-xs leading-relaxed text-slate-600">{j.explanation}</p>}
          <SectionTitle>Company</SectionTitle>
          <DL rows={[["Company", <Link key="c" className="text-brand hover:underline" href={`/companies?id=${encodeURIComponent(j.companyId)}`}>{j.company}</Link>], ["Classification", j.classification], ["Website", j.companyWebsite ? <ExtLink key="w" href={j.companyWebsite} /> : ""], ["Employees", j.employeeCount], ["Founded", j.companyFounded], ["Company evidence", j.companyEvidence ? <ExtLink key="e" href={j.companyEvidence} /> : ""]]} />
          <SectionTitle>Primary decision maker</SectionTitle>
          {data.primary ? <ContactCard c={data.primary} primary /> : j.dm.name || j.dm.email ? <DL rows={[["Name", j.dm.name], ["Designation", j.dm.designation], ["Email", <ContactValue key="e" kind="email" value={j.dm.email} />], ["Phone", <ContactValue key="p" kind="phone" value={j.dm.phone} />], ["LinkedIn", <ContactValue key="l" kind="linkedin" value={j.dm.linkedin} />], ["Verification", j.dm.verification]]} /> : <p className="text-xs text-muted">{j.dm.verification === "Not Found" ? "Research finished but no public contact was found for this company." : "No contact has been researched for this company yet."}</p>}
          {data.contacts.length > 0 && <><SectionTitle>Additional contacts ({data.contacts.length})</SectionTitle><div className="space-y-3">{data.contacts.map((c) => <ContactCard key={c.id} c={c} />)}</div></>}
          <SectionTitle>Job description</SectionTitle>
          {j.description ? <div className="max-h-96 overflow-y-auto whitespace-pre-wrap rounded-lg bg-slate-50 p-3 text-xs leading-relaxed text-slate-700">{j.description}</div> : <p className="text-xs text-muted">No description stored.</p>}
        </>
      )}
    </Drawer>
  );
}

type DmDetail = { contact: Contact; jobs: { id: string; title: string; runDate: string; matchType: string }[]; colleagues: { id: string; name: string; designation: string }[] };
export function ContactDrawer({ id, onClose }: { id: string | null; onClose: () => void }) {
  const { data, error, loading, reload } = useApi<DmDetail>(id ? `/api/decision-makers/${encodeURIComponent(id)}` : null);
  const c = data?.contact;
  return (
    <Drawer open={!!id} onClose={onClose} title={c?.name ?? "Decision maker"} subtitle={c ? `${c.designation} · ${c.companyName}` : undefined}>
      {loading && !data ? <Skeleton className="h-64" /> : error ? <ErrorState message={error.message} onRetry={reload} /> : c && (
        <>
          <ContactCard c={c} />
          <SectionTitle>Details</SectionTitle>
          <DL rows={[["Company", <Link key="c" className="text-brand hover:underline" href={`/companies?id=${encodeURIComponent(c.companyId)}`}>{c.companyName}</Link>], ["Website", c.website ? <ExtLink key="w" href={c.website} /> : ""], ["Department", c.department], ["Contact type", c.type], ["Last researched", c.lastResearched], ["Record ID", <code key="r" className="text-xs">{c.id}</code>]]} />
          <SectionTitle>Associated jobs ({data.jobs.length})</SectionTitle>
          {data.jobs.length === 0 ? <p className="text-xs text-muted">No stored jobs are linked yet.</p> : <ul className="divide-y divide-line rounded-xl border border-line">{data.jobs.map((j) => <li key={j.id}><Link href={`/jobs?id=${encodeURIComponent(j.id)}`} className="flex items-center justify-between gap-2 px-3 py-2 text-[13px] hover:bg-slate-50"><span className="truncate">{j.title}</span><span className="flex shrink-0 items-center gap-2"><Badge tone={matchTone(j.matchType)}>{j.matchType}</Badge><span className="tabular text-xs text-muted">{j.runDate}</span></span></Link></li>)}</ul>}
          {data.colleagues.length > 0 && <><SectionTitle>Other contacts at this company</SectionTitle><ul className="space-y-1 text-[13px]">{data.colleagues.map((p) => <li key={p.id}><Link className="text-brand hover:underline" href={`/decision-makers?id=${encodeURIComponent(p.id)}`}>{p.name}</Link> <span className="text-muted">— {p.designation}</span></li>)}</ul></>}
        </>
      )}
    </Drawer>
  );
}

type CoDetail = { company: Company; jobs: Omit<Job, "description" | "explanation">[]; contacts: Contact[] };
export function CompanyDrawer({ id, onClose }: { id: string | null; onClose: () => void }) {
  const { data, error, loading, reload } = useApi<CoDetail>(id ? `/api/companies/${encodeURIComponent(id)}` : null);
  const c = data?.company;
  return (
    <Drawer open={!!id} onClose={onClose} title={c?.name ?? "Company"} subtitle={c ? (c.website ? hostOf(c.website) : c.type) : undefined}>
      {loading && !data ? <Skeleton className="h-64" /> : error ? <ErrorState message={error.message} onRetry={reload} /> : c && (
        <>
          <DL rows={[["Website", c.website ? <ExtLink key="w" href={c.website} /> : ""], ["Type", c.type], ["Industry", c.industry], ["Eligible jobs", c.eligibleJobs], ["Decision makers", c.contacts], ["Verified emails", c.verifiedEmails], ["Verified phones", c.verifiedPhones], ["Last researched", c.lastResearched]]} />
          <SectionTitle>Eligible jobs ({data.jobs.length})</SectionTitle>
          <ul className="divide-y divide-line rounded-xl border border-line">{data.jobs.map((j) => <li key={j.id}><Link href={`/jobs?id=${encodeURIComponent(j.id)}`} className="flex items-center justify-between gap-2 px-3 py-2 text-[13px] hover:bg-slate-50"><span className="truncate">{j.title}</span><span className="flex shrink-0 items-center gap-2"><Badge tone={matchTone(j.matchType)}>{j.matchType}</Badge><span className="tabular text-xs text-muted">{j.runDate || j.firstSeen}</span></span></Link></li>)}</ul>
          <SectionTitle>Decision makers ({data.contacts.length})</SectionTitle>
          {data.contacts.length === 0 ? <p className="text-xs text-muted">No contacts researched yet.</p> : <div className="space-y-3">{data.contacts.map((p) => <ContactCard key={p.id} c={p} />)}</div>}
        </>
      )}
    </Drawer>
  );
}
export { verifyTone };
