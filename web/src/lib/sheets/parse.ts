import { ELIGIBLE_CATEGORIES, VERIFICATION_CATEGORIES, type Contact, type Job, type MatchType, type Run, type RunLog, type RunStatus } from "../types";

export type Row = Record<string, string>;

/** values[0] is the header row; returns one object per non-empty data row keyed by (trimmed) header. Column order is irrelevant. */
export function rowsToObjects(values: string[][] | undefined): { header: string[]; rows: Row[] } {
  if (!values || values.length === 0) return { header: [], rows: [] };
  const header = values[0].map((h) => String(h ?? "").trim());
  const rows: Row[] = [];
  for (const r of values.slice(1)) {
    if (!r.some((c) => String(c ?? "").trim() !== "")) continue;
    const o: Row = {};
    header.forEach((h, i) => {
      if (h) o[h] = String(r[i] ?? "").trim();
    });
    rows.push(o);
  }
  return { header, rows };
}

export const num = (s: string | undefined): number | null => {
  if (s === undefined || s.trim() === "") return null;
  const n = Number(s.replace(/,/g, ""));
  return Number.isFinite(n) ? n : null;
};
const g = (r: Row, k: string) => r[k] ?? "";
export const isoDate = (s: string): string => (/^\d{4}-\d{2}-\d{2}/.test(s) ? s.slice(0, 10) : "");

export function normName(s: string): string {
  return s.toLowerCase().replace(/\b(private|pvt|limited|ltd|llp|inc|india|technologies|technology)\b/g, " ").replace(/[^a-z0-9]+/g, " ").trim();
}
/** Fallback company id when the sheet has no Company ID yet (pre-v2.1 rows). */
export const fallbackCompanyId = (name: string) => `name:${normName(name)}`;

export function matchTypeOf(category: string): MatchType {
  if (category === "Strong Matches") return "Strong";
  if (category === "Possible Matches") return "Possible";
  if (category === "Paid Internships") return "Paid Internship";
  if ((VERIFICATION_CATEGORIES as readonly string[]).includes(category)) return "Needs Verification";
  return "Rejected";
}

export function parseJob(r: Row): Job | null {
  const id = g(r, "Job ID") || g(r, "Internal Job ID");
  if (!id) return null;
  const category = g(r, "Eligibility Category") || g(r, "Category");
  const company = g(r, "Company");
  const loc = g(r, "Location");
  const exp = g(r, "Experience Requirement") || g(r, "Experience Text");
  const ctcMin = num(g(r, "CTC LPA Min")), ctcMax = num(g(r, "CTC LPA Max"));
  return {
    id, title: g(r, "Job Title"), company, companyId: g(r, "Company ID") || fallbackCompanyId(company),
    function: g(r, "Function"), location: loc, city: g(r, "City") || loc.split(",")[0].trim(),
    employmentType: g(r, "Employment Type") || g(r, "Full-time/Internship"), experience: exp,
    expMin: num(g(r, "Experience Minimum")), expMax: num(g(r, "Experience Maximum")),
    ctc: g(r, "CTC (LPA)") || g(r, "CTC LPA"), ctcMin, ctcMax: ctcMax ?? ctcMin,
    stipend: g(r, "Monthly Stipend"), stipendMin: num(g(r, "Stipend INR Min")),
    category, matchType: matchTypeOf(category), eligible: (ELIGIBLE_CATEGORIES as readonly string[]).includes(category),
    matchScore: num(g(r, "Match Score")) ?? 0, flags: g(r, "Verification Flags"), verificationTags: g(r, "Verification Tags"),
    exclusionReason: g(r, "Exclusion Reason"), explanation: g(r, "Match Explanation"),
    classification: g(r, "Company Classification"), companyWebsite: g(r, "Company Website"), employeeCount: g(r, "Employee Count"),
    companyFounded: g(r, "Company Founding Year"), companyEvidence: g(r, "Company Evidence"),
    source: g(r, "Source"), postedDate: g(r, "Posted Date"), firstSeen: isoDate(g(r, "First Seen") || g(r, "First Seen Date")),
    runDate: isoDate(g(r, "Run Date")), lastSeen: isoDate(g(r, "Last Seen") || g(r, "Last Seen Date")),
    applyUrl: g(r, "Direct Application URL") || g(r, "Direct Apply URL"), jobUrl: g(r, "Job URL"),
    applicationStatus: g(r, "Application Status"), jobStatus: g(r, "Job Status"), description: g(r, "Job Description"),
    dm: {
      name: g(r, "Primary Decision Maker"), designation: g(r, "Decision Maker Designation"), email: g(r, "Decision Maker Email"),
      phone: g(r, "Decision Maker Phone"), linkedin: g(r, "Decision Maker LinkedIn"), verification: g(r, "Contact Verification"),
      additional: num(g(r, "Additional Contacts")) ?? 0, recordId: g(r, "Decision Maker Record ID"),
    },
  };
}

export function parseContact(r: Row): Contact | null {
  const id = g(r, "Contact Record ID");
  if (!id) return null;
  const company = g(r, "Company Name");
  return {
    id, companyName: company, companyId: g(r, "Company ID") || fallbackCompanyId(company),
    jobIds: g(r, "Associated Job IDs").split(/[\n,]/).map((s) => s.trim()).filter(Boolean),
    name: g(r, "Person Name"), designation: g(r, "Designation"), department: g(r, "Department"),
    email: g(r, "Professional Email"), phone: g(r, "Business Phone"), linkedin: g(r, "LinkedIn URL"),
    emailSource: g(r, "Email Source"), phoneSource: g(r, "Phone Source"), linkedinSource: g(r, "LinkedIn Source"),
    emailVerification: g(r, "Email Verification") || "Not Found", phoneVerification: g(r, "Phone Verification") || "Not Found",
    confidence: g(r, "Confidence"), lastResearched: isoDate(g(r, "Last Researched")), website: g(r, "Company Website"),
    type: g(r, "Contact Type") || "Person",
  };
}

export function runStatusOf(raw: string, completion: string): RunStatus {
  const s = raw.trim().toLowerCase();
  if (s === "success" || s === "ok") return "success";
  if (s === "partial") return "partial";
  if (s === "failed" || s === "failure") return "failed";
  if (s === "skipped" || s === "disabled") return "skipped";
  return completion ? "partial" : "incomplete";
}

const SECS = /^(\d{2}):(\d{2}):(\d{2})/;
export function durationSeconds(r: Row): number | null {
  const direct = num(g(r, "Duration (s)"));
  if (direct !== null) return direct;
  return null;
}
export function startTime(r: Row): string {
  const s = g(r, "Start Time (UTC)");
  return SECS.test(s) ? s.slice(0, 8) : s;
}

export function parseRun(r: Row): Run | null {
  if (g(r, "Record Type") && g(r, "Record Type") !== "Run") return null;
  const runNo = g(r, "Run #");
  if (!runNo && !g(r, "Run ID")) return null;
  const completion = g(r, "Completion Time (UTC)");
  const raw = g(r, "Run Status");
  return {
    runNo, runId: g(r, "Run ID") || `#${runNo}`, date: isoDate(g(r, "Run Date")), startTime: startTime(r), completion,
    status: runStatusOf(raw, completion), rawStatus: raw,
    fetched: num(g(r, "Jobs Fetched")), unique: num(g(r, "Unique Jobs")), newJobs: num(g(r, "New Jobs")), updated: num(g(r, "Updated Jobs")),
    rejected: num(g(r, "Rejected Jobs")), strong: num(g(r, "Strong Matches")), possible: num(g(r, "Possible Matches")),
    verificationQueue: num(g(r, "Verification Queue")), emailStatus: g(r, "Email Status"), errors: num(g(r, "Errors")),
    durationSeconds: durationSeconds(r), errorSummary: g(r, "Error Summary").slice(0, 300),
    eligibleAdded: num(g(r, "Eligible Jobs Added")), duplicatesRemoved: num(g(r, "Duplicates Removed")),
    needsVerification: num(g(r, "Needs Verification")), rejectionReasons: g(r, "Rejection Reasons").slice(0, 400),
    companiesResearched: num(g(r, "Companies Researched")), contactsDiscovered: num(g(r, "Contacts Discovered")),
    emailsVerified: num(g(r, "Emails Verified")), phonesVerified: num(g(r, "Phones Verified")),
    researchStatus: g(r, "Research Status"), startedAtIst: g(r, "Started At (IST)"),
  };
}

export function parseRunLog(r: Row): RunLog | null {
  const t = g(r, "Record Type");
  if (!t || t === "Run") return null;
  return { runNo: g(r, "Run #"), type: t, source: g(r, "Source").slice(0, 120), status: g(r, "Run Status"), message: g(r, "Error Summary").slice(0, 300) };
}
