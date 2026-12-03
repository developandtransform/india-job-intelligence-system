import { z } from "zod";
import type { Company, Contact, Dataset, Job, Page, Run } from "./types";

// ---------------------------------------------------------------- generic helpers
const int = (def: number, min: number, max: number) => z.coerce.number().int().min(min).max(max).default(def);
const optNum = z.preprocess((v) => (v === "" || v === undefined ? undefined : v), z.coerce.number().finite().optional());
const optStr = z.string().trim().max(200).optional();
const optDate = z.preprocess((v) => (v === "" ? undefined : v), z.string().regex(/^\d{4}-\d{2}-\d{2}$/, "use YYYY-MM-DD").optional());
const dir = z.enum(["asc", "desc"]).default("desc");
const bool = z.preprocess((v) => (v === "true" || v === "1" ? true : v === "false" || v === "0" ? false : v), z.boolean().optional());

export function paginate<T>(all: T[], page: number, pageSize: number): Page<T> {
  const pages = Math.max(1, Math.ceil(all.length / pageSize));
  const p = Math.min(Math.max(1, page), pages);
  return { items: all.slice((p - 1) * pageSize, p * pageSize), total: all.length, page: p, pageSize, pages };
}
const has = (hay: string, q: string) => hay.toLowerCase().includes(q.toLowerCase());
const cmp = (a: string | number | null, b: string | number | null, d: "asc" | "desc") => {
  const na = a === null || a === "", nb = b === null || b === "";
  if (na && nb) return 0;
  if (na) return 1; // blanks always last
  if (nb) return -1;
  const r = typeof a === "number" && typeof b === "number" ? a - b : String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
  return d === "asc" ? r : -r;
};

export const istDate = (now = Date.now()): string => new Date(now + 5.5 * 3600_000).toISOString().slice(0, 10);

// ---------------------------------------------------------------- jobs
export const jobsQuery = z.object({
  q: optStr, company: optStr, location: optStr, source: optStr, category: optStr, function: optStr,
  match: z.enum(["eligible", "strong", "possible", "internship", "verification", "any", "rejected"]).default("eligible"),
  contact: z.enum(["any", "email", "phone", "verified", "none"]).default("any"),
  salaryMin: optNum, salaryMax: optNum, expMax: optNum, runDateFrom: optDate, runDateTo: optDate,
  sort: z.enum(["runDate", "title", "company", "location", "score", "ctc", "experience", "contact"]).default("runDate"),
  dir, page: int(1, 1, 100000), pageSize: int(25, 1, 100),
});
export type JobsQuery = z.infer<typeof jobsQuery>;

export const jobRunDate = (j: Job) => j.runDate || j.firstSeen;

function jobMatches(j: Job, f: JobsQuery): boolean {
  switch (f.match) {
    case "eligible": if (!j.eligible) return false; break;
    case "strong": if (j.matchType !== "Strong") return false; break;
    case "possible": if (j.matchType !== "Possible") return false; break;
    case "internship": if (j.matchType !== "Paid Internship") return false; break;
    case "verification": if (j.matchType !== "Needs Verification") return false; break;
    case "rejected": if (j.matchType !== "Rejected") return false; break;
    case "any": if (j.matchType === "Rejected") return false; break;
  }
  if (f.q && !has([j.title, j.company, j.location, j.function, j.dm.name, j.id].join(" "), f.q)) return false;
  if (f.company && !has(j.company, f.company)) return false;
  if (f.location && !has(j.location, f.location)) return false;
  if (f.source && !has(j.source, f.source)) return false;
  if (f.category && j.category !== f.category) return false;
  if (f.function && !has(j.function, f.function)) return false;
  if (f.salaryMin !== undefined && !(j.ctcMax !== null && j.ctcMax >= f.salaryMin)) return false;
  if (f.salaryMax !== undefined && !(j.ctcMin !== null && j.ctcMin <= f.salaryMax)) return false;
  if (f.expMax !== undefined && !(j.expMin !== null && j.expMin <= f.expMax)) return false;
  const rd = jobRunDate(j);
  if (f.runDateFrom && !(rd && rd >= f.runDateFrom)) return false;
  if (f.runDateTo && !(rd && rd <= f.runDateTo)) return false;
  const hasEmail = !!j.dm.email, hasPhone = !!j.dm.phone;
  if (f.contact === "email" && !hasEmail) return false;
  if (f.contact === "phone" && !hasPhone) return false;
  if (f.contact === "verified" && !/verified/i.test(j.dm.verification.replace(/unverified/gi, ""))) return false;
  if (f.contact === "none" && (hasEmail || hasPhone || j.dm.name)) return false;
  return true;
}

export const contactStatus = (j: Job): string => j.dm.verification || (j.dm.name || j.dm.email ? "Unverified" : "—");

export function queryJobs(ds: Dataset, f: JobsQuery): Page<Job> {
  const list = ds.jobs.filter((j) => jobMatches(j, f));
  const key: Record<JobsQuery["sort"], (j: Job) => string | number | null> = {
    runDate: (j) => jobRunDate(j) || null, title: (j) => j.title, company: (j) => j.company, location: (j) => j.location,
    score: (j) => j.matchScore, ctc: (j) => j.ctcMax, experience: (j) => j.expMin,
    contact: (j) => (j.dm.email ? 2 : 0) + (j.dm.phone ? 1 : 0),
  };
  list.sort((a, b) => cmp(key[f.sort](a), key[f.sort](b), f.dir) || cmp(a.matchScore, b.matchScore, "desc") || a.id.localeCompare(b.id));
  return paginate(list, f.page, f.pageSize);
}

export function jobDetail(ds: Dataset, id: string): { job: Job; primary: Contact | null; contacts: Contact[] } | null {
  const job = ds.jobs.find((j) => j.id === id);
  if (!job) return null;
  const contacts = ds.contacts.filter((c) => c.companyId === job.companyId);
  const primary = contacts.find((c) => c.id === job.dm.recordId) ?? null;
  return { job, primary, contacts: contacts.filter((c) => c.id !== primary?.id) };
}

// ---------------------------------------------------------------- decision makers
export const dmQuery = z.object({
  q: optStr, company: optStr, designation: optStr, hasEmail: bool, hasPhone: bool,
  verification: z.enum(["any", "verified", "unverified", "not-found"]).default("any"),
  researchedFrom: optDate, researchedTo: optDate,
  sort: z.enum(["name", "company", "designation", "researched", "verification"]).default("researched"), dir,
  page: int(1, 1, 100000), pageSize: int(25, 1, 100),
});
export type DmQuery = z.infer<typeof dmQuery>;

export const isVerified = (c: Contact) => c.emailVerification === "Verified" || c.phoneVerification === "Verified";

export function queryContacts(ds: Dataset, f: DmQuery): Page<Contact> {
  const list = ds.contacts.filter((c) => {
    if (f.q && !has([c.name, c.email, c.designation].join(" "), f.q)) return false;
    if (f.company && !has(c.companyName, f.company)) return false;
    if (f.designation && !has(c.designation, f.designation)) return false;
    if (f.hasEmail !== undefined && !!c.email !== f.hasEmail) return false;
    if (f.hasPhone !== undefined && !!c.phone !== f.hasPhone) return false;
    if (f.verification === "verified" && !isVerified(c)) return false;
    if (f.verification === "unverified" && (isVerified(c) || !(c.email || c.phone))) return false;
    if (f.verification === "not-found" && (c.email || c.phone)) return false;
    if (f.researchedFrom && !(c.lastResearched && c.lastResearched >= f.researchedFrom)) return false;
    if (f.researchedTo && !(c.lastResearched && c.lastResearched <= f.researchedTo)) return false;
    return true;
  });
  const key: Record<DmQuery["sort"], (c: Contact) => string | number | null> = {
    name: (c) => c.name, company: (c) => c.companyName, designation: (c) => c.designation, researched: (c) => c.lastResearched || null,
    verification: (c) => (isVerified(c) ? 2 : c.email || c.phone ? 1 : 0),
  };
  list.sort((a, b) => cmp(key[f.sort](a), key[f.sort](b), f.dir) || a.id.localeCompare(b.id));
  return paginate(list, f.page, f.pageSize);
}

// ---------------------------------------------------------------- companies
export function buildCompanies(ds: Dataset): Company[] {
  const map = new Map<string, Company>();
  const get = (id: string, name: string) => {
    let c = map.get(id);
    if (!c) {
      c = { id, name, website: "", type: "", industry: "", eligibleJobs: 0, contacts: 0, verifiedEmails: 0, verifiedPhones: 0, lastResearched: "" };
      map.set(id, c);
    }
    return c;
  };
  for (const j of ds.jobs) {
    if (!j.eligible) continue;
    const c = get(j.companyId, j.company);
    c.eligibleJobs += 1;
    c.website ||= j.companyWebsite;
    c.type ||= j.classification;
  }
  for (const k of ds.contacts) {
    const c = map.get(k.companyId);
    if (!c) continue; // companies are defined by eligible jobs
    c.contacts += 1;
    if (k.emailVerification === "Verified") c.verifiedEmails += 1;
    if (k.phoneVerification === "Verified") c.verifiedPhones += 1;
    c.website ||= k.website;
    if (k.lastResearched > c.lastResearched) c.lastResearched = k.lastResearched;
  }
  return [...map.values()];
}

export const companiesQuery = z.object({
  q: optStr, sort: z.enum(["name", "jobs", "contacts", "researched"]).default("jobs"), dir,
  page: int(1, 1, 100000), pageSize: int(25, 1, 100),
});
export type CompaniesQuery = z.infer<typeof companiesQuery>;

export function queryCompanies(ds: Dataset, f: CompaniesQuery): Page<Company> {
  const list = buildCompanies(ds).filter((c) => !f.q || has(c.name, f.q));
  const key: Record<CompaniesQuery["sort"], (c: Company) => string | number | null> = {
    name: (c) => c.name, jobs: (c) => c.eligibleJobs, contacts: (c) => c.contacts, researched: (c) => c.lastResearched || null,
  };
  list.sort((a, b) => cmp(key[f.sort](a), key[f.sort](b), f.dir) || a.name.localeCompare(b.name));
  return paginate(list, f.page, f.pageSize);
}

export function companyDetail(ds: Dataset, id: string): { company: Company; jobs: Job[]; contacts: Contact[] } | null {
  const company = buildCompanies(ds).find((c) => c.id === id);
  if (!company) return null;
  return {
    company,
    jobs: ds.jobs.filter((j) => j.companyId === id && j.eligible).sort((a, b) => cmp(jobRunDate(a), jobRunDate(b), "desc")),
    contacts: ds.contacts.filter((c) => c.companyId === id),
  };
}

// ---------------------------------------------------------------- runs
export const runsQuery = z.object({ page: int(1, 1, 100000), pageSize: int(25, 1, 100), status: z.enum(["any", "success", "partial", "failed", "skipped", "incomplete"]).default("any") });
export function queryRuns(ds: Dataset, f: z.infer<typeof runsQuery>) {
  const list = ds.runs.filter((r) => f.status === "any" || r.status === f.status)
    .sort((a, b) => cmp(Number(a.runNo) || 0, Number(b.runNo) || 0, "desc"));
  const pg = paginate(list, f.page, f.pageSize);
  const logs = new Map<string, typeof ds.runLogs>();
  for (const l of ds.runLogs) logs.set(l.runNo, [...(logs.get(l.runNo) ?? []), l]);
  return { ...pg, items: pg.items.map((r) => ({ ...r, logs: logs.get(r.runNo) ?? [] })), available: ds.runsAvailable };
}

// ---------------------------------------------------------------- schedule / dashboard
/** Next 03:30 UTC (= 09:00 IST). */
export function nextScheduledRun(now = Date.now()): string {
  const d = new Date(now);
  const t = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), 3, 30, 0);
  return new Date(t > now ? t : t + 86400_000).toISOString();
}
export const SCHEDULE = { cron: "30 3 * * *", label: "9:00 AM IST every day" };

const bucket = (n: number | null) => (n === null ? "Not disclosed" : n < 10 ? "8–10 LPA" : n < 15 ? "10–15 LPA" : n < 25 ? "15–25 LPA" : "25+ LPA");

function top(counts: Map<string, number>, n: number) {
  const arr = [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const head = arr.slice(0, n).map(([name, value]) => ({ name, value }));
  const rest = arr.slice(n).reduce((s, [, v]) => s + v, 0);
  return rest ? [...head, { name: "Other", value: rest }] : head;
}
const inc = (m: Map<string, number>, k: string) => m.set(k, (m.get(k) ?? 0) + 1);

export function buildDashboard(ds: Dataset, now = Date.now()) {
  const eligible = ds.jobs.filter((j) => j.eligible);
  const today = istDate(now);
  const companies = buildCompanies(ds);
  const eligibleCompanyIds = new Set(companies.map((c) => c.id));
  const contacts = ds.contacts.filter((c) => eligibleCompanyIds.has(c.companyId));
  const byDay = new Map<string, number>();
  for (let i = 29; i >= 0; i--) byDay.set(istDate(now - i * 86400_000), 0);
  const fn = new Map<string, number>(), loc = new Map<string, number>(), sal = new Map<string, number>();
  for (const j of eligible) {
    const d = jobRunDate(j);
    if (byDay.has(d)) byDay.set(d, (byDay.get(d) ?? 0) + 1);
    inc(fn, j.function || "Unclassified");
    inc(loc, j.city || "Unknown");
    inc(sal, j.matchType === "Paid Internship" ? "Internship (stipend)" : bucket(j.ctcMin ?? j.ctcMax));
  }
  const strong = eligible.filter((j) => j.matchType === "Strong").length;
  const possible = eligible.filter((j) => j.matchType === "Possible").length;
  const internships = eligible.filter((j) => j.matchType === "Paid Internship").length;
  const needsVerification = ds.jobs.filter((j) => j.matchType === "Needs Verification").length;
  const withContact = companies.filter((c) => c.contacts > 0).length;
  const withVerifiedEmail = companies.filter((c) => c.verifiedEmails > 0).length;
  const withVerifiedPhone = companies.filter((c) => c.verifiedPhones > 0).length;
  const runs = [...ds.runs].sort((a, b) => (Number(b.runNo) || 0) - (Number(a.runNo) || 0));
  const lastRun = runs[0] ?? null;
  const lastSuccess = runs.find((r) => r.status === "success") ?? null;
  const problemRuns = runs.filter((r) => r.status === "failed" || r.status === "partial" || r.status === "incomplete").slice(0, 5);
  return {
    kpis: {
      totalEligibleJobs: eligible.length, discoveredToday: eligible.filter((j) => jobRunDate(j) === today).length, strong, possible,
      companies: companies.length, decisionMakers: contacts.length,
      verifiedEmails: contacts.filter((c) => c.emailVerification === "Verified").length,
      verifiedPhones: contacts.filter((c) => c.phoneVerification === "Verified").length,
      needsVerification, today,
    },
    charts: {
      overTime: [...byDay.entries()].map(([date, jobs]) => ({ date, jobs })),
      byFunction: top(fn, 8), byLocation: top(loc, 8),
      byMatch: [{ name: "Strong", value: strong }, { name: "Possible", value: possible }, { name: "Paid Internship", value: internships }, { name: "Needs verification", value: needsVerification }],
      bySalary: top(sal, 8),
      contactCoverage: [
        { name: "With any contact", value: withContact }, { name: "Verified email", value: withVerifiedEmail },
        { name: "Verified phone", value: withVerifiedPhone }, { name: "No contact yet", value: companies.length - withContact },
      ],
    },
    recent: {
      jobs: [...eligible].sort((a, b) => cmp(jobRunDate(a), jobRunDate(b), "desc") || b.matchScore - a.matchScore).slice(0, 6)
        .map((j) => ({ id: j.id, title: j.title, company: j.company, runDate: jobRunDate(j), matchType: j.matchType, location: j.location })),
      contacts: [...contacts].sort((a, b) => cmp(a.lastResearched, b.lastResearched, "desc")).slice(0, 6)
        .map((c) => ({ id: c.id, name: c.name, designation: c.designation, company: c.companyName, lastResearched: c.lastResearched, verified: isVerified(c) })),
    },
    automation: {
      schedule: SCHEDULE, nextRun: nextScheduledRun(now), lastRun: lastRun ? slimRun(lastRun) : null,
      lastSuccess: lastSuccess ? slimRun(lastSuccess) : null, problemRuns: problemRuns.map(slimRun), available: ds.runsAvailable,
    },
    dmAvailable: ds.dmAvailable, warnings: ds.warnings, fetchedAt: ds.fetchedAt,
  };
}
const slimRun = (r: Run) => ({ runNo: r.runNo, runId: r.runId, date: r.date, status: r.status, completion: r.completion, errorSummary: r.errorSummary });
