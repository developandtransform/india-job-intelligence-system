import { NextRequest } from "next/server";
import { signSession } from "@/lib/session";
import { buildDataset } from "@/lib/data";

export const SECRET = "test-secret-test-secret-test-secret-1234";
export const ORIGIN = "https://dash.example.com";

export function setEnv(extra: Record<string, string> = {}) {
  process.env.SESSION_SECRET = SECRET;
  process.env.DASHBOARD_PASSWORD = "correct horse";
  delete process.env.DASHBOARD_PASSWORD_HASH;
  process.env.GOOGLE_SHEET_ID = "sheet-id";
  process.env.GOOGLE_SERVICE_ACCOUNT_JSON_BASE64 = "e30=";
  delete process.env.GITHUB_OWNER; delete process.env.GITHUB_REPO; delete process.env.GITHUB_DISPATCH_TOKEN;
  Object.assign(process.env, extra);
}

let shared: Awaited<ReturnType<typeof signSession>> | null = null;
export const resetShared = () => { shared = null; };
export async function authed(path: string, init: { method?: string; body?: unknown; csrf?: boolean | string; origin?: string | null; reuse?: boolean } = {}) {
  const { token, session } = init.reuse && shared ? shared : await signSession(SECRET, "admin");
  if (init.reuse && !shared) shared = { token, session };
  const headers: Record<string, string> = { cookie: `ijis_session=${token}`, host: "dash.example.com" };
  if (init.method && init.method !== "GET") {
    if (init.origin !== null) headers.origin = init.origin ?? ORIGIN;
    if (init.csrf !== false) headers["x-csrf-token"] = typeof init.csrf === "string" ? init.csrf : session.csrf;
    headers["content-type"] = "application/json";
  }
  return new NextRequest(`${ORIGIN}${path}`, { method: init.method ?? "GET", headers, body: init.body === undefined ? undefined : JSON.stringify(init.body) });
}
export const anon = (path: string, method = "GET") => new NextRequest(`${ORIGIN}${path}`, { method, headers: { host: "dash.example.com", origin: ORIGIN } });

const J = (o: Record<string, string>) => ({ "Job ID": "J1", "Job Title": "Recruiter", Company: "Acme", Location: "Pune, India", "Eligibility Category": "Strong Matches", "Match Score": "80", "Run Date": "2026-11-30", ...o });
export const JOB_HEADERS = ["Job ID", "Job Title", "Company", "Location", "Eligibility Category", "Match Score", "Run Date", "First Seen", "CTC LPA Min", "CTC LPA Max", "Primary Decision Maker", "Decision Maker Email", "Decision Maker Phone", "Contact Verification", "Source"];
const toRows = (hdr: string[], objs: Record<string, string>[]) => [hdr, ...objs.map((o) => hdr.map((h) => o[h] ?? ""))];

export function fixtureRaw(opts: { dm?: boolean; runs?: boolean } = {}) {
  const jobs = toRows(JOB_HEADERS, [
    J({ "Job ID": "J1", "Job Title": "TA Lead", Company: "Acme", "Run Date": "2026-11-30", "CTC LPA Min": "6", "CTC LPA Max": "9", "Primary Decision Maker": "Asha Rao", "Decision Maker Email": "asha@acme.com", "Contact Verification": "Verified", Source: "naukri" }),
    J({ "Job ID": "J2", "Job Title": "HR Executive", Company: "Beta Corp", "Eligibility Category": "Possible Matches", "Run Date": "2026-11-20", "CTC LPA Min": "4", "CTC LPA Max": "5", "Decision Maker Phone": "+91 98765 43210" }),
    J({ "Job ID": "J3", "Job Title": "Paid Intern", Company: "Gamma", "Eligibility Category": "Paid Internships", "Run Date": "", "First Seen": "2026-11-10" }),
    J({ "Job ID": "J4", "Job Title": "Salary unknown", Company: "Delta", "Eligibility Category": "Salary Undisclosed", "Run Date": "2026-11-29" }),
  ]);
  const dm = toRows(["Contact Record ID", "Company Name", "Person Name", "Designation", "Professional Email", "Email Verification", "Phone Verification", "Last Researched", "Associated Job IDs"], [
    { "Contact Record ID": "DM-1", "Company Name": "Acme", "Person Name": "Asha Rao", Designation: "Head of Talent Acquisition", "Professional Email": "asha@acme.com", "Email Verification": "Verified", "Last Researched": "2026-11-30", "Associated Job IDs": "J1" },
    { "Contact Record ID": "DM-2", "Company Name": "Beta Corp", "Person Name": "Bo Lin", Designation: "HR Manager", "Email Verification": "Not Found", "Phone Verification": "Unverified", "Last Researched": "2026-11-25", "Associated Job IDs": "J2" },
  ]);
  const runs = toRows(["Run #", "Run ID", "Run Date", "Run Status", "Jobs Fetched", "Rejected Jobs", "Completion Time (UTC)", "Record Type"], [
    { "Run #": "1", "Run ID": "R-1", "Run Date": "2026-11-30", "Run Status": "Success", "Jobs Fetched": "120", "Rejected Jobs": "30", "Completion Time (UTC)": "2026-11-30 03:40:00", "Record Type": "Run" },
    { "Run #": "1", "Record Type": "Source", "Run Status": "ok" },
  ]);
  const tabs: Record<string, string[][]> = { Jobs: jobs };
  const existing = ["Jobs"];
  if (opts.dm !== false) { tabs["Decision Makers"] = dm; existing.push("Decision Makers"); }
  if (opts.runs !== false) { tabs["Run History"] = runs; existing.push("Run History"); }
  return { tabs, existing };
}
export const fixtureDataset = (o: { dm?: boolean; runs?: boolean } = {}) => buildDataset(fixtureRaw(o), Date.parse("2026-12-01T00:00:00Z"));
